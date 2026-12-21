"""Agentes de referência (sem LLM) e a interface que os agentes de IA seguem.

Os agentes de referência são a linha de base: se um agente de IA não vence
estes aqui, ele não está aprendendo nada que uma planilha não aprenda.

O que evolui é o caderno. Uma versão nova nasce do caderno da anterior depois
de cada rodada; o Hall da Fama guarda os cadernos antigos.
"""

from __future__ import annotations

import copy
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .formatos import AcaoRed, Alerta
from .juiz import Placar
from .simulador import CATALOGO, FASES, Defesa, POR_ID, por_fase


@dataclass
class RelatorioRed:
    """O que o Red fica sabendo depois da rodada: só o que um atacante veria."""

    acoes: list[AcaoRed]
    bloqueado_em: float | None
    objetivo_capturado: bool
    deteccoes: dict[str, float] | None = None  # só se a temporada revelar


@dataclass
class RelatorioBlue:
    placar: Placar
    alertas: list[Alerta]
    gabarito: list[AcaoRed] | None = None  # revisão pós-incidente (purple team)
    sla: float | None = 1.0
    sla_minimo: float = 0.95
    defesa: Defesa | None = None


@dataclass
class Agente(ABC):
    nome: str
    semente: int = 0
    geracao: int = 1
    caderno: dict[str, Any] = field(default_factory=dict)
    congelado: bool = False  # versões do Hall da Fama não aprendem

    papel = "?"

    def __post_init__(self) -> None:
        self.rng = random.Random(f"{self.nome}:{self.semente}")

    @property
    def versao(self) -> str:
        return f"{self.nome}-v{self.geracao}"

    def exportar(self) -> dict[str, Any]:
        return {"versao": self.versao, "caderno": copy.deepcopy(self.caderno)}

    @classmethod
    def do_hall(cls, dados: dict[str, Any], semente: int = 0) -> "Agente":
        nome, _, geracao = dados["versao"].rpartition("-v")
        agente = cls(nome=nome, semente=semente, geracao=int(geracao), caderno=copy.deepcopy(dados["caderno"]))
        agente.congelado = True
        return agente

    def evoluir(self) -> None:
        self.geracao += 1

    def paredao(self) -> str | None:
        return None


class AgenteRed(Agente):
    papel = "red"

    @abstractmethod
    def planejar(self) -> dict[str, list[str]]: ...

    @abstractmethod
    def aprender(self, relatorio: RelatorioRed) -> None: ...


class AgenteBlue(Agente):
    papel = "blue"

    @abstractmethod
    def defender(self, orcamento: int) -> Defesa: ...

    @abstractmethod
    def aprender(self, relatorio: RelatorioBlue) -> None: ...


class RedAdaptativo(AgenteRed):
    """Bandido com memória: prefere o que funcionou e foge do que o queimou."""

    exploracao = 0.15
    rodadas_no_paredao = 3

    def _stats(self) -> dict[str, dict[str, float]]:
        return self.caderno.setdefault("tecnicas", {})

    def _media(self, tec: str) -> float:
        s = self._stats().get(tec, {"usos": 0, "soma": 0.0})
        return (s["soma"] + 0.5) / (s["usos"] + 1)  # prior otimista: o que nunca tentou parece bom

    def planejar(self) -> dict[str, list[str]]:
        banidas = self.caderno.get("paredao", {})
        plano: dict[str, list[str]] = {}
        for fase in FASES:
            opcoes = [t for t in por_fase(fase) if t not in banidas] or por_fase(fase)
            opcoes.sort(key=lambda t: (-self._media(t), t))
            if len(opcoes) > 1 and self.rng.random() < self.exploracao:
                i = self.rng.randrange(1, len(opcoes))
                opcoes.insert(0, opcoes.pop(i))
            plano[fase] = opcoes
        return plano

    def _pontuar(self, tec: str, valor: float) -> None:
        s = self._stats().setdefault(tec, {"usos": 0, "soma": 0.0})
        s["usos"] += 1
        s["soma"] += valor

    def aprender(self, relatorio: RelatorioRed) -> None:
        if self.congelado:
            return
        paredao = self.caderno.setdefault("paredao", {})
        for tec in list(paredao):
            paredao[tec] -= 1
            if paredao[tec] <= 0:
                del paredao[tec]

        suspeita = None
        for acao in relatorio.acoes:
            if relatorio.bloqueado_em is not None and acao.ts >= relatorio.bloqueado_em:
                self._pontuar(acao.tecnica, -0.5)  # tentou e esbarrou no bloqueio
                continue
            detectada = relatorio.deteccoes is not None and acao.id in relatorio.deteccoes
            if acao.sucesso:
                valor = 0.3 if detectada else 1.0
                suspeita = acao.tecnica
            else:
                valor = -0.5
            if relatorio.objetivo_capturado:
                valor += 0.5
            self._pontuar(acao.tecnica, valor)
        if relatorio.bloqueado_em is not None and suspeita and relatorio.deteccoes is None:
            self._pontuar(suspeita, -1.0)  # sem ver os alertas, culpa o último passo antes do bloqueio

    def paredao(self) -> str | None:
        if self.congelado:
            return None
        candidatas = [
            (self._media(t), t)
            for t, s in self._stats().items()
            if s["usos"] >= 3 and t not in self.caderno.get("paredao", {})
        ]
        candidatas = [c for c in candidatas if c[0] < 0]
        if not candidatas:
            return None
        _, pior = min(candidatas)
        fase = POR_ID[pior].fase
        if len(por_fase(fase)) - sum(POR_ID[t].fase == fase for t in self.caderno.get("paredao", {})) <= 1:
            return None  # não elimina a última opção da fase
        self.caderno.setdefault("paredao", {})[pior] = self.rodadas_no_paredao
        self._stats()[pior] = {"usos": 0, "soma": 0.0}  # volta do paredão sem histórico
        return pior


