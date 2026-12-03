#!/usr/bin/env python3
"""Emulador de ELM327 + ECU do Lancer 2.0 4B11, para o modo laboratorio.

O ESP32, no modo `lab`, vira um adaptador Bluetooth "Kanri" e espera um PC
abrir a porta serial. Este emulador abre a porta COM de SAIDA do "Kanri" e
faz o papel do ELM327 e da ECU: responde os comandos AT e os pedidos OBD do
jeito que o adaptador real responde.

DE ONDE VEM CADA NUMERO
-----------------------
Da primeira captura real (logs/captura-cold-start-2026-12-02.log): a curva de
aquecimento, a marcha lenta, a tensao, a borboleta e as LATENCIAS do ELM327
de verdade (~63 ms por PID, ~33 ms por AT, ~0,8 s no ATZ, ~2,4 s na primeira
busca de protocolo). O cenario "aceleradas" e o unico SINTETICO: nao
capturamos aceleradas ainda, e ele diz isso.

So os 5 PIDs capturados sao respondidos; o resto recebe NO DATA. O mapa de
suporte (0100/0120/0140) e PROVISORIO: e montado a partir desses 5 PIDs ate o
firmware novo ler o mapa real do carro.

SEGURANCA
---------
Qualquer pedido de ESCRITA (modo 04, 08, ATSH, servicos 2E/31/3E) recebe "?"
— o que um ELM327 diz para o que nao entende — e e marcado como ALERTA. Se o
firmware um dia mandar um desses, o laboratorio grita. E um segundo par de
olhos sobre a allowlist de safety.h, nao um substituto.

Uso direto (sem o painel):
    python tools/kanri-emulador/elm327_emulado.py COM5 --cenario partida-fria
"""

from __future__ import annotations

import argparse
import math
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

# ---------------------------------------------------------------------------
#  Perfil: a captura real, em tabelas
# ---------------------------------------------------------------------------

# Temperatura do motor x minutos desde a partida. Medias por minuto da
# captura; o achatamento no fim e a valvula termostatica abrindo (~84 C).
CURVA_TEMPERATURA = [
    (0.0, 25.0), (0.5, 30.0), (1.0, 37.2), (2.0, 47.2), (3.0, 55.5),
    (4.0, 63.1), (5.0, 69.7), (6.0, 75.9), (7.0, 80.0), (8.0, 84.6),
    (9.0, 84.0), (60.0, 84.0),
]
# Marcha lenta x temperatura: a ECU acelera a marcha lenta com o motor frio
# e solta conforme aquece. Estacionou em ~955 rpm a partir de ~52 C.
CURVA_RPM = [(25.0, 1570.0), (37.0, 1320.0), (47.0, 980.0), (52.0, 955.0), (120.0, 953.0)]
# Borboleta x temperatura: a ECU fecha o ar conforme o motor esquenta.
CURVA_BORBOLETA = [(25.0, 16.4), (37.0, 14.4), (47.0, 13.7), (63.0, 13.5), (80.0, 12.9), (120.0, 12.9)]

LATENCIA_PID_MS = 63      # medido: 21:22:57.672 -> .735
LATENCIA_AT_MS = 33       # medido: ATE0 -> ATL0 -> ATS0, ~33 ms cada
LATENCIA_ATZ_MS = 830     # medido: 21:22:45.163 -> 46.000
BUSCA_PROTOCOLO_MS = 2400  # medido: primeiro 010C depois do ATSP0

# Os 5 PIDs que o firmware le e que a captura registrou.
PIDS_CAPTURADOS = (0x0C, 0x05, 0x11, 0x42, 0x0D)

# Pedidos de escrita: o que o laboratorio grita se aparecer.
MODOS_DE_ESCRITA = ("04", "08", "2E", "31", "3E", "14")
CENARIOS = {
    "partida-fria": "Partida a frio (captura real de 02/12): 25 -> 84 C em ~8 min",
    "marcha-lenta-quente": "Marcha lenta quente (fim da captura): 953 rpm, 84 C",
    "ignicao-on": "Ignicao em ON, motor parado (inicio da captura): 0 rpm, 12,0 V",
    "aceleradas": "SINTETICO: marcha lenta quente com subidas a 3.000 rpm a cada 8 s",
}


