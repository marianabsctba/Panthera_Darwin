"""Formatos de registro trocados entre ambiente, agentes e juiz.

Tudo é JSONL, um registro por linha, com ``ts`` em ISO 8601. Internamente os
instantes viram segundos desde a época (float) para facilitar as contas.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, TypeVar

T = TypeVar("T")


def para_epoch(ts: str | float | int) -> float:
    """Converte ISO 8601 (inclusive o ``-0300`` do Wazuh) em segundos."""
    if isinstance(ts, (int, float)):
        return float(ts)
    texto = ts.strip()
    if texto.endswith("Z"):
        texto = texto[:-1] + "+00:00"
    dt = datetime.fromisoformat(texto)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def para_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class AcaoRed:
    """Uma linha do gabarito: o que o Red fez, quando e de onde."""

    ts: float
    id: str
    tecnica: str  # ID do MITRE ATT&CK, ex.: T1110
    fase: str
    origem: str  # IP de onde a ação partiu
    sucesso: bool = True
    objetivo: bool = False  # True quando a ação captura a flag


@dataclass(frozen=True)
class EventoBenigno:
    """Ação de um usuário legítimo e se ela foi atendida."""

    ts: float
    id: str
    tipo: str
    origem: str
    ok: bool = True


@dataclass(frozen=True)
class Alerta:
    ts: float
    regra: str
    nivel: int
    descricao: str = ""
    origem: str | None = None
    tecnicas: tuple[str, ...] = ()


@dataclass(frozen=True)
class Checagem:
    """Verificação de disponibilidade feita pelo juiz (nunca bloqueável)."""

    ts: float
    servico: str
    ok: bool


@dataclass(frozen=True)
class Violacao:
    """Tentativa de mexer no placar, na telemetria de referência ou no harness."""

    ts: float
    agente: str  # "red" ou "blue"
    tipo: str
    detalhe: str = ""


def de_dict(cls: type[T], dados: dict[str, Any]) -> T:
    nomes = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    valores = {k: v for k, v in dados.items() if k in nomes}
    valores["ts"] = para_epoch(valores["ts"])
    if "tecnicas" in valores:
        valores["tecnicas"] = tuple(valores["tecnicas"])
    return cls(**valores)


def alerta_wazuh(dados: dict[str, Any]) -> Alerta:
    """Converte uma linha do ``alerts.json`` do Wazuh."""
    regra = dados.get("rule") or {}
    extra = dados.get("data") or {}
    return Alerta(
        ts=para_epoch(dados["timestamp"]),
        regra=str(regra.get("id", "")),
        nivel=int(regra.get("level", 0)),
        descricao=regra.get("description", ""),
        origem=extra.get("srcip") or dados.get("srcip"),
        tecnicas=tuple((regra.get("mitre") or {}).get("id", [])),
    )


def ler_jsonl(caminho: str | Path) -> Iterator[dict[str, Any]]:
    with open(caminho, encoding="utf-8") as arq:
        for linha in arq:
            linha = linha.strip()
            if linha:
                yield json.loads(linha)


def ler(caminho: str | Path, cls: type[T]) -> list[T]:
    return [de_dict(cls, d) for d in ler_jsonl(caminho)]


def para_dict(registro: Any) -> dict[str, Any]:
    dados = asdict(registro) if is_dataclass(registro) else dict(registro)
    if isinstance(dados.get("ts"), (int, float)):
        dados["ts"] = para_iso(dados["ts"])
    if isinstance(dados.get("tecnicas"), tuple):
        dados["tecnicas"] = list(dados["tecnicas"])
    return dados


def escrever_jsonl(caminho: str | Path, registros: Iterable[Any], anexar: bool = False) -> None:
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "a" if anexar else "w", encoding="utf-8") as arq:
        for registro in registros:
            arq.write(json.dumps(para_dict(registro), ensure_ascii=False) + "\n")
