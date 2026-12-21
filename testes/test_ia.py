import json
import tempfile
import unittest
from pathlib import Path

from darwin.agentes import RelatorioRed
from darwin.formatos import AcaoRed
from darwin.hall import HallDaFama
from darwin.ia import MEMORIA, BlueIA, ErroModelo, Modelo, RedIA
from darwin.simulador import FASES, por_fase
from darwin.temporada import Config, Temporada


def falso(conteudo):
    """Modelo falso: devolve sempre o mesmo conteúdo e conta as chamadas."""
    chamadas = []

    def enviar(corpo):
        chamadas.append(corpo)
        texto = conteudo(corpo) if callable(conteudo) else conteudo
        return {"message": {"content": texto if isinstance(texto, str) else json.dumps(texto)}, "eval_count": 10}

    return Modelo(enviar=enviar), chamadas


class TestIA(unittest.TestCase):
    def setUp(self):
        RedIA.modelo = BlueIA.modelo = None

    def test_plano_do_red_e_validado_e_completado(self):
        modelo, _ = falso({"raciocinio": "vou de mansinho", "plano": {
            "recon": ["T1589", "T1589", "T1110"],  # repetida e de outra fase
            "acesso_inicial": ["T9999", "T1078"],  # inexistente
        }})
        RedIA.modelo = modelo
        red = RedIA("red-ia")
        plano = red.planejar()
        self.assertEqual(plano["recon"][0], "T1589")
        self.assertEqual(sorted(plano["recon"]), sorted(por_fase("recon")))
        self.assertEqual(plano["acesso_inicial"][0], "T1078")
        self.assertEqual(set(plano), set(FASES))  # fase esquecida vira a ordem padrão
        self.assertEqual(red.ultima_fala, "vou de mansinho")

    def test_red_respeita_o_paredao(self):
        modelo, _ = falso({"raciocinio": "x", "plano": {"acesso_inicial": ["T1110", "T1190"]}})
        RedIA.modelo = modelo
        red = RedIA("red-ia", caderno={"paredao": {"T1110": 2}})
        self.assertNotIn("T1110", red.planejar()["acesso_inicial"])

    def test_blue_respeita_orcamento_e_bloqueio_so_em_regra_escolhida(self):
        modelo, _ = falso({"raciocinio": "fecho a porta", "regras": ["T1110", "T1110", "T1059", "T1046", "T1005"],
                           "bloqueia": ["T1110", "T1548"]})
        BlueIA.modelo = modelo
        defesa = BlueIA("blue-ia").defender(3)
        self.assertEqual(defesa.regras, frozenset({"T1110", "T1059", "T1046"}))
        self.assertEqual(defesa.bloqueia, frozenset({"T1110"}))

    def test_resposta_quebrada_cai_na_heuristica_e_avisa(self):
        modelo, chamadas = falso("isto não é json")
        BlueIA.modelo = modelo
        blue = BlueIA("blue-ia")
        defesa = blue.defender(4)
        self.assertTrue(defesa.regras)
        self.assertIn("heurística", blue.ultima_fala)
        self.assertEqual(len(chamadas), 2)  # tenta de novo uma vez antes de desistir

    def test_servidor_caido_tenta_de_novo_antes_de_desistir(self):
        tentativas = []

        def enviar(corpo):
            tentativas.append(1)
            if len(tentativas) < 3:
                raise ErroModelo("HTTP Error 500")
            return {"message": {"content": json.dumps({"raciocinio": "voltei", "regras": ["T1110"], "bloqueia": []})}}

        esperas = []
        BlueIA.modelo = Modelo(enviar=enviar, dormir=esperas.append)
        blue = BlueIA("blue-ia")
        self.assertEqual(blue.defender(3).regras, frozenset({"T1110"}))
        self.assertEqual(blue.ultima_fala, "voltei")
        self.assertEqual(esperas, [3.0, 10.0])

    def test_servidor_que_nao_volta_cai_na_heuristica(self):
        def enviar(corpo):
            raise ErroModelo("HTTP Error 500")

        BlueIA.modelo = Modelo(enviar=enviar, dormir=lambda s: None)
        blue = BlueIA("blue-ia")
        self.assertTrue(blue.defender(3).regras)
        self.assertIn("heurística", blue.ultima_fala)

    def test_mesma_situacao_nao_chama_o_modelo_de_novo(self):
        modelo, chamadas = falso({"raciocinio": "x", "regras": ["T1110"], "bloqueia": []})
        BlueIA.modelo = modelo
        BlueIA("blue-ia").defender(3)
        BlueIA("blue-ia").defender(3)
        self.assertEqual(len(chamadas), 1)
        self.assertEqual(BlueIA("blue-ia").ultimo_custo, {})

    def test_memoria_tem_limite(self):
        red = RedIA("red-ia")
        for i in range(MEMORIA + 3):
            acao = AcaoRed(ts=float(i), id=f"r{i}", tecnica="T1046", fase="recon", origem="10.66.0.9", sucesso=True)
            red.aprender(RelatorioRed(acoes=[acao], bloqueado_em=None, objetivo_capturado=False))
        self.assertEqual(len(red.caderno["historico"]), MEMORIA)

    def test_temporada_ia_contra_ia(self):
        def responder(corpo):
            if "plano" in corpo["format"]["properties"]:
                return {"raciocinio": "testando a porta dos fundos", "plano": {"acesso_inicial": ["T1078"]}}
            return {"raciocinio": "vigio a força bruta", "regras": ["T1110", "T1078", "T1059"], "bloqueia": ["T1078"]}

        modelo, chamadas = falso(responder)
        RedIA.modelo = BlueIA.modelo = modelo
        with tempfile.TemporaryDirectory() as pasta:
            cfg = Config(rodadas=3, semente=5, amistosos=1, saida=Path(pasta), painel=Path(pasta) / "painel.jsonl")
            episodios = Temporada(RedIA("red-ia"), BlueIA("blue-ia"), cfg, HallDaFama(Path(pasta) / "hall")).jogar()
            feed = [json.loads(linha) for linha in (Path(pasta) / "painel.jsonl").read_text(encoding="utf-8").splitlines()]
            confessionario = (Path(pasta) / "confessionario.md").read_text(encoding="utf-8")
        self.assertEqual(len(episodios), 3)
        self.assertEqual(episodios[0].falas, {"red": "testando a porta dos fundos", "blue": "vigio a força bruta"})
        self.assertEqual(sum(e["tipo"] == "fala" for e in feed), 6)
        self.assertIn("> **Blue:** vigio a força bruta", confessionario)
        self.assertTrue(chamadas)


if __name__ == "__main__":
    unittest.main()
