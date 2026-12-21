import random
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from darwin.benigno import Passo, checagem, navegador, requisitar, usuarios


class _Alvo(BaseHTTPRequestHandler):
    def _responder(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))  # sem ler o corpo, o Windows manda RST
        codigo = 500 if self.path == "/quebrado" else 404 if self.path == "/sumiu" else 200
        if self.path == "/conta" and "sessao=abc" not in self.headers.get("Cookie", ""):
            codigo = 401
        self.send_response(codigo)
        if self.path == "/login":
            self.send_header("Set-Cookie", "sessao=abc")
        self.end_headers()
        self.wfile.write(b"ok")

    do_GET = do_POST = _responder

    def log_message(self, *args):
        pass


class Relogio:
    """Relógio falso: cada 'dormir' avança o tempo sem esperar de verdade."""

    def __init__(self):
        self.agora = 1_000.0

    def __call__(self):
        return self.agora

    def dormir(self, s):
        self.agora += s


class TestBenigno(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servidor = ThreadingHTTPServer(("127.0.0.1", 0), _Alvo)
        cls.alvo = f"http://127.0.0.1:{cls.servidor.server_port}"
        threading.Thread(target=cls.servidor.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()

    def test_codigos(self):
        self.assertTrue(requisitar(self.alvo, Passo("x", "GET", "/")))
        self.assertTrue(requisitar(self.alvo, Passo("x", "GET", "/sumiu")))  # 404 ainda é serviço de pé
        self.assertFalse(requisitar(self.alvo, Passo("x", "GET", "/quebrado")))
        self.assertTrue(requisitar(self.alvo, Passo("x", "POST", "/login", {"a": 1})))

    def test_servico_fora_conta_como_falha(self):
        self.assertFalse(requisitar("http://127.0.0.1:9", Passo("x", "GET", "/"), timeout=1))

    def test_visita_guarda_o_cookie_de_sessao(self):
        visita = navegador()
        requisitar(self.alvo, Passo("login", "POST", "/login", {"usuario": "c"}), abridor=visita)
        with visita.open(self.alvo + "/conta") as resp:
            self.assertEqual(resp.status, 200)  # sem o cookie, a loja devolveria 401 e o Wazuh acusaria erro web

    def test_usuarios_e_checagem(self):
        relogio = Relogio()
        eventos = usuarios(self.alvo, "10.66.0.21", 300, 30, random.Random(1), relogio, relogio.dormir)
        self.assertTrue(eventos)
        self.assertTrue(all(e.ok and e.origem == "10.66.0.21" for e in eventos))
        self.assertEqual(len({e.id for e in eventos}), len(eventos))
        relogio = Relogio()
        checagens = checagem(self.alvo, 300, 60, relogio, relogio.dormir)
        self.assertEqual(len(checagens), 5)


if __name__ == "__main__":
    unittest.main()
