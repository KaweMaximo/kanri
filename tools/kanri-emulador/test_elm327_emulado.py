"""Testes do emulador de ELM327.

    python -m unittest discover -s tools/kanri-emulador -v

O emulador e ferramenta de laboratorio, mas um emulador errado e pior que
nenhum: ensina o firmware a lidar com um carro que nao existe. Estes testes
conferem que ele fala o protocolo do ELM327 e que os numeros batem com a
captura real.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import elm327_emulado as emu  # noqa: E402


class RelogioFalso:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def novo(cenario="partida-fria"):
    r = RelogioFalso()
    return emu.Elm327Emulado(emu.Motor(cenario), relogio=r), r


def decodificar(resposta: str) -> bytes:
    """Bytes de dados de uma resposta '410C0EE8\\r\\r>' (sem eco, sem espacos)."""
    linha = [l for l in resposta.replace("\n", "").split("\r") if l and l != ">" and "SEARCHING" not in l][-1]
    return bytes.fromhex(linha.replace(" ", ""))


def iniciar_como_o_firmware(e):
    """A sequencia que o firmware manda (elm327_commands.h)."""
    for c in ("ATZ", "ATE0", "ATL0", "ATS0", "ATH0", "ATSP0"):
        e.processar(c)


class Protocolo(unittest.TestCase):
    def test_toda_resposta_termina_no_prompt(self):
        e, _ = novo()
        for c in ("ATZ", "ATE0", "ATRV", "010C", "0105", "03", "0A", "ATXYZ", "0199", ""):
            self.assertTrue(e.processar(c).texto.endswith(">"), c)

    def test_atz_responde_a_versao_e_demora_como_o_real(self):
        e, _ = novo()
        r = e.processar("ATZ")
        self.assertIn("ELM327 v1.5", r.texto)
        self.assertAlmostEqual(r.atraso_s, 0.83, places=2)

    def test_eco_ligado_ate_o_ate0(self):
        e, _ = novo()
        self.assertTrue(e.processar("ATI").texto.startswith("ATI\r"))
        e.processar("ATE0")
        self.assertFalse(e.processar("ATI").texto.startswith("ATI"))

    def test_ats0_tira_os_espacos(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        e.processar("010C")  # consome a busca de protocolo
        self.assertNotIn(" ", e.processar("010C").texto.split("\r")[0])
        e.processar("ATS1")
        self.assertIn(" ", e.processar("010C").texto.split("\r")[0])

    def test_primeira_consulta_busca_o_protocolo_como_o_real(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        primeira = e.processar("010C")
        segunda = e.processar("010C")
        self.assertIn("SEARCHING...", primeira.texto)
        self.assertGreater(primeira.atraso_s, 2.0)
        self.assertNotIn("SEARCHING", segunda.texto)
        self.assertAlmostEqual(segunda.atraso_s, 0.063, places=3)

    def test_atsp0_faz_buscar_de_novo(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        e.processar("010C")
        e.processar("ATSP0")
        self.assertIn("SEARCHING", e.processar("010C").texto)

    def test_resposta_ecoa_modo_e_pid(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        for pid in emu.PIDS_CAPTURADOS:
            d = decodificar(e.processar(f"01{pid:02X}").texto)
            self.assertEqual(0x41, d[0])
            self.assertEqual(pid, d[1])

    def test_pid_nao_capturado_responde_no_data(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        self.assertIn("NO DATA", e.processar("0110").texto)

    def test_digito_de_contagem_e_aceito(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        e.processar("010C")
        self.assertEqual(0x0C, decodificar(e.processar("010C1").texto)[1])

    def test_codigos_de_falha_como_na_captura(self):
        e, _ = novo()
        iniciar_como_o_firmware(e)
        e.processar("010C")
        self.assertEqual(bytes([0x43, 0x00]), decodificar(e.processar("03").texto))
        self.assertEqual(bytes([0x47, 0x00]), decodificar(e.processar("07").texto))
        self.assertIn("NO DATA", e.processar("0A").texto)

    def test_lixo_recebe_interrogacao(self):
        e, _ = novo()
        for c in ("ATXYZ", "01ZZ", "Z"):
            self.assertIn("?", e.processar(c).texto, c)


class Seguranca(unittest.TestCase):
    def test_todo_pedido_de_escrita_e_recusado_e_vira_alerta(self):
        for c in ("04", "08", "0800", "ATSH 7E0", "ATSH7E0", "2E F1 90", "3101", "3E00", "14FF00", "ATPP 0C SV 23"):
            e, _ = novo()
            r = e.processar(c)
            self.assertTrue(r.alerta, c)
            self.assertIn("?", r.texto, c)
            self.assertEqual(1, e.stats.alertas, c)
            self.assertEqual(c, e.stats.ultimo_alerta)

    def test_leitura_nunca_vira_alerta(self):
        e, _ = novo()
        for c in ("ATZ", "ATE0", "ATSP0", "ATRV", "0100", "010C", "0105", "03", "07", "0A", "0902"):
            self.assertFalse(e.processar(c).alerta, c)


class MapaDeSuporte(unittest.TestCase):
    def ler_mapa(self, pids):
        suportados = set()
        for base in (0x00, 0x20, 0x40):
            bits = int.from_bytes(emu.mapa_de_suporte(pids, base), "big")
            for i in range(32):
                if bits & (1 << (31 - i)):
                    suportados.add(base + 1 + i)
        return suportados

    def test_mapa_anuncia_exatamente_os_pids_capturados_mais_os_encadeamentos(self):
        lido = self.ler_mapa(emu.PIDS_CAPTURADOS)
        self.assertEqual(set(emu.PIDS_CAPTURADOS) | {0x20, 0x40}, lido)

    def test_ultimo_bloco_nao_anuncia_mais_nada(self):
        self.assertEqual(0, int.from_bytes(emu.mapa_de_suporte(emu.PIDS_CAPTURADOS, 0x40), "big") & 1)

    def test_invariante_qualquer_conjunto_volta_igual(self):
        import random
        r = random.Random(4011)
        for _ in range(300):
            pids = tuple(sorted(r.sample(range(1, 0x61), r.randint(1, 12))))
            lido = self.ler_mapa(pids)
            esperados = set(pids)
            if any(p > 0x20 for p in pids):
                esperados.add(0x20)
            if any(p > 0x40 for p in pids):
                esperados.add(0x40)
            self.assertEqual(esperados, lido, pids)


class PerfilDaCaptura(unittest.TestCase):
    """Os numeros tem de bater com logs/captura-cold-start-2026-12-02.log."""

    def test_partida_fria_comeca_em_25_e_estaciona_em_84(self):
        m = emu.Motor("partida-fria")
        self.assertAlmostEqual(25.0, m.valores(0.0)["temp"], delta=0.5)
        self.assertAlmostEqual(63.1, m.valores(4 * 60)["temp"], delta=1.0)
        self.assertAlmostEqual(84.0, m.valores(20 * 60)["temp"], delta=1.0)

    def test_temperatura_nunca_cai_no_aquecimento(self):
        m = emu.Motor("partida-fria")
        anterior = -100.0
        for s in range(0, 9 * 60, 5):
            t = m.valores(s)["temp"]
            self.assertGreaterEqual(t, anterior - 0.7)
            anterior = t

    def test_marcha_lenta_cai_com_o_motor_aquecendo(self):
        m = emu.Motor("partida-fria")
        self.assertGreater(m.valores(10)["rpm"], 1450)
        self.assertLess(abs(m.valores(6 * 60)["rpm"] - 955), 20)

    def test_queda_de_tensao_na_partida(self):
        m = emu.Motor("partida-fria")
        self.assertAlmostEqual(10.8, m.valores(0.2)["tensao"], delta=0.01)
        self.assertGreater(m.valores(5)["tensao"], 14.0)

    def test_marcha_lenta_quente_tem_o_ruido_medido(self):
        m = emu.Motor("marcha-lenta-quente")
        rpms = [m.valores(s / 4)["rpm"] for s in range(240)]
        self.assertLess(max(rpms) - min(rpms), 20)
        self.assertAlmostEqual(953, sum(rpms) / len(rpms), delta=5)

    def test_ignicao_on_motor_parado(self):
        m = emu.Motor("ignicao-on")
        self.assertEqual(0.0, m.valores(30)["rpm"])
        self.assertAlmostEqual(12.0, m.valores(30)["tensao"], delta=0.1)

    def test_aceleradas_chegam_a_3000(self):
        m = emu.Motor("aceleradas")
        self.assertAlmostEqual(3000, m.valores(8 * 5 + 0.6)["rpm"], delta=30)
        self.assertLess(m.valores(8 * 5 + 4)["rpm"], 1000)

    def test_codificacao_volta_ao_valor(self):
        m = emu.Motor("marcha-lenta-quente")
        v = m.valores(10)
        b = m.bytes_do_pid(0x0C, 10)
        self.assertAlmostEqual(v["rpm"], (b[0] * 256 + b[1]) / 4, delta=0.25)
        self.assertAlmostEqual(v["temp"], m.bytes_do_pid(0x05, 10)[0] - 40, delta=0.5)
        b = m.bytes_do_pid(0x42, 10)
        self.assertAlmostEqual(v["tensao"], (b[0] * 256 + b[1]) / 1000, delta=0.001)

    def test_mesmo_instante_mesmo_valor(self):
        a, b = emu.Motor("partida-fria"), emu.Motor("partida-fria")
        for s in (0.3, 12.7, 300.0):
            self.assertEqual(a.valores(s), b.valores(s))

    def test_cenario_desconhecido_e_recusado(self):
        with self.assertRaises(ValueError):
            emu.Motor("voando")


if __name__ == "__main__":
    unittest.main()
