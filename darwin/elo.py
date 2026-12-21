"""Ranking Elo por versão de agente."""

from __future__ import annotations


def esperado(nota_a: float, nota_b: float) -> float:
    """Probabilidade de A vencer B segundo o Elo."""
    return 1.0 / (1.0 + 10 ** ((nota_b - nota_a) / 400.0))


class Elo:
    def __init__(self, k: float = 32.0, inicial: float = 1500.0) -> None:
        self.k = k
        self.inicial = inicial
        self.notas: dict[str, float] = {}

    def nota(self, versao: str) -> float:
        return self.notas.get(versao, self.inicial)

    def herdar(self, nova: str, anterior: str) -> None:
        """Uma versão nova começa com a nota da que a gerou."""
        self.notas.setdefault(nova, self.nota(anterior))

    def registrar(self, a: str, b: str, resultado_a: float) -> None:
        """``resultado_a``: 1 vitória de A, 0,5 empate, 0 derrota."""
        na, nb = self.nota(a), self.nota(b)
        ea = esperado(na, nb)
        self.notas[a] = na + self.k * (resultado_a - ea)
        self.notas[b] = nb + self.k * ((1.0 - resultado_a) - (1.0 - ea))
