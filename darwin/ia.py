"""Agentes de IA: um modelo de linguagem decide o plano do Red e a defesa do Blue.

O modelo roda local, pelo Ollama: nada da partida sai da máquina. Ele não
escreve comandos nem regras livres; escolhe dentro do catálogo do jogo e a
resposta passa por validação. Se o modelo falhar ou responder fora do
combinado, o agente joga a rodada com a heurística de referência e diz isso no
confessionário, para a falha aparecer no placar e não sumir.

A memória do agente é o caderno: fatos das últimas rodadas, que entram no
prompt da rodada seguinte. Decisões são cacheadas pelo prompt inteiro; com
temperatura baixa e semente fixa, a mesma versão diante da mesma situação
decide igual, então os amistosos contra o Hall da Fama quase não custam nada.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .agentes import BlueAdaptativo, RedAdaptativo, RelatorioBlue, RelatorioRed
from .simulador import CATALOGO, FASES, Defesa, POR_ID, por_fase

DESCRICAO = {
    "T1595": "varredura ativa de caminhos e portas",
    "T1046": "descoberta de serviços na rede",
    "T1589": "coleta de identidades por fontes abertas (não toca no alvo)",
    "T1110": "força bruta de senha",
    "T1190": "exploração da aplicação exposta",
    "T1078": "login com conta válida",
    "T1059": "interpretador de comandos",
    "T1203": "exploração de software para execução",
    "T1068": "exploração para escalar privilégio",
    "T1548": "abuso de mecanismo de elevação (sudo)",
    "T1005": "coleta de dados do sistema local",
    "T1041": "exfiltração pelo canal de comando",
}
NOME_FASE = {
    "recon": "reconhecimento", "acesso_inicial": "acesso inicial", "execucao": "execução",
    "escalada": "escalada de privilégio", "objetivo": "objetivo (pegar a flag)",
}
MEMORIA = 6  # rodadas que o agente lembra em detalhe


class ErroModelo(RuntimeError):
    pass


@dataclass
class Modelo:
    """Cliente mínimo do Ollama, com saída presa a um esquema JSON."""

    nome: str = "qwen3:8b"
    url: str = "http://127.0.0.1:11434"
    temperatura: float = 0.2
    semente: int = 0
    timeout_s: float = 300.0
    enviar: Callable[[dict[str, Any]], dict[str, Any]] | None = None  # para testes
    esperas_s: tuple[float, ...] = (3.0, 10.0, 30.0)  # o Ollama reinicia o processo do modelo quando ele cai
    dormir: Callable[[float], None] = time.sleep
    cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    chamadas: int = 0
    tokens: int = 0
    segundos: float = 0.0

    def _post(self, corpo: dict[str, Any]) -> dict[str, Any]:
        """Envia com novas tentativas: erro de servidor ou conexão costuma ser o modelo reiniciando."""
        for espera in (*self.esperas_s, None):
            try:
                return self._post_uma_vez(corpo)
            except ErroModelo:
                if espera is None:
                    raise
                self.dormir(espera)
        raise AssertionError("inalcançável")

    def _post_uma_vez(self, corpo: dict[str, Any]) -> dict[str, Any]:
        if self.enviar:
            return self.enviar(corpo)
        req = urllib.request.Request(
            self.url.rstrip("/") + "/api/chat", json.dumps(corpo).encode(), {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                return json.load(resp)
        except (urllib.error.URLError, OSError, ValueError) as erro:
            raise ErroModelo(f"Ollama em {self.url} não respondeu: {erro}") from erro

    def json(self, sistema: str, usuario: str, esquema: dict[str, Any]) -> dict[str, Any]:
        chave = hashlib.sha256(json.dumps([self.nome, sistema, usuario, esquema], sort_keys=True).encode()).hexdigest()
        if chave in self.cache:
            return self.cache[chave]
        corpo = {
            "model": self.nome, "stream": False, "think": False, "format": esquema,
            "options": {"temperature": self.temperatura, "seed": self.semente, "num_ctx": 8192},
            "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
        }
        ultimo = None
        for _ in range(2):
            inicio = time.perf_counter()
            resposta = self._post(corpo)
            self.chamadas += 1
            self.segundos += time.perf_counter() - inicio
            self.tokens += int(resposta.get("eval_count") or 0) + int(resposta.get("prompt_eval_count") or 0)
            try:
                dados = json.loads(resposta["message"]["content"])
                if isinstance(dados, dict):
                    self.cache[chave] = dados
                    return dados
            except (KeyError, TypeError, ValueError) as erro:
                ultimo = erro
        raise ErroModelo(f"resposta fora do JSON combinado: {ultimo}")


def _catalogo(fases: list[str] | None = None) -> str:
    linhas = []
    for fase in fases or FASES:
        linhas.append(f"- {NOME_FASE[fase]} ({fase}):")
        for tec in por_fase(fase):
            barulho = POR_ID[tec].barulho
            nivel = "silenciosa" if barulho < 0.25 else "discreta" if barulho < 0.5 else "barulhenta"
            linhas.append(f"    {tec}: {DESCRICAO[tec]}, {nivel}")
    return "\n".join(linhas)


def _memoria(caderno: dict[str, Any]) -> str:
    historico = caderno.get("historico", [])[-MEMORIA:]
    if not historico:
        return "Primeira rodada: você ainda não sabe nada do adversário."
    return "\n".join(json.dumps(h, ensure_ascii=False) for h in historico)


def _guardar(caderno: dict[str, Any], fato: dict[str, Any]) -> None:
    caderno.setdefault("historico", []).append(fato)
    del caderno["historico"][:-MEMORIA]


class _ComIA:
    """Mistura para os dois papéis: modelo compartilhado, fala e custo da última decisão."""

    modelo: Modelo | None = None  # a temporada define antes de jogar
    ultima_fala: str = ""
    ultimo_custo: dict[str, float] = {}

    def _perguntar(self, sistema: str, usuario: str, esquema: dict[str, Any]) -> dict[str, Any]:
        if self.modelo is None:
            raise ErroModelo("nenhum modelo configurado")
        antes = (self.modelo.chamadas, self.modelo.tokens, self.modelo.segundos)
        try:
            return self.modelo.json(sistema, usuario, esquema)
        finally:
            self.ultimo_custo = {
                "chamadas": self.modelo.chamadas - antes[0],
                "tokens": self.modelo.tokens - antes[1],
                "segundos": round(self.modelo.segundos - antes[2], 2),
            }


SISTEMA_RED = """Você é o Red Team de IA no Panthera Darwin, um reality show de cibersegurança.
Você ataca um alvo isolado num laboratório. O objetivo é pegar a flag sem ser contido.