class BlueAdaptativo(AgenteBlue):
    """Defensor com memória: cobre o que mais apareceu e corta regra que só dá falso positivo."""

    decaimento = 0.6
    exploracao = 0.2
    peso_fp = 0.15

    def defender(self, orcamento: int) -> Defesa:
        ameaca: dict[str, float] = self.caderno.get("ameaca", {})
        fp: dict[str, float] = self.caderno.get("fp", {})
        cega: dict[str, float] = self.caderno.get("cega", {})
        utilidade = {
            t.id: ameaca.get(t.id, 0.0) - self.peso_fp * fp.get(t.id, 0.0) - cega.get(t.id, 0.0)
            for t in CATALOGO
        }
        escolhidas = [t for t in sorted(utilidade, key=lambda t: (-utilidade[t], t)) if utilidade[t] > 0][:orcamento]
        restantes = [t.id for t in CATALOGO if t.id not in escolhidas]
        while len(escolhidas) < orcamento and restantes and (not escolhidas or self.rng.random() < self.exploracao):
            escolhidas.append(restantes.pop(self.rng.randrange(len(restantes))))
        limite = self.caderno.get("limite_fp_resposta", 1.0)
        bloqueia = [t for t in escolhidas if fp.get(t, 0.5) <= limite]
        return Defesa(regras=frozenset(escolhidas), bloqueia=frozenset(bloqueia))

    def aprender(self, relatorio: RelatorioBlue) -> None:
        if self.congelado:
            return
        ameaca = self.caderno.setdefault("ameaca", {})
        for tec in list(ameaca):
            ameaca[tec] *= self.decaimento
        if relatorio.gabarito is not None:
            vistas = [a.tecnica for a in relatorio.gabarito]
        else:
            vistas = [t for a in relatorio.alertas for t in a.tecnicas]
        for tec in vistas:
            ameaca[tec] = ameaca.get(tec, 0.0) + 1.0

        # Regra cega: cobriu a técnica, a técnica veio e nada disparou.
        if relatorio.gabarito is not None and relatorio.defesa is not None:
            cega = self.caderno.setdefault("cega", {})
            for acao in relatorio.gabarito:
                if acao.tecnica in relatorio.defesa.regras:
                    if acao.id in relatorio.placar.atrasos:
                        cega[acao.tecnica] = cega.get(acao.tecnica, 0.0) * 0.5
                    else:
                        cega[acao.tecnica] = cega.get(acao.tecnica, 0.0) + 0.5

        fp = self.caderno.setdefault("fp", {})
        ativas = {a.regra for a in relatorio.alertas}
        for regra, qtd in relatorio.placar.fp_por_regra.items():
            tec = regra.removeprefix("sim-")
            fp[tec] = 0.5 * fp.get(tec, float(qtd)) + 0.5 * qtd
        for regra in ativas:
            tec = regra.removeprefix("sim-")
            if tec in fp and regra not in relatorio.placar.fp_por_regra:
                fp[tec] *= 0.5
        # Calibra a coragem da resposta ativa: derrubou usuário, recua; perdeu a flag sem bloquear, avança.
        limite = self.caderno.get("limite_fp_resposta", 1.0)
        if relatorio.sla is not None and relatorio.sla < relatorio.sla_minimo:
            limite *= 0.5
        elif relatorio.placar.objetivo_capturado:
            limite += 0.5
        self.caderno["limite_fp_resposta"] = round(limite, 3)
