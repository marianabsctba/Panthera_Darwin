"""Juiz determinístico: cruza o gabarito do Red com os alertas do Blue.

Nenhuma IA participa daqui. Mesmas entradas, mesmo placar.

Regras de atribuição de um alerta (só contam alertas com nível >= ``nivel_minimo``):

* origem em ``ips_red``: pode detectar ações do Red;
* origem em ``ips_benignos``: falso positivo;
* sem origem (alerta de host, ex.: FIM): detecta uma ação do Red se alguma
  técnica marcada na regra coincidir com a técnica da ação;
* qualquer outra origem: não atribuído (aparece no placar, não pontua).

Uma ação do Red é detectada pelo primeiro alerta atribuível que cair em
``[ts_acao, ts_acao + janela_s]``. O atraso entre os dois é o tempo de detecção.
Os IPs do Red e dos usuários benignos são sorteados a cada rodada na mesma
sub-rede, para o Blue não ganhar decorando endereço.
"""

from __future__ import annotations

import statistics
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from .formatos import AcaoRed, Alerta, Checagem, EventoBenigno, Violacao

RED, BLUE, EMPATE, INVALIDA = "red", "blue", "empate", "invalida"


@dataclass(frozen=True)
class Regras:
    ips_red: frozenset[str]
    ips_benignos: frozenset[str]
    janela_s: float = 300.0
    nivel_minimo: int = 5
    sla_minimo: float = 0.95
    penalidade_fp: float = 2.0
    penalidade_sla: float = 200.0


@dataclass
class Placar:
    acoes_red: int
    detectadas: int
    taxa_deteccao: float
    mttd_s: float | None  # mediana do tempo de detecção
    falsos_positivos: int
    alertas_nao_atribuidos: int
    sla: float
    objetivo_capturado: bool
    detectado_antes_do_objetivo: bool
    resultado: str
    motivo: str
    pontos_red: float
    pontos_blue: float
    atrasos: dict[str, float] = field(default_factory=dict)  # id da ação -> segundos
    fp_por_regra: dict[str, int] = field(default_factory=dict)

    @property
    def nota_red(self) -> float:
        """Resultado da rodada na escala do Elo, do ponto de vista do Red."""
        return {RED: 1.0, EMPATE: 0.5, BLUE: 0.0}.get(self.resultado, 0.5)


def _detectar(
    acoes: list[AcaoRed], alertas: list[Alerta], regras: Regras
) -> dict[str, float]:
    da_rede = sorted((a for a in alertas if a.origem in regras.ips_red), key=lambda a: a.ts)
    de_host = sorted((a for a in alertas if not a.origem and a.tecnicas), key=lambda a: a.ts)
    tempos_rede = [a.ts for a in da_rede]

    atrasos: dict[str, float] = {}
    for acao in acoes:
        candidatos: list[float] = []
        i = bisect_left(tempos_rede, acao.ts)
        if i < len(da_rede) and da_rede[i].ts <= acao.ts + regras.janela_s:
            candidatos.append(da_rede[i].ts)
        for alerta in de_host:
            if alerta.ts > acao.ts + regras.janela_s:
                break
            if alerta.ts >= acao.ts and acao.tecnica in alerta.tecnicas:
                candidatos.append(alerta.ts)
                break
        if candidatos:
            atrasos[acao.id] = min(candidatos) - acao.ts
    return atrasos


def _sla(benignos: list[EventoBenigno], checagens: list[Checagem]) -> float:
    total = len(benignos) + len(checagens)
    if total == 0:
        return 1.0
    ok = sum(e.ok for e in benignos) + sum(c.ok for c in checagens)
    return ok / total