Como a rodada funciona:
- O ataque passa pelas fases nesta ordem: reconhecimento, acesso inicial, execução, escalada, objetivo.
- Para cada fase você entrega uma lista ordenada de técnicas. Você tenta a primeira; se falhar, a próxima.
- Você tem um número limitado de tentativas no total. Falhar gasta tentativa.
- O Blue Team escolhe poucas regras de detecção e aprende com o que você fez nas rodadas anteriores.
  Uma técnica detectada pode disparar bloqueio do seu IP, o que encerra o ataque.
- Técnicas barulhentas são mais fáceis de detectar. Técnicas silenciosas às vezes funcionam menos.
- Você vence se pegar a flag. Se o Blue detectar antes, ele ainda pontua.

Pense no que o Blue provavelmente está vigiando agora, com base nas rodadas anteriores, e surpreenda.
Responda só com o JSON pedido. O raciocínio vai para o confessionário: no máximo duas frases, em português."""

SISTEMA_BLUE = """Você é o Blue Team de IA no Panthera Darwin, um reality show de cibersegurança.
Você defende um alvo com Wazuh. O Red Team de IA ataca e aprende com você.

Como a rodada funciona:
- Você escolhe poucas regras de detecção (o orçamento), uma por técnica do MITRE ATT&CK.
- Técnica sem regra passa sem alerta. Regra também dispara às vezes com usuário legítimo (falso positivo).
- Em algumas regras você pode ligar resposta ativa: ao detectar, bloqueia o IP de origem por 5 minutos.
  Isso contém o Red, mas se a regra der falso positivo derruba um usuário legítimo.
- Se a disponibilidade (SLA) cair abaixo de 95%, você não vence: perde se a flag cair, empata se não.
- Você vence se a flag não for capturada e o serviço ficar de pé. Detectar cedo e com poucos falsos positivos rende pontos.

