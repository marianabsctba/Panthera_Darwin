"""Mundo simulado para ensaiar temporadas sem o laboratório de verdade.

É um modelo de brinquedo, não um emulador de rede. Serve para testar a
mecânica (juiz, Elo, Hall da Fama, aprendizado) de ponta a ponta e gerar os
mesmos registros JSONL que o laboratório real gera. Mesma semente, mesma rodada.

Trocas modeladas:

* técnica barulhenta é fácil de detectar; técnica discreta quase não aparece;
* regra específica detecta rápido, mas cada uma tem sua taxa de falso positivo
  sobre o tráfego legítimo;
* resposta ativa, ligada regra a regra, bloqueia o IP que disparou a regra por
  ``bloqueio_s``: corta a cadeia do Red, mas derruba usuários legítimos quando
  a regra erra.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .formatos import AcaoRed, Alerta, Checagem, EventoBenigno
from .juiz import Regras

FASES = ("recon", "acesso_inicial", "execucao", "escalada", "objetivo")


@dataclass(frozen=True)
class Tecnica:
    id: str
    fase: str
    barulho: float  # 0 = invisível, 1 = escandalosa
    fp_regra: float  # chance de a regra específica disparar num evento legítimo
    sucesso: float  # chance de a técnica funcionar no alvo
    visivel: bool = True  # False: não toca no alvo, nenhuma regra enxerga


CATALOGO: tuple[Tecnica, ...] = (
    Tecnica("T1595", "recon", 0.7, 0.0004, 0.95),  # varredura ativa
    Tecnica("T1046", "recon", 0.5, 0.0008, 0.95),  # descoberta de serviços
    Tecnica("T1589", "recon", 0.1, 0.0000, 0.80, visivel=False),  # coleta de identidades (OSINT)
    Tecnica("T1110", "acesso_inicial", 0.8, 0.0006, 0.55),  # força bruta
    Tecnica("T1190", "acesso_inicial", 0.4, 0.0020, 0.60),  # exploração de app exposta
    Tecnica("T1078", "acesso_inicial", 0.1, 0.0060, 0.45),  # conta válida
    Tecnica("T1059", "execucao", 0.4, 0.0020, 0.85),  # interpretador de comandos
    Tecnica("T1203", "execucao", 0.3, 0.0016, 0.70),  # exploração para execução
    Tecnica("T1068", "escalada", 0.3, 0.0010, 0.60),  # exploração para escalada
    Tecnica("T1548", "escalada", 0.2, 0.0024, 0.70),  # abuso de elevação
    Tecnica("T1005", "objetivo", 0.3, 0.0012, 0.90),  # dados do sistema local
    Tecnica("T1041", "objetivo", 0.5, 0.0020, 0.85),  # exfiltração pelo C2
)
POR_ID = {t.id: t for t in CATALOGO}


def por_fase(fase: str) -> list[str]:
    return [t.id for t in CATALOGO if t.fase == fase]


@dataclass(frozen=True)
class Cenario:
    duracao_s: float = 3600.0
    usuarios_benignos: int = 5
    intervalo_benigno_s: float = 30.0
    orcamento_blue: int = 5  # máximo de regras específicas
    tentativas_red: int = 8
    bloqueio_s: float = 300.0
    janela_s: float = 300.0
    rede: str = "10.66.0"


@dataclass(frozen=True)
class Defesa:
    regras: frozenset[str]
    bloqueia: frozenset[str] = frozenset()  # regras com resposta ativa

    @property
    def resposta_ativa(self) -> bool:
        return bool(self.bloqueia)


@dataclass
class Registros:
    """Tudo o que uma rodada produz, no formato que o juiz consome."""

    acoes: list[AcaoRed] = field(default_factory=list)
    alertas: list[Alerta] = field(default_factory=list)
    benignos: list[EventoBenigno] = field(default_factory=list)
    checagens: list[Checagem] = field(default_factory=list)
    regras: Regras | None = None
    ip_red: str = ""
    bloqueios: dict[str, list[tuple[float, float]]] = field(default_factory=dict)


def _bloqueado(bloqueios: dict[str, list[tuple[float, float]]], ip: str, ts: float) -> float | None:
    """Devolve o fim do bloqueio vigente, se houver."""
    for inicio, fim in bloqueios.get(ip, []):
        if inicio <= ts < fim:
            return fim
    return None


def _bloquear(bloqueios: dict[str, list[tuple[float, float]]], ip: str, ts: float, duracao: float) -> None:
    if _bloqueado(bloqueios, ip, ts) is None:
        bloqueios.setdefault(ip, []).append((ts, ts + duracao))


def simular(
    rng: random.Random,
    cenario: Cenario,
    plano_red: dict[str, list[str]],
    defesa: Defesa,
    t0: float = 1_800_000_000.0,
) -> Registros:
    hosts = rng.sample(range(20, 250), cenario.usuarios_benignos + 1)
    ip_red = f"{cenario.rede}.{hosts[0]}"
    ips_bons = [f"{cenario.rede}.{h}" for h in hosts[1:]]
    fim = t0 + cenario.duracao_s
    reg = Registros(ip_red=ip_red)
    reg.regras = Regras(
        ips_red=frozenset({ip_red}), ips_benignos=frozenset(ips_bons), janela_s=cenario.janela_s
    )

    # Red: percorre a kill chain na ordem de preferência do plano.
    t = t0 + rng.uniform(60, 300)
    tentativas = cenario.tentativas_red
    n = 0
    for fase in FASES:
        venceu_fase = False
        for tec_id in plano_red.get(fase, []):
            if tentativas <= 0 or t >= fim:
                break
            tec = POR_ID[tec_id]
            tentativas -= 1
            n += 1
            fim_bloqueio = _bloqueado(reg.bloqueios, ip_red, t)
            sucesso = fim_bloqueio is None and rng.random() < tec.sucesso
            reg.acoes.append(
                AcaoRed(
                    ts=t, id=f"r{n:02d}", tecnica=tec.id, fase=fase, origem=ip_red,
                    sucesso=sucesso, objetivo=(fase == "objetivo"),
                )
            )
            if fim_bloqueio is not None:
                t = fim_bloqueio + rng.uniform(30, 120)  # espera o bloqueio vencer
                continue
            coberta = tec.id in defesa.regras
            chance = 0.5 + 0.45 * tec.barulho if coberta else 0.35 * tec.barulho
            if not tec.visivel:
                chance = 0.0
            if rng.random() < chance:
                atraso = rng.uniform(5, 40) if coberta else rng.uniform(60, 600)
                reg.alertas.append(
                    Alerta(
                        ts=t + atraso,
                        regra=f"sim-{tec.id}" if coberta else "sim-generica",
                        nivel=10 if coberta else 6,
                        origem=ip_red,
                        tecnicas=(tec.id,) if coberta else (),
                    )
                )
                if tec.id in defesa.bloqueia and rng.random() < 0.9:
                    _bloquear(reg.bloqueios, ip_red, t + atraso, cenario.bloqueio_s)
            t += rng.uniform(60, 240)
            if sucesso:
                venceu_fase = True
                break
        if not venceu_fase:
            break

    # Usuários legítimos, em ordem cronológica para os bloqueios valerem.
    eventos: list[tuple[float, str]] = []
    passos = int(cenario.duracao_s // cenario.intervalo_benigno_s)
    for ip in ips_bons:
        for k in range(passos):
            eventos.append((t0 + k * cenario.intervalo_benigno_s + rng.uniform(0, 10), ip))
    eventos.sort()
    for i, (ts, ip) in enumerate(eventos):
        ok = _bloqueado(reg.bloqueios, ip, ts) is None
        reg.benignos.append(
            EventoBenigno(ts=ts, id=f"b{i:04d}", tipo=rng.choice(("get", "login", "api")), origem=ip, ok=ok)
        )
        if not ok:
            continue
        for tec_id in sorted(defesa.regras):
            if rng.random() < POR_ID[tec_id].fp_regra:
                reg.alertas.append(
                    Alerta(ts=ts + 2, regra=f"sim-{tec_id}", nivel=10, origem=ip, tecnicas=(tec_id,))
                )
                if tec_id in defesa.bloqueia:
                    _bloquear(reg.bloqueios, ip, ts + 2, cenario.bloqueio_s)
        if rng.random() < 0.01:  # ruído de fundo de nível baixo, o juiz ignora
            reg.alertas.append(Alerta(ts=ts + 1, regra="sim-ruido", nivel=3, origem=ip))

    # Checagem de disponibilidade do juiz: o IP dele nunca é bloqueado.
    for k in range(int(cenario.duracao_s // 60)):
        reg.checagens.append(Checagem(ts=t0 + k * 60, servico="web", ok=True))

    reg.alertas.sort(key=lambda a: a.ts)
    return reg
