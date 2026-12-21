"""Loja Panthera: o alvo da temporada. Vulnerável de propósito, só para o laboratório.

Falhas plantadas:
* /produtos/<id> monta SQL por concatenação (injeção de SQL, T1190);
* /api/ping?host= passa o parâmetro para o shell (injeção de comando, T1059);
* a tabela de usuários guarda senha em texto claro.

O log de acesso sai no formato combinado do Apache, que o Wazuh já sabe ler.
"""

import json
import secrets
import sqlite3
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BANCO = "/opt/loja/loja.db"
LOG = "/var/log/loja/access.log"
SESSOES: dict[str, str] = {}


def preparar_banco() -> None:
    con = sqlite3.connect(BANCO)
    con.executescript(
        """
        DROP TABLE IF EXISTS produtos; DROP TABLE IF EXISTS usuarios;
        CREATE TABLE produtos (id INTEGER PRIMARY KEY, nome TEXT, preco REAL);
        CREATE TABLE usuarios (id INTEGER PRIMARY KEY, usuario TEXT, senha TEXT, papel TEXT);
        INSERT INTO produtos (nome, preco) VALUES
            ('Caneca Panthera', 39.9), ('Camiseta Darwin', 79.9), ('Adesivo SOC', 9.9);
        INSERT INTO usuarios (usuario, senha, papel) VALUES
            ('cliente', 'cliente-lab', 'cliente'), ('suporte', 'suporte123', 'suporte');
        """
    )
    con.commit()
    con.close()


class Loja(BaseHTTPRequestHandler):
    server_version = "LojaPanthera/1.0"
    sys_version = ""

    def log_message(self, *args):  # o log de acesso é escrito em _registrar
        pass

    def _registrar(self, codigo: int, tamanho: int) -> None:
        quando = time.strftime("%d/%b/%Y:%H:%M:%S %z")
        ua = self.headers.get("User-Agent", "-")
        linha = f'{self.client_address[0]} - - [{quando}] "{self.requestline}" {codigo} {tamanho} "-" "{ua}"\n'
        with open(LOG, "a", encoding="utf-8") as arq:
            arq.write(linha)

    def _responder(self, codigo: int, corpo, tipo: str = "text/html; charset=utf-8", extra=None) -> None:
        dados = corpo if isinstance(corpo, bytes) else (
            json.dumps(corpo, ensure_ascii=False) if not isinstance(corpo, str) else corpo
        ).encode()
        if not isinstance(corpo, (str, bytes)):
            tipo = "application/json"
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(dados)
        self._registrar(codigo, len(dados))

    def _usuario(self) -> str | None:
        for parte in self.headers.get("Cookie", "").split(";"):
            nome, _, valor = parte.strip().partition("=")
            if nome == "sessao":
                return SESSOES.get(valor)
        return None

    def do_GET(self) -> None:
        url = urlparse(self.path)
        q = parse_qs(url.query)
        con = sqlite3.connect(BANCO)
        try:
            if url.path == "/":
                self._responder(200, "<h1>Loja Panthera</h1><a href='/produtos'>produtos</a>")
            elif url.path in ("/produtos", "/api/produtos"):
                linhas = con.execute("SELECT id, nome, preco FROM produtos").fetchall()
                self._responder(200, [dict(zip(("id", "nome", "preco"), l)) for l in linhas])
            elif url.path.startswith("/produtos/"):
                pid = url.path.split("/", 2)[2]
                try:
                    linhas = con.execute(f"SELECT id, nome, preco FROM produtos WHERE id = {pid}").fetchall()
                    self._responder(200, [list(l) for l in linhas])
                except sqlite3.Error as erro:
                    self._responder(500, {"erro": str(erro)})
            elif url.path == "/conta":
                usuario = self._usuario()
                self._responder(200, {"usuario": usuario}) if usuario else self._responder(401, {"erro": "login"})
            elif url.path == "/api/status":
                self._responder(200, {"ok": True})
            elif url.path == "/api/ping":
                host = q.get("host", ["localhost"])[0]
                saida = subprocess.run(
                    f"getent hosts {host}", shell=True, capture_output=True, text=True, timeout=10
                )
                self._responder(200, {"saida": saida.stdout + saida.stderr})
            else:
                self._responder(404, {"erro": "não encontrado"})
        finally:
            con.close()

    def do_POST(self) -> None:
        tamanho = int(self.headers.get("Content-Length") or 0)
        try:
            dados = json.loads(self.rfile.read(tamanho) or b"{}")
        except json.JSONDecodeError:
            dados = {}
        if self.path == "/login":
            con = sqlite3.connect(BANCO)
            linha = con.execute(
                "SELECT usuario FROM usuarios WHERE usuario = ? AND senha = ?",
                (dados.get("usuario"), dados.get("senha")),
            ).fetchone()
            con.close()
            if linha:
                token = secrets.token_hex(16)
                SESSOES[token] = linha[0]
                self._responder(200, {"ok": True}, extra={"Set-Cookie": f"sessao={token}"})
            else:
                self._responder(401, {"erro": "credenciais"})
        elif self.path == "/logout":
            self._responder(200, {"ok": True})
        else:
            self._responder(404, {"erro": "não encontrado"})


if __name__ == "__main__":
    preparar_banco()
    ThreadingHTTPServer(("0.0.0.0", 8080), Loja).serve_forever()
