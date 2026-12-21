"""Grava uma temporada do painel como replay público, para o GitHub Pages.

Uso:
    python -m darwin.replay salvar --feed resultados/painel.jsonl --nome ia-x-ia-semente-42 \\
        --titulo "IA × IA, semente 42"

O replay é o feed do painel passado por uma lista fechada: só saem os tipos de
evento e os campos que a página desenha. Qualquer campo novo fica de fora até
alguém colocá-lo aqui de propósito. Os horários viram segundos desde o início
da temporada, e uma linha com cara de flag derruba a gravação inteira.

Feeds do laboratório real só passam com --permitir-laboratorio: ali os alertas
vêm de um Wazuh de verdade e vale olhar antes de publicar.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import fields
from datetime import date
from pathlib import Path
from typing import Any

from .juiz import Placar

PLACAR = {f.name for f in fields(Placar)} | {"nota_red", "valida"}
CAMPOS: dict[str, set[str]] = {
    "temporada": {"modo", "semente", "rodadas"},
    "inicio": {"rodada", "red", "blue", "defesa", "duracao_s", "benignos"},
    "fala": {"rodada", "papel", "texto", "custo"},
    "acao": {"rodada", "t", "id", "tecnica", "fase", "sucesso", "objetivo"},
    "alerta": {"rodada", "t", "regra", "nivel", "papel", "descricao", "origem", "tecnicas"},
    "bloqueio": {"rodada", "t", "papel", "origem", "duracao_s"},
    "placar": PLACAR | {"rodada", "elo_red", "elo_blue", "red_contra_hall", "blue_contra_hall", "paredao"},
}
SUSPEITO = re.compile(r"DARWIN\{|BEGIN [A-Z ]*PRIVATE KEY|password\s*[:=]", re.IGNORECASE)
PASTA = Path("replays")


class Recusado(ValueError):
    pass


def limpar(linhas: list[str], permitir_laboratorio: bool = False) -> list[dict[str, Any]]:
    """Fica com a última temporada do feed, só com o que a página usa."""
    eventos = [json.loads(linha) for linha in linhas if linha.strip()]
    inicios = [i for i, e in enumerate(eventos) if e.get("tipo") == "temporada"]
    if not inicios:
        raise Recusado("o feed não tem nenhuma temporada")
    eventos = eventos[inicios[-1]:]
    if eventos[0].get("modo") == "laboratorio" and not permitir_laboratorio:
        raise Recusado("feed do laboratório real: revise e use --permitir-laboratorio")
    zero = eventos[0].get("relogio") or 0.0
    saida = []
    for ev in eventos:
        tipo = ev.get("tipo")
        if tipo not in CAMPOS:
            continue
        limpo = {"tipo": tipo, "relogio": round(float(ev.get("relogio") or zero) - zero, 3)}
        limpo.update({k: v for k, v in ev.items() if k in CAMPOS[tipo]})
        texto = json.dumps(limpo, ensure_ascii=False)
        if SUSPEITO.search(texto):
            raise Recusado(f"evento com conteúdo que não deve ser publicado: {texto[:120]}")
        saida.append(limpo)
    if not any(e["tipo"] == "placar" for e in saida):
        raise Recusado("a temporada não terminou nenhuma rodada")
    return saida


def salvar(feed: Path, nome: str, titulo: str, descricao: str = "", pasta: Path = PASTA,
           permitir_laboratorio: bool = False) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", nome):
        raise Recusado("nome: só letras minúsculas, números e hífen")
    eventos = limpar(feed.read_text(encoding="utf-8").splitlines(), permitir_laboratorio)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{nome}.jsonl"
    destino.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in eventos), encoding="utf-8")

    placares = [e for e in eventos if e["tipo"] == "placar"]
    contagem = {r: sum(p.get("resultado") == r for p in placares) for r in ("red", "blue", "empate")}
    temporada = eventos[0]
    item = {
        "arquivo": destino.name,
        "titulo": titulo,
        "descricao": descricao,
        "data": date.today().isoformat(),
        "modo": temporada.get("modo"),
        "rodadas": len(placares),
        "placar": f"Red {contagem['red']} × {contagem['blue']} Blue, {contagem['empate']} empates",
    }
    indice_arq = pasta / "indice.json"
    indice = json.loads(indice_arq.read_text(encoding="utf-8")) if indice_arq.exists() else []
    indice = [item] + [r for r in indice if r.get("arquivo") != destino.name]
    indice_arq.write_text(json.dumps(indice, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Grava temporadas do painel como replay público.")
    sub = ap.add_subparsers(dest="comando", required=True)
    s = sub.add_parser("salvar", help="filtra o feed e acrescenta ao índice de replays")
    s.add_argument("--feed", type=Path, default=Path("resultados/painel.jsonl"))
    s.add_argument("--nome", required=True, help="nome do arquivo, como ia-x-ia-semente-42")
    s.add_argument("--titulo", required=True)
    s.add_argument("--descricao", default="")
    s.add_argument("--pasta", type=Path, default=PASTA)
    s.add_argument("--permitir-laboratorio", action="store_true")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        destino = salvar(args.feed, args.nome, args.titulo, args.descricao, args.pasta, args.permitir_laboratorio)
    except Recusado as erro:
        sys.exit(f"Não gravei: {erro}")
    print(f"Replay em {destino}; índice em {args.pasta / 'indice.json'}")


if __name__ == "__main__":
    main()
