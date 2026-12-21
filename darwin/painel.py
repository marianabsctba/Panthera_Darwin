"""Painel ao vivo: a temporada vira eventos JSONL e o navegador os recebe por SSE.

Quem joga (temporada simulada ou laboratório real) escreve com ``Feed``; o
servidor só lê o arquivo e repassa. Os dois lados não se conhecem: dá para abrir
o painel no meio da temporada, ou reassistir uma temporada gravada.

    python -m darwin.painel --feed resultados/painel.jsonl
    # no besafe2: ssh -L 8765:127.0.0.1:8765 besafe2, e abra http://127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PAGINA = Path(__file__).with_name("painel.html")
ESTATICO = Path(__file__).with_name("estatico")
# Só estes arquivos saem de /estatico/: nada de caminho vindo da URL chegar ao disco.
ARQUIVOS = {
    "pantera.webp": ("pantera.webp", "image/webp"),
    "fontes/MrDeHaviland-Regular.woff2": ("fontes/MrDeHaviland-Regular.woff2", "font/woff2"),
}


class Feed:
    """Escreve os eventos do painel. Seguro para várias threads."""

    def __init__(self, caminho: str | Path) -> None:
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._trava = threading.Lock()

    def reiniciar(self, **dados: Any) -> None:
        with self._trava:
            self.caminho.write_text(self._linha("temporada", dados), encoding="utf-8")

    def emitir(self, tipo: str, **dados: Any) -> None:
        with self._trava:
            with open(self.caminho, "a", encoding="utf-8") as arq:
                arq.write(self._linha(tipo, dados))

    @staticmethod
    def _linha(tipo: str, dados: dict[str, Any]) -> str:
        return json.dumps({"tipo": tipo, "relogio": time.time(), **dados}, ensure_ascii=False, default=str) + "\n"


def _servidor(feed: Path) -> type[BaseHTTPRequestHandler]:
    class Painel(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                corpo = PAGINA.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)
            elif self.path == "/eventos":
                self._eventos()
            elif self.path.startswith("/estatico/") and self.path[len("/estatico/"):] in ARQUIVOS:
                nome, tipo = ARQUIVOS[self.path[len("/estatico/"):]]
                corpo = (ESTATICO / nome).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(corpo)))
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                self.wfile.write(corpo)
            else:
                self.send_error(404)

        def _enviar(self, texto: str) -> None:
            self.wfile.write(texto.encode("utf-8"))
            self.wfile.flush()

        def _eventos(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            posicao, resto, silencio = 0, "", time.time()
            try:
                while True:
                    tamanho = feed.stat().st_size if feed.exists() else 0
                    if tamanho < posicao:  # temporada nova: arquivo truncado
                        posicao, resto = 0, ""
                        self._enviar('data: {"tipo": "reinicio"}\n\n')
                    if tamanho > posicao:
                        with open(feed, encoding="utf-8") as arq:
                            arq.seek(posicao)
                            bloco = arq.read()
                            posicao = arq.tell()
                        linhas = (resto + bloco).split("\n")
                        resto = linhas.pop()
                        for linha in linhas:
                            if linha.strip():
                                self._enviar(f"data: {linha}\n\n")
                        silencio = time.time()
                    elif time.time() - silencio > 15:
                        self._enviar(": vivo\n\n")
                        silencio = time.time()
                    time.sleep(0.25)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

    return Painel


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Painel ao vivo do Panthera Darwin.")
    ap.add_argument("--feed", type=Path, default=Path("resultados/painel.jsonl"))
    ap.add_argument("--porta", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1", help="mantenha 127.0.0.1 e use túnel SSH")
    args = ap.parse_args(argv)
    servidor = ThreadingHTTPServer((args.host, args.porta), _servidor(args.feed))
    servidor.daemon_threads = True
    print(f"painel em http://{args.host}:{args.porta} lendo {args.feed}", flush=True)
    servidor.serve_forever()


if __name__ == "__main__":
    main()