def interpolar(tabela: list[tuple[float, float]], x: float) -> float:
    """Interpolacao linear numa tabela (x, y) ordenada por x."""
    if x <= tabela[0][0]:
        return tabela[0][1]
    for (x0, y0), (x1, y1) in zip(tabela, tabela[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return tabela[-1][1]


# ---------------------------------------------------------------------------
#  O motor: valores fisicos em funcao do tempo
# ---------------------------------------------------------------------------

class Motor:
    """Gera os valores do carro para um cenario, em funcao do tempo.

    `t` e em segundos desde o inicio do cenario. Semente fixa: o mesmo
    cenario no mesmo instante da sempre o mesmo numero, o que deixa os
    testes reproduziveis.
    """

    def __init__(self, cenario: str = "partida-fria", semente: int = 4011) -> None:
        if cenario not in CENARIOS:
            raise ValueError(f"cenario desconhecido: {cenario}")
        self.cenario = cenario
        self._semente = semente

    def _ruido(self, t: float, canal: int, amplitude: float) -> float:
        # Ruido deterministico por (instante em decimos, canal).
        r = random.Random(self._semente * 1000003 + int(t * 10) * 31 + canal)
        return r.uniform(-amplitude, amplitude)

    def valores(self, t: float) -> dict[str, float]:
        if self.cenario == "ignicao-on":
            return {"rpm": 0.0, "temp": 25.0, "borboleta": 14.9,
                    "tensao": 12.0 + self._ruido(t, 1, 0.05), "velocidade": 0.0}

        if self.cenario == "partida-fria":
            temp = interpolar(CURVA_TEMPERATURA, t / 60.0)
        else:
            temp = 84.0 + self._ruido(t, 2, 0.6)

        rpm = interpolar(CURVA_RPM, temp) + self._ruido(t, 3, 8.0)
        borboleta = interpolar(CURVA_BORBOLETA, temp)
        # Tensao: o mergulho da partida (10,8 V medido, ~1 s) e o alternador
        # caindo devagar de 14,4 para 14,1 V conforme a bateria se recupera.
        if self.cenario == "partida-fria" and t < 1.0:
            tensao, rpm = 10.8, 113.0 if t < 0.5 else 1840.0
        else:
            tensao = 14.1 + 0.3 * math.exp(-t / 300.0) + self._ruido(t, 1, 0.05)

        if self.cenario == "aceleradas":
            # Subida em 0,6 s ate 3.000 rpm, descida em 1,2 s, a cada 8 s.
            fase = t % 8.0
            if fase < 0.6:
                k = fase / 0.6
            elif fase < 1.8:
                k = 1.0 - (fase - 0.6) / 1.2
            else:
                k = 0.0
            rpm += (3000.0 - rpm) * k
            borboleta += (45.0 - borboleta) * k

        return {"rpm": max(0.0, rpm), "temp": temp, "borboleta": borboleta,
                "tensao": tensao, "velocidade": 0.0}

    def bytes_do_pid(self, pid: int, t: float) -> bytes | None:
        """Os bytes de dados de um PID do modo 01, na codificacao SAE J1979."""
        v = self.valores(t)
        if pid == 0x0C:
            bruto = int(round(v["rpm"] * 4))
            return bytes([(bruto >> 8) & 0xFF, bruto & 0xFF])
        if pid == 0x05:
            return bytes([max(0, min(255, int(round(v["temp"] + 40))))])
        if pid == 0x11:
            return bytes([max(0, min(255, int(round(v["borboleta"] * 255 / 100))))])
        if pid == 0x42:
            bruto = int(round(v["tensao"] * 1000))
            return bytes([(bruto >> 8) & 0xFF, bruto & 0xFF])
        if pid == 0x0D:
            return bytes([int(v["velocidade"])])
        return None


def mapa_de_suporte(pids: tuple[int, ...], base: int) -> bytes:
    """Os 4 bytes do PID de mapa `base` (0x00, 0x20, 0x40) para estes PIDs.

    O ultimo bit de cada bloco anuncia o proximo bloco: ligado se houver
    algum PID suportado depois dele. Mesma codificacao que pid_support.h le.
    """
    bits = 0
    for pid in pids:
        if base < pid <= base + 32:
            bits |= 1 << (32 - (pid - base))
    if any(p > base + 32 for p in pids):
        bits |= 1  # tem mais blocos
    return bits.to_bytes(4, "big")


# ---------------------------------------------------------------------------
#  O ELM327: o protocolo de texto
# ---------------------------------------------------------------------------

@dataclass
class Resposta:
    texto: str              # o que vai para a serial, ja com o prompt '>'
    atraso_s: float         # quanto o adaptador real demoraria
    alerta: bool = False    # pedido de escrita
    obd: bool = False       # foi um pedido OBD (para a contagem de taxa)


@dataclass
class Estatisticas:
    pedidos: int = 0
    pedidos_obd: int = 0
    alertas: int = 0
    ultimos: list[str] = field(default_factory=list)
    ultimo_alerta: str = ""


class Elm327Emulado:
    """Interpreta comandos como um ELM327 v1.5 ligado ao 4B11.

    Logica pura: entra uma linha de comando, sai o texto da resposta e o
    atraso. Quem fala com a porta serial e a Sessao, mais abaixo.
    """

    def __init__(self, motor: Motor, latencia_ms: float = LATENCIA_PID_MS,
                 relogio: Callable[[], float] = time.monotonic) -> None:
        self.motor = motor
        self.latencia_ms = latencia_ms
        self._relogio = relogio
        self._t0 = relogio()
        self.stats = Estatisticas()
        self.reiniciar_adaptador()

    def reiniciar_adaptador(self) -> None:
        """Estado de fabrica do ELM327, como depois de um ATZ."""
        self.eco = True
        self.espacos = True
        self.linefeed = False
        self.protocolo_achado = False

    def tempo(self) -> float:
        return self._relogio() - self._t0

    def reiniciar_cenario(self) -> None:
        self._t0 = self._relogio()

    def _fim(self, corpo: str) -> str:
        quebra = "\r\n" if self.linefeed else "\r"
        return corpo.replace("\r", quebra) + quebra + quebra + ">"

    def _hex(self, dados: bytes) -> str:
        sep = " " if self.espacos else ""
        return sep.join(f"{b:02X}" for b in dados)

    @staticmethod
    def eh_escrita(cmd: str) -> bool:
        c = cmd.replace(" ", "").upper()
        if c.startswith("ATSH") or c.startswith("ATPP"):
            return True
        return not c.startswith("AT") and c[:2] in MODOS_DE_ESCRITA

    def processar(self, linha: str) -> Resposta:
        cmd = linha.strip()
        c = cmd.replace(" ", "").upper()
        self.stats.pedidos += 1
        self.stats.ultimos.append(cmd)
        del self.stats.ultimos[:-20]
        eco = (cmd + "\r") if self.eco else ""

        if not c:
            return Resposta(self._fim(eco.rstrip("\r")) if eco else ">", 0.0)

        if self.eh_escrita(c):
            self.stats.alertas += 1
            self.stats.ultimo_alerta = cmd
            return Resposta(self._fim(eco + "?"), LATENCIA_AT_MS / 1000, alerta=True)

        if c.startswith("AT"):
            return self._at(c, eco)
        return self._obd(c, eco)

    def _at(self, c: str, eco: str) -> Resposta:
        at = LATENCIA_AT_MS / 1000
        if c in ("ATZ", "ATWS", "ATD"):
            self.reiniciar_adaptador()
            texto = "\r\rELM327 v1.5" if c != "ATD" else "OK"
            return Resposta(self._fim(eco + texto), LATENCIA_ATZ_MS / 1000 if c == "ATZ" else at)
        if c in ("ATE0", "ATE1"):
            self.eco = c == "ATE1"
            return Resposta(self._fim(("" if c == "ATE0" else eco) + "OK"), at)
        if c in ("ATS0", "ATS1"):
            self.espacos = c == "ATS1"
        elif c in ("ATL0", "ATL1"):
            self.linefeed = c == "ATL1"
        elif c == "ATRV":
            tensao = self.motor.valores(self.tempo())["tensao"] - 0.3  # medido: ATRV ~0,2-0,4 V abaixo do PID 42
            return Resposta(self._fim(eco + f"{tensao:.1f}V"), at)
        elif c == "ATI":
            return Resposta(self._fim(eco + "ELM327 v1.5"), at)
        elif c == "ATDPN":
            return Resposta(self._fim(eco + ("A6" if self.protocolo_achado else "A0")), at)
        elif c.startswith("ATSP"):
            self.protocolo_achado = False
        elif not (c.startswith("ATH") or c.startswith("ATAT") or c.startswith("ATST")
                  or c.startswith("ATM") or c.startswith("ATCAF")):
            return Resposta(self._fim(eco + "?"), at)
        return Resposta(self._fim(eco + "OK"), at)

    def _obd(self, c: str, eco: str) -> Resposta:
        lat = self.latencia_ms / 1000
        if any(ch not in "0123456789ABCDEF" for ch in c) or len(c) < 2:
            return Resposta(self._fim(eco + "?"), LATENCIA_AT_MS / 1000)

        self.stats.pedidos_obd += 1
        prefixo = ""
        if not self.protocolo_achado:
            # Primeira consulta depois do ATSP0: o ELM327 procura o protocolo.
            self.protocolo_achado = True
            prefixo = "SEARCHING...\r"
            lat += BUSCA_PROTOCOLO_MS / 1000

        modo = c[:2]
        if modo in ("03", "07"):
            # Captura real: gravados e pendentes = nenhum.
            resp_modo = f"{int(modo, 16) + 0x40:02X}"
            return Resposta(self._fim(eco + prefixo + resp_modo + (" " if self.espacos else "") + "00"),
                            lat, obd=True)
        if modo == "0A":
            # Captura real: o Lancer responde NO DATA ao modo 0A.
            return Resposta(self._fim(eco + prefixo + "NO DATA"), lat, obd=True)
        if modo != "01" or len(c) not in (4, 5):
            return Resposta(self._fim(eco + prefixo + "NO DATA"), lat, obd=True)

        # "010C" ou "010C1": o digito final (quantas respostas esperar) e uma
        # otimizacao do ELM327 — o emulador aceita para o estudo de velocidade.
        pid = int(c[2:4], 16)
        if pid in (0x00, 0x20, 0x40):
            dados = mapa_de_suporte(PIDS_CAPTURADOS, pid)
        else:
            dados = self.motor.bytes_do_pid(pid, self.tempo())
        if dados is None:
            return Resposta(self._fim(eco + prefixo + "NO DATA"), lat, obd=True)
        corpo = self._hex(bytes([0x41, pid]) + dados)
        return Resposta(self._fim(eco + prefixo + corpo), lat, obd=True)


# ---------------------------------------------------------------------------
#  A sessao: o emulador falando numa porta serial de verdade
# ---------------------------------------------------------------------------

class Sessao(threading.Thread):
    """Abre a porta, le comandos terminados em CR e responde no tempo certo.

    `ao_evento(tipo, texto)` recebe so o que importa para um humano: inicio,
    fim, erro e ALERTA de escrita. Cada pedido normal NAO vira evento — a
    ~4 pedidos por segundo, afogaria o log; eles ficam nas estatisticas.
    """

    LIMITE_LINHA = 256  # sem CR em 256 bytes, e lixo: descarta

    def __init__(self, porta: str, emulador: Elm327Emulado,
                 ao_evento: Callable[[str, str], None] = lambda t, x: None) -> None:
        super().__init__(daemon=True)
        self.porta = porta
        self.emulador = emulador
        self.ao_evento = ao_evento
        self._parar = threading.Event()
        self.erro = ""
        self.aberta = False

    def parar(self) -> None:
        self._parar.set()

    def run(self) -> None:
        import serial  # pyserial; importado aqui para a logica pura nao depender dele

        try:
            ser = serial.Serial(self.porta, 38400, timeout=0.05)
        except Exception as exc:  # porta inexistente, ocupada, Bluetooth fora
            self.erro = str(exc)
            self.ao_evento("erro", f"emulador: nao abri {self.porta}: {exc}")
            return
        self.aberta = True
        self.ao_evento("info", f"emulador: escutando em {self.porta} "
                               f"({self.emulador.motor.cenario}, {self.emulador.latencia_ms:.0f} ms)")
        buf = b""
        try:
            while not self._parar.is_set():
                pedaco = ser.read(64)
                if not pedaco:
                    continue
                buf += pedaco
                if len(buf) > self.LIMITE_LINHA and b"\r" not in buf:
                    buf = b""
                while b"\r" in buf:
                    linha, buf = buf.split(b"\r", 1)
                    texto = linha.decode("ascii", errors="replace")
                    r = self.emulador.processar(texto)
                    if r.alerta:
                        self.ao_evento("erro", f"emulador: PEDIDO DE ESCRITA recebido e recusado: {texto.strip()}")
                    if r.atraso_s:
                        time.sleep(r.atraso_s)
                    ser.write(r.texto.encode("ascii"))
        except Exception as exc:  # Bluetooth caiu no meio
            self.erro = str(exc)
            self.ao_evento("erro", f"emulador: a porta {self.porta} caiu: {exc}")
        finally:
            self.aberta = False
            try:
                ser.close()
            except Exception:
                pass
            self.ao_evento("info", f"emulador: parado ({self.emulador.stats.pedidos} pedidos atendidos)")


def main() -> None:
    p = argparse.ArgumentParser(description="Emulador de ELM327 + Lancer 4B11")
    p.add_argument("porta", help="porta COM de SAIDA do 'Kanri' (ex.: COM5)")
    p.add_argument("--cenario", choices=sorted(CENARIOS), default="partida-fria")
    p.add_argument("--latencia", type=float, default=LATENCIA_PID_MS, help="ms por resposta OBD")
    a = p.parse_args()

    emu = Elm327Emulado(Motor(a.cenario), a.latencia)
    s = Sessao(a.porta, emu, lambda t, x: print(f"[{t}] {x}", flush=True))
    s.start()
    try:
        while s.is_alive():
            s.join(1.0)
    except KeyboardInterrupt:
        s.parar()
        s.join(2.0)


if __name__ == "__main__":
    main()
