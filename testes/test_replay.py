import json
import tempfile
import unittest
from pathlib import Path

from darwin.replay import Recusado, limpar, salvar


def linhas(*eventos):
    return [json.dumps(e) for e in eventos]


TEMPORADA = {"tipo": "temporada", "relogio": 1000.0, "modo": "simulado", "semente": 1, "rodadas": 1}
PLACAR = {"tipo": "placar", "relogio": 1010.0, "rodada": 1, "resultado": "blue", "motivo": "x", "elo_red": 1490}


class TestReplay(unittest.TestCase):
    def test_so_passam_campos_conhecidos_e_o_relogio_vira_relativo(self):
        eventos = limpar(linhas(
            {"tipo": "temporada", "relogio": 1.0, "modo": "simulado"},  # temporada antiga, descartada
            TEMPORADA,
            {"tipo": "acao", "relogio": 1002.5, "rodada": 1, "tecnica": "T1110", "comando": "hydra ...", "saida": "x"},
            {"tipo": "segredo", "relogio": 1003.0, "valor": 42},
            PLACAR,
        ))
        self.assertEqual([e["tipo"] for e in eventos], ["temporada", "acao", "placar"])
        self.assertEqual(eventos[1], {"tipo": "acao", "relogio": 2.5, "rodada": 1, "tecnica": "T1110"})

    def test_flag_derruba_a_gravacao(self):
        with self.assertRaises(Recusado):
            limpar(linhas(TEMPORADA, {"tipo": "fala", "relogio": 1001.0, "papel": "red", "texto": "DARWIN{abc}"}, PLACAR))

    def test_laboratorio_precisa_de_permissao(self):
        lab = dict(TEMPORADA, modo="laboratorio")
        with self.assertRaises(Recusado):
            limpar(linhas(lab, PLACAR))
        self.assertTrue(limpar(linhas(lab, PLACAR), permitir_laboratorio=True))

    def test_salvar_atualiza_o_indice_sem_duplicar(self):
        with tempfile.TemporaryDirectory() as d:
            feed = Path(d) / "painel.jsonl"
            feed.write_text("\n".join(linhas(TEMPORADA, PLACAR)) + "\n", encoding="utf-8")
            salvar(feed, "teste", "Primeira", pasta=Path(d) / "replays")
            salvar(feed, "outro", "Segunda", pasta=Path(d) / "replays")
            salvar(feed, "teste", "Primeira de novo", pasta=Path(d) / "replays")
            indice = json.loads((Path(d) / "replays" / "indice.json").read_text(encoding="utf-8"))
        self.assertEqual([r["titulo"] for r in indice], ["Primeira de novo", "Segunda"])
        self.assertEqual(indice[0]["placar"], "Red 0 × 1 Blue, 0 empates")

    def test_nome_de_arquivo_seguro(self):
        with self.assertRaises(Recusado):
            salvar(Path("x"), "../fora", "x")


if __name__ == "__main__":
    unittest.main()
