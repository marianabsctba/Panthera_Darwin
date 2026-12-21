"""Hall da Fama: arquivo de versões antigas de cada time.

Coevolução pura anda em círculo (A vence B, B vence C, C vence A). Para medir
adaptação de verdade, a versão atual também enfrenta adversários do passado.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any


class HallDaFama:
    def __init__(self, diretorio: str | Path) -> None:
        self.diretorio = Path(diretorio)

    def _caminho(self, papel: str, versao: str) -> Path:
        return self.diretorio / papel / f"{versao}.json"

    def guardar(self, papel: str, versao: str, caderno: dict[str, Any]) -> None:
        caminho = self._caminho(papel, versao)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(caderno, ensure_ascii=False, indent=2), encoding="utf-8")

    def carregar(self, papel: str, versao: str) -> dict[str, Any]:
        return json.loads(self._caminho(papel, versao).read_text(encoding="utf-8"))

    def versoes(self, papel: str) -> list[str]:
        pasta = self.diretorio / papel
        if not pasta.exists():
            return []
        return sorted((p.stem for p in pasta.glob("*.json")), key=_ordem_versao)

    def sortear(self, papel: str, k: int, rng: random.Random, excluir: tuple[str, ...] = ()) -> list[str]:
        disponiveis = [v for v in self.versoes(papel) if v not in excluir]
        return rng.sample(disponiveis, min(k, len(disponiveis)))


def _ordem_versao(versao: str) -> tuple[str, int]:
    nome, _, numero = versao.rpartition("-v")
    return (nome, int(numero)) if numero.isdigit() else (versao, 0)
