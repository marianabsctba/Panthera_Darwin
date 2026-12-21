import random
import tempfile
import unittest

from darwin.elo import Elo, esperado
from darwin.hall import HallDaFama


class TestElo(unittest.TestCase):
    def test_esperado_simetrico(self):
        self.assertAlmostEqual(esperado(1500, 1500), 0.5)
        self.assertAlmostEqual(esperado(1600, 1400) + esperado(1400, 1600), 1.0)

    def test_soma_zero_e_vitoria_sobe(self):
        elo = Elo()
        elo.registrar("red-v1", "blue-v1", 1.0)
        self.assertGreater(elo.nota("red-v1"), 1500)
        self.assertAlmostEqual(elo.nota("red-v1") + elo.nota("blue-v1"), 3000)

    def test_empate_entre_iguais_nao_muda(self):
        elo = Elo()
        elo.registrar("a", "b", 0.5)
        self.assertAlmostEqual(elo.nota("a"), 1500)

    def test_heranca(self):
        elo = Elo()
        elo.registrar("a-v1", "b-v1", 1.0)
        elo.herdar("a-v2", "a-v1")
        self.assertEqual(elo.nota("a-v2"), elo.nota("a-v1"))


class TestHall(unittest.TestCase):
    def test_guardar_carregar_e_sortear(self):
        with tempfile.TemporaryDirectory() as tmp:
            hall = HallDaFama(tmp)
            for n in (1, 2, 10):
                hall.guardar("red", f"red-v{n}", {"n": n})
            self.assertEqual(hall.versoes("red"), ["red-v1", "red-v2", "red-v10"])
            self.assertEqual(hall.carregar("red", "red-v10"), {"n": 10})
            sorteio = hall.sortear("red", 5, random.Random(1), excluir=("red-v10",))
            self.assertEqual(sorted(sorteio), ["red-v1", "red-v2"])
            self.assertEqual(hall.versoes("blue"), [])


if __name__ == "__main__":
    unittest.main()
