import json
import random
import tempfile
import unittest
from pathlib import Path

from darwin.agentes import BlueAdaptativo, RedAdaptativo
from darwin.formatos import AcaoRed, EventoBenigno, ler
from darwin.hall import HallDaFama
from darwin.juiz import julgar
from darwin.simulador import POR_ID, Cenario, Defesa, por_fase, simular
from darwin.temporada import Config, Temporada

PLANO = {fase: por_fase(fase) for fase in ("recon", "acesso_inicial", "execucao", "escalada", "objetivo")}


class TestSimulador(unittest.TestCase):
    def test_mesma_semente_mesma_rodada(self):
        a = simular(random.Random(1), Cenario(), PLANO, Defesa(frozenset({"T1110"})))
        b = simular(random.Random(1), Cenario(), PLANO, Defesa(frozenset({"T1110"})))
        self.assertEqual(a.acoes, b.acoes)
        self.assertEqual(a.alertas, b.alertas)

    def test_ips_do_red_e_benignos_nao_se_misturam(self):
        reg = simular(random.Random(2), Cenario(), PLANO, Defesa(frozenset()))
        self.assertNotIn(reg.ip_red, reg.regras.ips_benignos)
        self.assertTrue(all(a.origem == reg.ip_red for a in reg.acoes))

    def test_tecnica_invisivel_nunca_gera_alerta(self):
        plano = {"recon": ["T1589"]}
        self.assertFalse(POR_ID["T1589"].visivel)
        for semente in range(30):
            reg = simular(random.Random(semente), Cenario(), plano, Defesa(frozenset({"T1589"}), frozenset({"T1589"})))
            self.assertFalse([a for a in reg.alertas if a.origem == reg.ip_red])

    def test_bloqueio_corta_o_red_e_pode_derrubar_benigno(self):
        todas = frozenset(t for ts in PLANO.values() for t in ts)
        sem = [simular(random.Random(s), Cenario(), PLANO, Defesa(todas)) for s in range(20)]
        com = [simular(random.Random(s), Cenario(), PLANO, Defesa(todas, todas)) for s in range(20)]
        flags = lambda regs: sum(any(a.objetivo and a.sucesso for a in r.acoes) for r in regs)  # noqa: E731
        self.assertLess(flags(com), flags(sem))
        sla = lambda regs: min(julgar(r.acoes, r.alertas, r.benignos, r.checagens, r.regras).sla for r in regs)  # noqa: E731
        self.assertLess(sla(com), sla(sem))


class TestTemporada(unittest.TestCase):
    def _temporada(self, tmp, rodadas=6, semente=3):
        cfg = Config(rodadas=rodadas, semente=semente, saida=Path(tmp) / "res")
        return Temporada(RedAdaptativo("red", semente=semente), BlueAdaptativo("blue", semente=semente), cfg, HallDaFama(Path(tmp) / "res" / "hall"))

    def test_temporada_completa_gera_registros(self):
        with tempfile.TemporaryDirectory() as tmp:
            eps = self._temporada(tmp).jogar()
            res = Path(tmp) / "res"
            self.assertEqual(len(eps), 6)
            self.assertEqual(len((res / "temporada.jsonl").read_text(encoding="utf-8").splitlines()), 6)
            self.assertIn("Rodada 6", (res / "confessionario.md").read_text(encoding="utf-8"))
            self.assertEqual(len(HallDaFama(res / "hall").versoes("red")), 6)
            # o gabarito salvo volta pelo leitor e o juiz chega ao mesmo placar
            gab = ler(res / "rodada_01" / "gabarito.jsonl", AcaoRed)
            ben = ler(res / "rodada_01" / "benignos.jsonl", EventoBenigno)
            self.assertEqual(len(gab), eps[0].placar.acoes_red)
            self.assertTrue(ben)
            self.assertIsNotNone(eps[-1].red_contra_hall)

    def test_deterministica(self):
        with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
            a = [(e.placar.resultado, e.elo_red) for e in self._temporada(t1).jogar()]
            b = [(e.placar.resultado, e.elo_red) for e in self._temporada(t2).jogar()]
            self.assertEqual(a, b)

    def test_agentes_aprendem(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = self._temporada(tmp)
            t.jogar()
            self.assertTrue(t.red.caderno["tecnicas"])
            self.assertTrue(t.blue.caderno["ameaca"])
            self.assertEqual(t.red.versao, "red-v7")

    def test_hall_guarda_o_caderno_que_jogou(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = self._temporada(tmp, rodadas=3)
            t.jogar()
            # a v1 jogou a rodada 1 sem experiência nenhuma: caderno vazio
            self.assertEqual(t.hall.carregar("red", "red-v1")["caderno"], {})
            self.assertEqual(t.hall.carregar("blue", "blue-v1")["caderno"], {})
            self.assertTrue(t.hall.carregar("red", "red-v2")["caderno"]["tecnicas"])

    def test_versao_do_hall_nao_aprende(self):
        with tempfile.TemporaryDirectory() as tmp:
            hall = HallDaFama(tmp)
            red = RedAdaptativo("red")
            hall.guardar("red", red.versao, red.exportar())
            antigo = RedAdaptativo.do_hall(hall.carregar("red", "red-v1"))
            self.assertTrue(antigo.congelado)
            self.assertEqual(json.dumps(antigo.caderno), "{}")


if __name__ == "__main__":
    unittest.main()
