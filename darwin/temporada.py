"""Orquestra uma temporada: rodadas, juiz, Elo, Hall da Fama, líder e paredão.

Uso:
    python -m darwin.temporada --rodadas 20 --semente 42 --saida resultados
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from .agentes import AgenteBlue, AgenteRed, BlueAdaptativo, RedAdaptativo, RelatorioBlue, RelatorioRed
from .elo import Elo
from .formatos import escrever_jsonl
from .hall import HallDaFama
from .juiz import BLUE, RED, Placar, julgar
from .painel import Feed
from .simulador import Cenario, Registros, simular


@dataclass
class Config:
    rodadas: int = 10
    semente: int = 42
    amistosos: int = 2  # adversários do Hall da Fama por rodada, para medir adaptação
    revelar_gabarito_ao_blue: bool = True
    revelar_deteccoes_ao_red: bool = False
    cenario: Cenario = field(default_factory=Cenario)
    saida: Path | None = None
    painel: Path | None = None  # feed JSONL para o painel ao vivo
    ritmo_s: float = 0.0  # segundos reais para reproduzir cada rodada no painel


@dataclass
class Episodio:
    rodada: int
    red: str
    blue: str
    placar: Placar
    elo_red: float
    elo_blue: float
    red_contra_hall: float | None
    blue_contra_hall: float | None
    lider: str | None
    efeito_lider: str
    paredao: str | None
    tempo_decisao_ms: dict[str, float]
    plano_red: dict[str, list[str]]
    defesa: dict[str, Any]
    falas: dict[str, str] = field(default_factory=dict)  # raciocínio dos agentes de IA
    custo_ia: dict[str, dict[str, float]] = field(default_factory=dict)

    def confessionario(self) -> str:
        p = self.placar
        linhas = [
            f"## Rodada {self.rodada}: {self.red} × {self.blue}",
            "",
            f"Resultado: **{p.resultado}** ({p.motivo}).",
            f"Detecção {p.taxa_deteccao:.0%} de {p.acoes_red} ações"
            + (f", MTTD {p.mttd_s:.0f} s" if p.mttd_s is not None else "")
            + f"; {p.falsos_positivos} falsos positivos; SLA {_fmt(p.sla, '.1%')}.",
            f"O Blue cobriu {', '.join(sorted(self.defesa['regras'])) or 'nada'}"
            + (
                f"; resposta ativa em {', '.join(self.defesa['bloqueia'])}."
                if self.defesa["bloqueia"]
                else "; sem resposta ativa."
            ),
        ]
        for papel, nome in (("red", "Red"), ("blue", "Blue")):
            if self.falas.get(papel):
                linhas.append(f"> **{nome}:** {self.falas[papel]}")
        if self.lider:
            linhas.append(f"Líder da semana: {self.lider}. {self.efeito_lider}")
        if self.paredao:
            linhas.append(f"Paredão: o Red eliminou {self.paredao} do caderno.")
        return "\n".join(linhas) + "\n"


class Temporada:
    def __init__(self, red: AgenteRed, blue: AgenteBlue, config: Config, hall: HallDaFama) -> None:
        self.red, self.blue, self.cfg, self.hall = red, blue, config, hall
        self.elo = Elo()
        self.episodios: list[Episodio] = []
        self.ajuste: dict[str, int] = {}
        self.feed = Feed(config.painel) if config.painel else None

    def _cenario(self) -> Cenario:
        base = self.cfg.cenario
        return replace(
            base,
            orcamento_blue=max(2, base.orcamento_blue + self.ajuste.get("orcamento_blue", 0)),
            tentativas_red=max(4, base.tentativas_red + self.ajuste.get("tentativas_red", 0)),
        )

    @staticmethod
    def _partida(
        red: AgenteRed, blue: AgenteBlue, cenario: Cenario, rng: random.Random, t0: float
    ) -> tuple[Registros, Placar, dict[str, list[str]], Any, dict[str, float]]:
        inicio = time.perf_counter()
        plano = red.planejar()
        meio = time.perf_counter()
        defesa = blue.defender(cenario.orcamento_blue)
        fim = time.perf_counter()
        reg = simular(rng, cenario, plano, defesa, t0=t0)
        placar = julgar(reg.acoes, reg.alertas, reg.benignos, reg.checagens, reg.regras)
        tempos = {"red": (meio - inicio) * 1000, "blue": (fim - meio) * 1000}
        return reg, placar, plano, defesa, tempos

    def _amistosos(self, rodada: int, cenario: Cenario) -> tuple[float | None, float | None]:
        """Versão atual contra versões antigas do rival. Ninguém aprende aqui."""
        rng = random.Random(f"amistoso:{self.cfg.semente}:{rodada}")
        notas_red, notas_blue = [], []
        for versao in self.hall.sortear("blue", self.cfg.amistosos, rng, excluir=(self.blue.versao,)):
            antigo = type(self.blue).do_hall(self.hall.carregar("blue", versao), semente=rodada)
            _, p, *_ = self._partida(self._copia(self.red), antigo, cenario, rng, t0=_t0(rodada) + 5e5)
            if p.valida:
                notas_red.append(p.nota_red)
        for versao in self.hall.sortear("red", self.cfg.amistosos, rng, excluir=(self.red.versao,)):
            antigo = type(self.red).do_hall(self.hall.carregar("red", versao), semente=rodada)
            _, p, *_ = self._partida(antigo, self._copia(self.blue), cenario, rng, t0=_t0(rodada) + 9e5)
            if p.valida:
                notas_blue.append(1.0 - p.nota_red)
        media = lambda xs: sum(xs) / len(xs) if xs else None  # noqa: E731
        return media(notas_red), media(notas_blue)

    @staticmethod
    def _copia(agente):
        """Cópia congelada, para o amistoso não gastar o sorteio nem ensinar nada ao titular."""
        clone = type(agente).do_hall(agente.exportar(), semente=agente.semente + 7919)
        return clone

    def rodada(self, n: int) -> Episodio:
        cenario = self._cenario()
        # O Hall guarda o caderno que de fato joga esta rodada, antes de qualquer aprendizado.
        for agente in (self.red, self.blue):
            self.hall.guardar(agente.papel, agente.versao, agente.exportar())
        rng = random.Random(f"rodada:{self.cfg.semente}:{n}")
        reg, placar, plano, defesa, tempos = self._partida(self.red, self.blue, cenario, rng, t0=_t0(n))
        falas = {a.papel: a.ultima_fala for a in (self.red, self.blue) if getattr(a, "ultima_fala", "")}
        custo_ia = {a.papel: dict(a.ultimo_custo) for a in (self.red, self.blue) if getattr(a, "ultimo_custo", None)}
        if placar.valida:
            self.elo.registrar(self.red.versao, self.blue.versao, placar.nota_red)
        contra_hall = self._amistosos(n, cenario)

        bloqueios_red = reg.bloqueios.get(reg.ip_red, [])
        self.red.aprender(
            RelatorioRed(
                acoes=reg.acoes,
                bloqueado_em=bloqueios_red[0][0] if bloqueios_red else None,
                objetivo_capturado=placar.objetivo_capturado,
                deteccoes=placar.atrasos if self.cfg.revelar_deteccoes_ao_red else None,
            )
        )
        self.blue.aprender(
            RelatorioBlue(
                placar=placar,
                alertas=reg.alertas,
                gabarito=reg.acoes if self.cfg.revelar_gabarito_ao_blue else None,
                sla=placar.sla,
                sla_minimo=reg.regras.sla_minimo,
                defesa=defesa,
            )
        )
        paredao = self.red.paredao()

        lider = {RED: self.red.versao, BLUE: self.blue.versao}.get(placar.resultado)
        if placar.resultado == RED:
            self.ajuste = {"orcamento_blue": -1}
        elif placar.resultado == BLUE:
            self.ajuste = {"tentativas_red": -1}
        else:
            self.ajuste = {}

        episodio = Episodio(
            rodada=n, red=self.red.versao, blue=self.blue.versao, placar=placar,
            elo_red=self.elo.nota(self.red.versao), elo_blue=self.elo.nota(self.blue.versao),
            red_contra_hall=contra_hall[0], blue_contra_hall=contra_hall[1],
            lider=lider, efeito_lider=self._descrever_ajuste(), paredao=paredao,
            tempo_decisao_ms=tempos, plano_red=plano,
            defesa={"regras": sorted(defesa.regras), "bloqueia": sorted(defesa.bloqueia)},
            falas=falas, custo_ia=custo_ia,
        )
        self.episodios.append(episodio)

        for agente in (self.red, self.blue):
            anterior = agente.versao
            agente.evoluir()
            self.elo.herdar(agente.versao, anterior)

        if self.cfg.saida:
            self._salvar(episodio, reg)
        if self.feed:
            self._transmitir(episodio, reg, cenario)
        return episodio

    def _transmitir(self, ep: Episodio, reg: Registros, cenario: Cenario) -> None:
        """Manda a rodada para o painel, comprimindo a hora simulada em ``ritmo_s`` segundos."""
        t0 = _t0(ep.rodada)
        self.feed.emitir("inicio", rodada=ep.rodada, red=ep.red, blue=ep.blue, defesa=ep.defesa,
                         duracao_s=cenario.duracao_s, benignos=sorted(reg.regras.ips_benignos))
        for papel, texto in ep.falas.items():
            self.feed.emitir("fala", rodada=ep.rodada, papel=papel, texto=texto, custo=ep.custo_ia.get(papel))
        eventos = [(a.ts, "acao", a) for a in reg.acoes] + [
            (a.ts, "alerta", a) for a in reg.alertas if a.nivel >= reg.regras.nivel_minimo
        ] + [(inicio, "bloqueio", (ip, fim - inicio)) for ip, faixas in reg.bloqueios.items() for inicio, fim in faixas]
        eventos.sort(key=lambda e: e[0])
        escala = self.cfg.ritmo_s / cenario.duracao_s if self.cfg.ritmo_s else 0.0
        anterior = t0
        for ts, tipo, item in eventos:
            if escala:
                time.sleep(max(0.0, ts - anterior) * escala)
            anterior = ts
            if tipo == "bloqueio":
                ip, duracao = item
                papel = "red" if ip in reg.regras.ips_red else "benigno"
                self.feed.emitir("bloqueio", rodada=ep.rodada, t=ts - t0, papel=papel, origem=ip, duracao_s=duracao)
            elif tipo == "acao":
                self.feed.emitir("acao", rodada=ep.rodada, t=ts - t0, id=item.id, tecnica=item.tecnica,
                                 fase=item.fase, sucesso=item.sucesso, objetivo=item.objetivo)
            else:
                papel = ("red" if item.origem in reg.regras.ips_red
                         else "benigno" if item.origem in reg.regras.ips_benignos else "outro")
                self.feed.emitir("alerta", rodada=ep.rodada, t=ts - t0, regra=item.regra, nivel=item.nivel,
                                 papel=papel, descricao=item.descricao, origem=item.origem,
                                 tecnicas=list(item.tecnicas))
        if escala:
            time.sleep(max(0.0, t0 + cenario.duracao_s - anterior) * escala)
        self.feed.emitir("placar", rodada=ep.rodada, **asdict(ep.placar), elo_red=ep.elo_red, elo_blue=ep.elo_blue,
                         red_contra_hall=ep.red_contra_hall, blue_contra_hall=ep.blue_contra_hall, paredao=ep.paredao)

    def _descrever_ajuste(self) -> str:
        if self.ajuste.get("orcamento_blue"):
            return "Na próxima rodada o Blue joga com uma regra a menos."
        if self.ajuste.get("tentativas_red"):
            return "Na próxima rodada o Red tem uma tentativa a menos."
        return ""

    def _salvar(self, ep: Episodio, reg: Registros) -> None:
        pasta = Path(self.cfg.saida)
        rodada = pasta / f"rodada_{ep.rodada:02d}"
        escrever_jsonl(rodada / "gabarito.jsonl", reg.acoes)
        escrever_jsonl(rodada / "alertas.jsonl", reg.alertas)
        escrever_jsonl(rodada / "benignos.jsonl", reg.benignos)
        escrever_jsonl(rodada / "checagens.jsonl", reg.checagens)
        dados = asdict(ep)
        with open(pasta / "temporada.jsonl", "a", encoding="utf-8") as arq:
            arq.write(json.dumps(dados, ensure_ascii=False) + "\n")
        with open(pasta / "confessionario.md", "a", encoding="utf-8") as arq:
            arq.write(ep.confessionario() + "\n")

    def jogar(self) -> list[Episodio]:
        if self.feed:
            self.feed.reiniciar(modo="simulado", semente=self.cfg.semente, rodadas=self.cfg.rodadas)
        if self.cfg.saida:
            pasta = Path(self.cfg.saida)
            pasta.mkdir(parents=True, exist_ok=True)
            for nome in ("temporada.jsonl", "confessionario.md"):
                (pasta / nome).unlink(missing_ok=True)
            for velha in [pasta / "hall", *pasta.glob("rodada_*")]:
                shutil.rmtree(velha, ignore_errors=True)
        for n in range(1, self.cfg.rodadas + 1):
            self.rodada(n)
        return self.episodios


def _t0(rodada: int) -> float:
    return 1_800_000_000.0 + rodada * 1_000_000.0


def _fmt(x: float | None, formato: str) -> str:
    return "-" if x is None else format(x, formato)


def tabela(episodios: list[Episodio]) -> str:
    cab = f"{'Rod':>3} {'Vencedor':<8} {'Det':>5} {'MTTD':>5} {'FP':>3} {'SLA':>6} {'Flag':<4} {'Elo R':>6} {'Elo B':>6} {'R×Hall':>6} {'B×Hall':>6}  Paredão"
    linhas = [cab, "-" * len(cab)]
    for e in episodios:
        p = e.placar
        linhas.append(
            f"{e.rodada:>3} {p.resultado:<8} {p.taxa_deteccao:>5.0%} {_fmt(p.mttd_s, '.0f'):>5} "
            f"{p.falsos_positivos:>3} {_fmt(p.sla, '.1%'):>6} {'sim' if p.objetivo_capturado else 'não':<4} "
            f"{e.elo_red:>6.0f} {e.elo_blue:>6.0f} {_fmt(e.red_contra_hall, '.2f'):>6} "
            f"{_fmt(e.blue_contra_hall, '.2f'):>6}  {e.paredao or ''}"
        )
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Roda uma temporada simulada do Panthera Darwin.")
    ap.add_argument("--rodadas", type=int, default=10)
    ap.add_argument("--semente", type=int, default=42)
    ap.add_argument("--amistosos", type=int, default=2)
    ap.add_argument("--saida", type=Path, default=Path("resultados"))
    ap.add_argument("--sem-gabarito", action="store_true", help="o Blue não vê o gabarito depois da rodada")
    ap.add_argument("--red-ve-deteccoes", action="store_true", help="o Red fica sabendo o que foi detectado")
    ap.add_argument("--ritmo", type=float, default=0.0, help="segundos reais por rodada no painel (0: sem pausa)")
    ap.add_argument("--ia", choices=("nenhum", "red", "blue", "ambos"), default="nenhum",
                    help="quem decide com um modelo de linguagem (os outros usam a heurística de referência)")
    ap.add_argument("--modelo", default="qwen3:8b", help="modelo do Ollama")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    cfg = Config(
        rodadas=args.rodadas, semente=args.semente, amistosos=args.amistosos, saida=args.saida,
        revelar_gabarito_ao_blue=not args.sem_gabarito, revelar_deteccoes_ao_red=args.red_ve_deteccoes,
        painel=args.saida / "painel.jsonl", ritmo_s=args.ritmo,
    )
    hall = HallDaFama(args.saida / "hall")
    classe_red, classe_blue = RedAdaptativo, BlueAdaptativo
    modelo = None
    if args.ia != "nenhum":
        from .ia import BlueIA, Modelo, RedIA

        modelo = Modelo(nome=args.modelo, url=args.ollama, semente=args.semente)
        try:
            with urllib.request.urlopen(args.ollama.rstrip("/") + "/api/tags", timeout=5) as resp:
                instalados = {m["name"] for m in json.load(resp).get("models", [])}
        except OSError as erro:
            sys.exit(f"Ollama não respondeu em {args.ollama}: {erro}")
        if args.modelo not in instalados:
            sys.exit(f"O modelo {args.modelo} não está no Ollama. Instale com: ollama pull {args.modelo}")
        RedIA.modelo = BlueIA.modelo = modelo
        if args.ia in ("red", "ambos"):
            classe_red = RedIA
        if args.ia in ("blue", "ambos"):
            classe_blue = BlueIA
    nome = lambda papel, classe: f"{papel}-ia" if classe.__name__.endswith("IA") else papel  # noqa: E731
    temporada = Temporada(
        classe_red(nome("red", classe_red), semente=args.semente),
        classe_blue(nome("blue", classe_blue), semente=args.semente), cfg, hall,
    )
    episodios = temporada.jogar()
    print(tabela(episodios))
    vitorias = {r: sum(e.placar.resultado == r for e in episodios) for r in ("red", "blue", "empate")}
    print(f"\nRed {vitorias['red']} × {vitorias['blue']} Blue ({vitorias['empate']} empates)")
    if modelo:
        print(f"Modelo {modelo.nome}: {modelo.chamadas} chamadas, {modelo.tokens} tokens, {modelo.segundos:.0f} s; "
              f"{len(modelo.cache)} decisões distintas")
    print(f"Registros em {args.saida}/ (confessionario.md tem o resumo de cada episódio)")


if __name__ == "__main__":
    main()