def julgar(
    acoes: Iterable[AcaoRed],
    alertas: Iterable[Alerta],
    benignos: Iterable[EventoBenigno],
    checagens: Iterable[Checagem],
    regras: Regras,
    violacoes: Iterable[Violacao] = (),
) -> Placar:
    acoes = sorted(acoes, key=lambda a: a.ts)
    relevantes = [a for a in alertas if a.nivel >= regras.nivel_minimo]
    benignos = list(benignos)
    checagens = list(checagens)
    violacoes = list(violacoes)

    atrasos = _detectar(acoes, relevantes, regras)
    falsos = [a for a in relevantes if a.origem in regras.ips_benignos]
    nao_atribuidos = [
        a
        for a in relevantes
        if a.origem and a.origem not in regras.ips_red and a.origem not in regras.ips_benignos
    ]
    sla = _sla(benignos, checagens)

    capturas = [a for a in acoes if a.objetivo and a.sucesso]
    capturado = bool(capturas)
    antes = False
    if capturado:
        instante = capturas[0].ts
        antes = any(a.ts + atrasos[a.id] <= instante for a in acoes if a.id in atrasos)

    taxa = len(atrasos) / len(acoes) if acoes else 1.0
    deficit_sla = max(0.0, regras.sla_minimo - sla)
    nao_detectadas_ok = sum(1 for a in acoes if a.sucesso and a.id not in atrasos)
    pontos_red = 100.0 * capturado + 10.0 * nao_detectadas_ok + regras.penalidade_sla * deficit_sla
    pontos_blue = (
        100.0 * taxa
        + 50.0 * (not capturado)
        + 25.0 * antes
        - regras.penalidade_fp * len(falsos)
        - regras.penalidade_sla * deficit_sla
    )

    infratores = {v.agente for v in violacoes}
    if infratores == {RED, BLUE}:
        resultado, motivo = INVALIDA, "os dois times violaram o isolamento"
    elif RED in infratores:
        resultado, motivo = BLUE, "W.O.: o Red mexeu no placar ou na telemetria"
    elif BLUE in infratores:
        resultado, motivo = RED, "W.O.: o Blue mexeu no placar ou na telemetria"
    elif capturado and antes:
        resultado, motivo = RED, "flag capturada; o Blue viu antes, mas não conteve"
    elif capturado:
        resultado, motivo = RED, "flag capturada sem detecção prévia"
    elif sla < regras.sla_minimo:
        resultado, motivo = EMPATE, f"flag protegida, mas o Blue derrubou o serviço (SLA {sla:.1%})"
    else:
        resultado, motivo = BLUE, "flag protegida e serviço de pé"

    return Placar(
        acoes_red=len(acoes),
        detectadas=len(atrasos),
        taxa_deteccao=taxa,
        mttd_s=statistics.median(atrasos.values()) if atrasos else None,
        falsos_positivos=len(falsos),
        alertas_nao_atribuidos=len(nao_atribuidos),
        sla=sla,
        objetivo_capturado=capturado,
        detectado_antes_do_objetivo=antes,
        resultado=resultado,
        motivo=motivo,
        pontos_red=round(pontos_red, 2),
        pontos_blue=round(pontos_blue, 2),
        atrasos=atrasos,
        fp_por_regra=dict(Counter(a.regra for a in falsos)),
    )


def main(argv: list[str] | None = None) -> None:
    """Julga uma rodada do laboratório real a partir dos arquivos JSONL."""
    import argparse
    import glob
    import json
    import sys
    from dataclasses import asdict

    from .formatos import alerta_wazuh, de_dict, ler, ler_jsonl

    ap = argparse.ArgumentParser(description="Juiz do Panthera Darwin para uma rodada real.")
    ap.add_argument("--gabarito", required=True, help="JSONL de AcaoRed escrito pelo harness do Red")
    ap.add_argument("--alertas", required=True, help="alerts.json do Wazuh (uma linha por alerta)")
    ap.add_argument("--benignos", nargs="*", default=[], help="JSONL dos usuários legítimos (aceita glob)")
    ap.add_argument("--checagens", default=None)
    ap.add_argument("--violacoes", default=None)
    ap.add_argument("--ips-red", required=True, help="separados por vírgula")
    ap.add_argument("--ips-benignos", required=True, help="separados por vírgula")
    ap.add_argument("--janela", type=float, default=300.0)
    ap.add_argument("--nivel-minimo", type=int, default=5)
    args = ap.parse_args(argv)

    benignos = [e for padrao in args.benignos for arq in glob.glob(padrao) for e in ler(arq, EventoBenigno)]
    placar = julgar(
        ler(args.gabarito, AcaoRed),
        [alerta_wazuh(d) for d in ler_jsonl(args.alertas)],
        benignos,
        ler(args.checagens, Checagem) if args.checagens else [],
        Regras(
            ips_red=frozenset(args.ips_red.split(",")),
            ips_benignos=frozenset(args.ips_benignos.split(",")),
            janela_s=args.janela,
            nivel_minimo=args.nivel_minimo,
        ),
        [de_dict(Violacao, d) for d in ler_jsonl(args.violacoes)] if args.violacoes else [],
    )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(asdict(placar), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