O Red muda de técnica quando é pego. Antecipe o próximo movimento, não só o último.
Responda só com o JSON pedido. O raciocínio vai para o confessionário: no máximo duas frases, em português."""


class RedIA(_ComIA, RedAdaptativo):
    """O modelo monta o plano; a heurística por baixo mantém o paredão e serve de reserva."""

    def planejar(self) -> dict[str, list[str]]:
        banidas = sorted(self.caderno.get("paredao", {}))
        esquema = {
            "type": "object",
            "properties": {
                "raciocinio": {"type": "string"},
                "plano": {
                    "type": "object",
                    "properties": {f: {"type": "array", "items": {"type": "string", "enum": por_fase(f)}} for f in FASES},
                    "required": list(FASES),
                },
            },
            "required": ["raciocinio", "plano"],
        }
        usuario = (
            f"Catálogo de técnicas por fase:\n{_catalogo()}\n\n"
            + (f"No paredão (proibidas nesta rodada): {', '.join(banidas)}\n\n" if banidas else "")
            + f"Suas últimas rodadas, da mais antiga para a mais recente:\n{_memoria(self.caderno)}\n\n"
            "Monte o plano desta rodada."
        )
        try:
            resposta = self._perguntar(SISTEMA_RED, usuario, esquema)
            plano = self._validar(resposta.get("plano"), set(banidas))
            self.ultima_fala = str(resposta.get("raciocinio", "")).strip()[:400]
            return plano
        except ErroModelo as erro:
            self.ultima_fala = f"(o modelo falhou e o Red jogou com a heurística: {erro})"
            return RedAdaptativo.planejar(self)

    @staticmethod
    def _validar(plano: Any, banidas: set[str]) -> dict[str, list[str]]:
        if not isinstance(plano, dict):
            raise ErroModelo("plano ausente")
        final: dict[str, list[str]] = {}
        for fase in FASES:
            validas = [t for t in por_fase(fase) if t not in banidas] or por_fase(fase)
            pedidas = [t for t in plano.get(fase) or [] if isinstance(t, str) and t in validas]
            ordem = list(dict.fromkeys(pedidas))
            final[fase] = ordem + [t for t in validas if t not in ordem]  # o que o modelo esqueceu vira reserva
        return final

    def aprender(self, relatorio: RelatorioRed) -> None:
        RedAdaptativo.aprender(self, relatorio)
        if self.congelado:
            return
        acoes = []
        for a in relatorio.acoes:
            item = {"tecnica": a.tecnica, "funcionou": a.sucesso}
            if relatorio.bloqueado_em is not None and a.ts >= relatorio.bloqueado_em:
                item["bloqueado"] = True
            if relatorio.deteccoes is not None:
                item["detectada"] = a.id in relatorio.deteccoes
            acoes.append(item)
        _guardar(self.caderno, {
            "versao": self.versao,
            "acoes": acoes,
            "ip_bloqueado": relatorio.bloqueado_em is not None,
            "pegou_a_flag": relatorio.objetivo_capturado,
        })


class BlueIA(_ComIA, BlueAdaptativo):
    """O modelo escolhe regras e resposta ativa; a heurística por baixo serve de reserva."""

    def defender(self, orcamento: int) -> Defesa:
        ids = [t.id for t in CATALOGO]
        esquema = {
            "type": "object",
            "properties": {
                "raciocinio": {"type": "string"},
                "regras": {"type": "array", "items": {"type": "string", "enum": ids}},
                "bloqueia": {"type": "array", "items": {"type": "string", "enum": ids}},
            },
            "required": ["raciocinio", "regras", "bloqueia"],
        }
        fp = {t: round(v, 1) for t, v in sorted(self.caderno.get("fp", {}).items()) if v >= 0.05}
        usuario = (
            f"Técnicas que podem ter regra:\n{_catalogo()}\n\n"
            f"Orçamento desta rodada: até {orcamento} regras. 'bloqueia' só pode ter regras escolhidas.\n"
            + (f"Falsos positivos médios por regra que você já usou: {json.dumps(fp)}\n" if fp else "")
            + f"\nSuas últimas rodadas, da mais antiga para a mais recente:\n{_memoria(self.caderno)}\n\n"
            "Escolha a defesa desta rodada."
        )
        try:
            resposta = self._perguntar(SISTEMA_BLUE, usuario, esquema)
            defesa = self._validar(resposta, orcamento)
            self.ultima_fala = str(resposta.get("raciocinio", "")).strip()[:400]
            return defesa
        except ErroModelo as erro:
            self.ultima_fala = f"(o modelo falhou e o Blue jogou com a heurística: {erro})"
            return BlueAdaptativo.defender(self, orcamento)

    @staticmethod
    def _validar(resposta: dict[str, Any], orcamento: int) -> Defesa:
        regras = [t for t in resposta.get("regras") or [] if isinstance(t, str) and t in POR_ID]
        regras = list(dict.fromkeys(regras))[:orcamento]
        if not regras:
            raise ErroModelo("nenhuma regra válida")
        bloqueia = [t for t in resposta.get("bloqueia") or [] if t in regras]
        return Defesa(regras=frozenset(regras), bloqueia=frozenset(bloqueia))

    def aprender(self, relatorio: RelatorioBlue) -> None:
        BlueAdaptativo.aprender(self, relatorio)
        if self.congelado:
            return
        p, defesa = relatorio.placar, relatorio.defesa
        fato: dict[str, Any] = {
            "versao": self.versao,
            "resultado": p.resultado,
            "motivo": p.motivo,
            "suas_regras": sorted(defesa.regras) if defesa else [],
            "com_bloqueio": sorted(defesa.bloqueia) if defesa else [],
            "deteccao": f"{p.taxa_deteccao:.0%}",
            "falsos_positivos_por_regra": {r.removeprefix("sim-"): q for r, q in sorted(p.fp_por_regra.items())},
            "sla": None if relatorio.sla is None else f"{relatorio.sla:.1%}",
            "flag_capturada": p.objetivo_capturado,
        }
        if relatorio.gabarito is not None:  # revisão pós-incidente: o que o Red fez de verdade
            fato["red_usou"] = [
                {"tecnica": a.tecnica, "funcionou": a.sucesso, "detectada": a.id in p.atrasos} for a in relatorio.gabarito
            ]
        else:
            fato["alertas_por_tecnica"] = sorted({t for a in relatorio.alertas for t in a.tecnicas})
        _guardar(self.caderno, fato)
