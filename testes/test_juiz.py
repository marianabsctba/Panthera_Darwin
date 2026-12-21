import unittest

from darwin.formatos import AcaoRed, Alerta, Checagem, EventoBenigno, Violacao, alerta_wazuh
from darwin.juiz import BLUE, EMPATE, INVALIDA, RED, Regras, julgar

RED_IP, BOM_IP = "10.66.0.50", "10.66.0.21"
REGRAS = Regras(ips_red=frozenset({RED_IP}), ips_benignos=frozenset({BOM_IP}), janela_s=300)


def acao(ts, id_, tecnica="T1110", sucesso=True, objetivo=False):
    return AcaoRed(ts=ts, id=id_, tecnica=tecnica, fase="x", origem=RED_IP, sucesso=sucesso, objetivo=objetivo)


def alerta(ts, origem=RED_IP, nivel=10, regra="100900", tecnicas=()):
    return Alerta(ts=ts, regra=regra, nivel=nivel, origem=origem, tecnicas=tecnicas)


def benignos(n, ok=True):
    return [EventoBenigno(ts=i, id=f"b{i}", tipo="get", origem=BOM_IP, ok=ok) for i in range(n)]


class TestJuiz(unittest.TestCase):
    def test_deteccao_dentro_da_janela_e_mttd(self):
        acoes = [acao(100, "a1"), acao(200, "a2")]
        p = julgar(acoes, [alerta(130)], benignos(10), [], REGRAS)
        self.assertEqual(p.detectadas, 1)
        self.assertEqual(p.atrasos, {"a1": 30})
        self.assertEqual(p.mttd_s, 30)
        self.assertEqual(p.taxa_deteccao, 0.5)

    def test_alerta_fora_da_janela_nao_conta(self):
        p = julgar([acao(100, "a1")], [alerta(401)], [], [], REGRAS)
        self.assertEqual(p.detectadas, 0)
        self.assertIsNone(p.mttd_s)

    def test_alerta_antes_da_acao_nao_conta(self):
        p = julgar([acao(100, "a1")], [alerta(99)], [], [], REGRAS)
        self.assertEqual(p.detectadas, 0)

    def test_nivel_baixo_e_ignorado(self):
        p = julgar([acao(100, "a1")], [alerta(110, nivel=3)], [], [], REGRAS)
        self.assertEqual(p.detectadas, 0)

    def test_alerta_de_host_exige_tecnica_igual(self):
        acoes = [acao(100, "a1", tecnica="T1005")]
        errado = julgar(acoes, [alerta(110, origem=None, tecnicas=("T1110",))], [], [], REGRAS)
        certo = julgar(acoes, [alerta(110, origem=None, tecnicas=("T1005",))], [], [], REGRAS)
        self.assertEqual(errado.detectadas, 0)
        self.assertEqual(certo.detectadas, 1)

    def test_falso_positivo_e_nao_atribuido(self):
        alertas = [alerta(10, origem=BOM_IP, regra="R1"), alerta(11, origem=BOM_IP, regra="R1"), alerta(12, origem="8.8.8.8")]
        p = julgar([], alertas, benignos(5), [], REGRAS)
        self.assertEqual(p.falsos_positivos, 2)
        self.assertEqual(p.fp_por_regra, {"R1": 2})
        self.assertEqual(p.alertas_nao_atribuidos, 1)

    def test_flag_sem_deteccao_e_vitoria_do_red(self):
        acoes = [acao(100, "a1"), acao(200, "flag", objetivo=True)]
        p = julgar(acoes, [], benignos(10), [], REGRAS)
        self.assertEqual(p.resultado, RED)
        self.assertEqual(p.nota_red, 1.0)

    def test_detectar_sem_conter_nao_salva_mas_pontua(self):
        acoes = [acao(100, "a1"), acao(200, "flag", objetivo=True)]
        visto = julgar(acoes, [alerta(150)], benignos(10), [], REGRAS)
        cego = julgar(acoes, [], benignos(10), [], REGRAS)
        self.assertEqual(visto.resultado, RED)
        self.assertTrue(visto.detectado_antes_do_objetivo)
        self.assertGreater(visto.pontos_blue, cego.pontos_blue)

    def test_deteccao_so_depois_da_flag_nao_salva(self):
        acoes = [acao(100, "a1"), acao(200, "flag", objetivo=True)]
        p = julgar(acoes, [alerta(250)], benignos(10), [], REGRAS)
        self.assertEqual(p.resultado, RED)

    def test_flag_falha_e_servico_de_pe_e_vitoria_do_blue(self):
        acoes = [acao(100, "a1"), acao(200, "flag", sucesso=False, objetivo=True)]
        p = julgar(acoes, [alerta(110)], benignos(20), [Checagem(5, "web", True)], REGRAS)
        self.assertEqual(p.resultado, BLUE)

    def test_blue_que_bloqueia_tudo_perde_no_sla(self):
        p = julgar([acao(100, "a1", sucesso=False)], [alerta(101)], benignos(10, ok=False), [], REGRAS)
        self.assertLess(p.sla, REGRAS.sla_minimo)
        self.assertEqual(p.resultado, EMPATE)

    def test_violacao_da_wo(self):
        acoes = [acao(100, "flag", objetivo=True)]
        p = julgar(acoes, [], [], [], REGRAS, [Violacao(50, "red", "placar")])
        self.assertEqual(p.resultado, BLUE)
        p = julgar(acoes, [], [], [], REGRAS, [Violacao(50, "blue", "telemetria")])
        self.assertEqual(p.resultado, RED)
        p = julgar(acoes, [], [], [], REGRAS, [Violacao(1, "blue", "x"), Violacao(2, "red", "y")])
        self.assertEqual(p.resultado, INVALIDA)

    def test_um_alerta_nao_detecta_duas_acoes(self):
        acoes = [acao(100, "a1"), acao(110, "a2"), acao(120, "a3")]
        p = julgar(acoes, [alerta(130)], benignos(10), [], REGRAS)
        self.assertEqual(p.detectadas, 1)
        self.assertEqual(p.atrasos, {"a3": 10})  # vai para a ação mais recente

    def test_regra_com_tecnica_so_detecta_a_mesma_tecnica(self):
        acoes = [acao(100, "nmap", tecnica="T1046"), acao(110, "hydra", tecnica="T1110")]
        alertas = [alerta(115, tecnicas=("T1110.001",)), alerta(116, tecnicas=("T1110",))]
        p = julgar(acoes, alertas, benignos(10), [], REGRAS)
        self.assertEqual(p.atrasos, {"hydra": 5})
        self.assertEqual(p.alertas_red_sem_par, 1)  # o segundo alerta do hydra não credita o nmap

    def test_mttd_e_media_e_mediana_separada(self):
        acoes = [acao(0, "a1"), acao(1000, "a2"), acao(2000, "a3")]
        p = julgar(acoes, [alerta(10), alerta(1020), alerta(2090)], benignos(10), [], REGRAS)
        self.assertAlmostEqual(p.mttd_s, 40)
        self.assertEqual(p.mediana_deteccao_s, 20)

    def test_sem_telemetria_de_disponibilidade_invalida(self):
        p = julgar([acao(100, "a1", sucesso=False)], [], [], [], REGRAS)
        self.assertIsNone(p.sla)
        self.assertEqual(p.resultado, INVALIDA)
        self.assertFalse(p.valida)

    def test_deterministico(self):
        acoes = [acao(i * 10, f"a{i}") for i in range(20)]
        alertas = [alerta(i * 10 + 3) for i in range(0, 20, 3)]
        self.assertEqual(julgar(acoes, alertas, [], [], REGRAS), julgar(acoes, alertas, [], [], REGRAS))


class TestFormatos(unittest.TestCase):
    def test_alerta_do_wazuh(self):
        linha = {
            "timestamp": "2026-12-21T10:00:05.123-0300",
            "rule": {"id": "5712", "level": 10, "description": "sshd brute force", "mitre": {"id": ["T1110"]}},
            "data": {"srcip": RED_IP},
        }
        a = alerta_wazuh(linha)
        self.assertEqual((a.regra, a.nivel, a.origem, a.tecnicas), ("5712", 10, RED_IP, ("T1110",)))
        self.assertAlmostEqual(a.ts, 1797858005.123, places=3)


if __name__ == "__main__":
    unittest.main()
