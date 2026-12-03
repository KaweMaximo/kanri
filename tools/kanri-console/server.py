#!/usr/bin/env python3
"""Kanri Console — painel web local para acompanhar o ESP32.

Serve uma interface no navegador que mostra o log serial ao vivo, o estado da
maquina de estados do firmware, e botoes para gravar/reiniciar/compilar.

Escuta APENAS em 127.0.0.1. Ver a nota de seguranca no README.md desta pasta.

Funciona em Linux e Windows. Cada linha tambem vai para
logs/serial-AAAA-MM-DD.log, para ser lida por outros programas enquanto o
painel segura a porta.

Uso:
    ./start.sh        (Linux)
    .\\start.ps1       (Windows)
    python3 tools/kanri-console/server.py
"""

from __future__ import annotations

import argparse
import json
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import serial  # pyserial
    from serial.tools import list_ports
except ImportError:
    sys.exit(
        "ERRO: pyserial nao encontrado.\n"
        "  Ele vem com o PlatformIO. O jeito mais simples e usar o script de\n"
        "  partida, que procura um Python que tenha o pyserial:\n"
        "    Linux  : ./start.sh\n"
        "    Windows: .\\start.ps1\n"
        "  Ou instale no Python que preferir: python -m pip install pyserial"
    )

RAIZ = Path(__file__).resolve().parents[2]
UI = Path(__file__).parent / "ui.html"

# Linhas que o firmware emite e que o painel entende. Manter em sincronia com
# os Serial.printf de src/main.cpp.
RE_ESTADO = re.compile(r"\[estado\]\s+(\S+)\s+--\((\S+)\)-->\s+(\S+)")
RE_RETRY = re.compile(r"\[retry\]\s+tentativa\s+(\d+),\s+proxima em\s+(\d+)\s*ms")
RE_VERSAO = re.compile(r"Kanri v(\S+)")
# "[obd] 0C = 992.0 rpm" — uma leitura decodificada saindo do firmware.
RE_MEDIDA = re.compile(r"\[obd\]\s+([0-9A-Fa-f]{2})\s+=\s+(-?[\d.]+)\s*(\S*)")
# "[hb] Polling ok=123 rej=4 up=87s modo=lab" — a batida periodica do
# firmware. O `modo=` e opcional: firmware anterior ao modo laboratorio nao
# o manda, e o painel continua lendo o resto.
RE_HB = re.compile(
    r"\[hb\]\s+(\S+)\s+ok=(\d+)\s+rej=(\d+)\s+up=(\d+)s(?:\s+modo=(\w+))?")
# Trocas de modo, para o painel mudar na hora em vez de esperar a batida.
RE_LAB_ENTROU = re.compile(r"\[lab\]\s+pronto")
RE_LAB_SAIU = re.compile(r"\[lab\]\s+saindo")
# "[dtc] gravado: P0301" / "[dtc] gravado: nenhum" / "[dtc] total: 2 codigo(s)"
RE_DTC = re.compile(r"\[dtc\]\s+(\w+):\s+(.+)")

# Nome de cada PID. Espelha o catalogo de lib/kanri_obd/include/kanri_obd/obd_pid.h
# — se um PID novo entrar no rodizio do firmware, acrescente aqui tambem.
NOMES_PID = {
    "0C": "Rotação",
    "05": "Temp. do motor",
    "0D": "Velocidade",
    "42": "Tensão",
    "11": "Borboleta",
    "04": "Carga do motor",
    "0B": "Pressão adm.",
    "0F": "Temp. do ar",
    "10": "Fluxo de ar",
    "2F": "Combustível",
    "46": "Temp. ambiente",
}

# Ordem em que aparecem no painel. Rotacao e temperatura primeiro: sao as duas
# que o motorista olha.
ORDEM_PID = ["0C", "05", "42", "11", "0D"]

# Quantos pontos guardar por medida. A ~1 leitura/s por PID, 180 da tres
# minutos de historico — o bastante para ver uma tendencia (a temperatura
# subindo, por exemplo) sem consumir memoria a toa.
MAX_PONTOS = 180

MAX_HISTORICO = 500  # linhas guardadas para quem abrir o painel depois

# Moldura da tela desenhada pelo SerialDisplay. Sao dezenas de linhas por
# segundo e afogam o log — por isso viram uma categoria propria, que o painel
# deixa desligada por padrao.
RE_MOLDURA = re.compile(r"^\s*(\+-+\+|\|.*\|)\s*$")


def classificar(texto: str) -> str:
    """Rotula uma linha de log para que a interface possa filtrar.

    A categoria e derivada aqui, no servidor, e nao no navegador: assim o
    filtro funciona igual para quem abre o painel no meio da sessao e recebe
    o historico ja rotulado.
    """
    if RE_MOLDURA.match(texto):
        return "display"
    if "[estado]" in texto:
        return "estado"
    if "[retry]" in texto:
        return "retry"
    # A batida sai a cada 3 s: vale ter categoria propria para o painel poder
    # desliga-la por padrao, como a moldura do display.
    if "[hb]" in texto:
        return "batida"
    # A trilha de seguranca: cada comando que vai para o barramento.
    if "[audit]" in texto:
        return "auditoria"
    if "[bt]" in texto or "[lab]" in texto:
        return "bluetooth"
    if "[wdt]" in texto or "[config]" in texto:
        return "sistema"
    return "serial"


# Linhas que viram EVENTOS: o resumo legivel do que aconteceu, para o painel
# mostrar sem obrigar ninguem a ler o log cru. Manter em sincronia com os
# Serial.printf de src/main.cpp.
RE_ALVO = re.compile(r"^Alvo:\s+(.+)$")
RE_RESET = re.compile(r"\[boot\]\s+motivo do reset:\s+(.+)")
RE_TENSAO = re.compile(r"\[elm\]\s+tensao no conector:\s+([\d.]+)\s*V")
RE_SEM_ECU = re.compile(r"\[obd\]\s+sem resposta da ECU:\s+(\S+)")
RE_SUPORTE = re.compile(r"\[obd\]\s+a ECU declara\s+(\d+)\s+PIDs")
RE_LAB_SAIDA = re.compile(r"\[lab\]\s+saindo\s+\(([^)]*)\)")
RE_DTC_TOTAL = re.compile(r"\[dtc\]\s+total:\s+(\d+)")
MAX_EVENTOS = 30


# Chips USB-serial que aparecem em placas ESP32, por (VID, PID). O VID/PID e o
# "RG" do chip no barramento USB: e a mesma informacao em Linux e Windows, ao
# contrario do nome da porta (/dev/ttyUSB0 de um lado, COM3 do outro).
#
# Cuidado com o 10C4:EA60 no Windows: e o mesmo par usado pelo display braille
# Seika. Se o Windows associar o driver libusb do Seika ao CP2102, a porta COM
# simplesmente nao existe e nenhuma deteccao acha nada. Ver CONTRIBUTING.md.
CHIPS_USB_SERIAL = {
    (0x10C4, 0xEA60): "CP210x",
    (0x1A86, 0x7523): "CH340",
    (0x1A86, 0x55D4): "CH9102",
    (0x0403, 0x6001): "FT232",
}


def achar_porta() -> str | None:
    """Descobre a porta serial do ESP32, em Linux e em Windows.

    Usa `serial.tools.list_ports`, que pergunta ao sistema operacional quais
    portas existem — SEM abrir nenhuma. Isso importa: abrir a porta para
    "testar" tomaria a COM3 de quem ja estiver com ela (o terminal do Chrome,
    por exemplo), e a porta serial e exclusiva.

    Ordem de preferencia:
      1. um chip USB-serial conhecido de ESP32 (tabela acima);
      2. qualquer outra porta USB (tem VID).
    Portas sem VID ficam de fora de proposito: no Windows sao as COM do
    Bluetooth e as seriais legadas da placa-mae; no Linux, os /dev/ttyS*.
    Escolher uma delas por engano mandaria a gravacao para o lugar errado.
    """
    portas = sorted(list_ports.comports(), key=lambda p: p.device)
    for p in portas:
        if (p.vid, p.pid) in CHIPS_USB_SERIAL:
            return p.device
    for p in portas:
        if p.vid is not None:
            return p.device
    return None


def porta_presente(porta: str | None) -> bool:
    """Diz se a porta existe agora, sem abri-la.

    `Path("COM3").exists()` e sempre False no Windows — COM3 nao e um
    arquivo. Perguntar ao list_ports funciona nos dois sistemas.
    """
    if not porta:
        return False
    return any(p.device == porta for p in list_ports.comports())


def achar_pio() -> str | None:
    """Localiza o executavel do PlatformIO.

    No Linux o venv guarda executaveis em `bin/`; no Windows, em `Scripts/`
    e com `.exe`. Os dois layouts sao procurados: assim o mesmo codigo serve
    o dual boot sem `if sistema == ...`.
    """
    casa = Path.home()
    for candidato in (
        shutil.which("pio"),
        shutil.which("platformio"),
        # Linux: venv dedicado (CONTRIBUTING, opcao B) e o da extensao.
        str(casa / ".local/share/platformio-venv/bin/pio"),
        str(casa / ".platformio/penv/bin/pio"),
        # Windows: o venv que a extensao do VS Code cria.
        str(casa / ".platformio/penv/Scripts/pio.exe"),
        str(casa / ".platformio/penv/Scripts/platformio.exe"),
    ):
        if candidato and Path(candidato).is_file():
            return candidato
    return None


class RegistroSerial:
    """Grava cada linha do painel em logs/serial-AAAA-MM-DD.log.

    Por que existe: a porta serial e exclusiva. Com o painel segurando a
    COM3, nenhum outro programa consegue le-la — mas um ARQUIVO pode ser lido
    por quantos quiserem ao mesmo tempo. Voce acompanha pelo navegador e outra
    ferramenta (ou uma sessao de IA) le o arquivo, sem disputar a porta.

    Um arquivo por dia: o nome ja diz quando foi, e nenhum arquivo cresce sem
    limite numa sessao longa na garagem.

    Falha de disco nao derruba o painel: o log em arquivo e conveniencia, o
    log ao vivo e o essencial. Na primeira falha o registro se desliga e
    avisa uma vez.
    """

    def __init__(self, pasta: Path) -> None:
        self.pasta = pasta
        self._trava = threading.Lock()
        self._arquivo = None
        self._dia = ""
        self.ativo = True
        self.erro: str | None = None

    def caminho_de_hoje(self) -> Path:
        return self.pasta / f"serial-{time.strftime('%Y-%m-%d')}.log"

    def gravar(self, tipo: str, texto: str, quando: float) -> None:
        if not self.ativo:
            return
        dia = time.strftime("%Y-%m-%d", time.localtime(quando))
        hora = time.strftime("%H:%M:%S", time.localtime(quando))
        ms = int((quando % 1) * 1000)
        # Linhas do firmware vao cruas; as do proprio painel (comando enviado,
        # erro, gravacao) levam um rotulo, para nao se confundirem com o que
        # o ESP32 disse.
        rotulo = "" if tipo == "serial" else f"[painel:{tipo}] "
        with self._trava:
            try:
                if dia != self._dia or self._arquivo is None:
                    self._fechar()
                    self.pasta.mkdir(parents=True, exist_ok=True)
                    self._arquivo = open(
                        self.pasta / f"serial-{dia}.log", "a",
                        encoding="utf-8", newline="\n")
                    self._dia = dia
                for parte in texto.split("\n"):
                    self._arquivo.write(f"{hora}.{ms:03d} {rotulo}{parte}\n")
                # Flush a cada linha: quem le o arquivo quer ver AGORA, nao
                # quando o buffer de 8 KB encher.
                self._arquivo.flush()
            except OSError as exc:
                self.ativo = False
                self.erro = str(exc)
                self._fechar()

    def _fechar(self) -> None:
        if self._arquivo is not None:
            try:
                self._arquivo.close()
            except OSError:
                pass
            self._arquivo = None


class Hub:
    """Distribui eventos para os navegadores conectados (via SSE).

    Guarda um historico curto para que abrir o painel no meio de uma sessao
    ja mostre o que aconteceu, em vez de uma tela em branco.
    """

    def __init__(self, registro: RegistroSerial | None = None) -> None:
        self.registro = registro
        self._assinantes: list[queue.Queue] = []
        self._historico: list[dict] = []
        self._trava = threading.Lock()
        # Estado derivado dos logs, servido em /api/status.
        self.estado_fw = "—"
        self.ultimo_evento = "—"
        self.tentativa = 0
        self.proximo_retry_ms = 0
        self.versao_fw = "—"
        # "carro" ou "lab". No laboratorio os numeros vem do PC, nao do
        # carro — o painel precisa deixar isso impossivel de nao ver.
        self.modo_fw = "—"
        # Telemetria: valor atual e serie historica de cada PID.
        self.medidas: dict[str, dict] = {}
        self.series: dict[str, list] = {}
        self.frames_ok = 0
        self.rejeitados = 0
        # Codigos de falha, por tipo. Uma LISTA VAZIA e diferente de AUSENTE:
        # vazia = a ECU respondeu "nenhum"; ausente = ainda nao perguntamos.
        self.dtcs: dict[str, list] = {}
        self.dtc_erros: dict[str, str] = {}
        self.dtc_lido_em = 0.0
        self.uptime_s = 0
        self.ultimo_hb = 0.0
        # Ligacao Bluetooth: aberta ou nao, e desde quando. "desde" e o
        # relogio do PC: o firmware nao manda hora, so o tempo ligado.
        self.ligacao_aberta = False
        self.ligacao_desde = 0.0
        # Veiculo e adaptador, como o firmware os relata.
        self.alvo_veiculo = ""
        self.reset_motivo = ""
        self.tensao_v: float | None = None
        self.pids_suportados: int | None = None
        # Eventos legiveis, do mais novo para o mais velho.
        self.eventos: list[dict] = []

    def _evento(self, tipo: str, texto: str) -> None:
        """Registra um evento legivel. `tipo` escolhe cor e icone no painel."""
        self.eventos.insert(0, {"tipo": tipo, "texto": texto, "t": time.time()})
        del self.eventos[MAX_EVENTOS:]

    def _eventos_e_ligacao(self, texto: str) -> None:
        """Traduz linhas do firmware em eventos legiveis e no estado da ligacao.

        Nao interrompe o resto da interpretacao: uma linha pode ser evento E
        mudar o estado (o `[estado]` de AdapterLost, por exemplo).
        """
        m = RE_ALVO.match(texto)
        if m:
            self.alvo_veiculo = m.group(1).strip()
            return
        m = RE_RESET.search(texto)
        if m:
            self.reset_motivo = m.group(1).strip()
            self.ligacao_aberta = False
            self._evento("boot", f"Boot · motivo do reset: {self.reset_motivo}")
            return
        if "[bt] canal SPP aberto" in texto:
            self.ligacao_aberta = True
            self.ligacao_desde = time.time()
            quem = "com o PC" if self.modo_fw == "lab" else "com o ELM327"
            self._evento("bt", f"Canal Bluetooth aberto {quem}")
            return
        if "--(AdapterLost)-->" in texto:
            # AdapterLost tambem sai quando uma TENTATIVA falha; so e evento se
            # havia ligacao de fato. Senao seria um aviso a cada retentativa.
            if self.ligacao_aberta:
                self._evento("aviso", "Ligação Bluetooth perdida")
            self.ligacao_aberta = False
            return
        if "[elm] adaptador inicializado" in texto:
            self._evento("ok", "ELM327 inicializado")
            return
        m = RE_TENSAO.search(texto)
        if m:
            self.tensao_v = float(m.group(1))
            return
        if "[obd] ECU respondeu" in texto:
            self._evento("ok", "ECU respondeu: barramento vivo")
            return
        m = RE_SEM_ECU.search(texto)
        if m:
            self._evento("aviso", f"ECU sem resposta ({m.group(1)})")
            return
        m = RE_SUPORTE.search(texto)
        if m:
            self.pids_suportados = int(m.group(1))
            return
        if RE_LAB_ENTROU.search(texto):
            self._evento("lab", "Entrou no laboratório: o PC no lugar do carro")
            return
        m = RE_LAB_SAIDA.search(texto)
        if m:
            self._evento("lab", f"Voltou ao carro ({m.group(1)})")
            return
        if "[bt] pareamento concluido" in texto:
            self._evento("bt", "Pareamento concluído")
            return
        if "[bt] pareamento FALHOU" in texto:
            self._evento("aviso", "Pareamento falhou")
            return
        m = RE_DTC_TOTAL.search(texto)
        if m:
            n = int(m.group(1))
            self._evento("dtc", "Códigos de falha lidos: nenhum" if n == 0
                        else f"Códigos de falha lidos: {n}")

    def assinar(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=1000)
        with self._trava:
            for item in self._historico:
                try:
                    q.put_nowait(item)
                except queue.Full:
                    break
            self._assinantes.append(q)
        return q

    def cancelar(self, q: queue.Queue) -> None:
        with self._trava:
            if q in self._assinantes:
                self._assinantes.remove(q)

    def publicar(self, tipo: str, texto: str) -> None:
        cat = classificar(texto) if tipo == "serial" else tipo
        evento = {"tipo": tipo, "cat": cat, "texto": texto, "t": time.time()}
        self._interpretar(tipo, texto)
        if self.registro is not None and self.registro.ativo:
            self.registro.gravar(tipo, texto, evento["t"])
            if not self.registro.ativo:
                # Chamada recursiva segura: com o registro desligado, o
                # `if` acima nao entra de novo.
                self.publicar(
                    "erro", f"log em arquivo desligado: {self.registro.erro}")
        with self._trava:
            self._historico.append(evento)
            if len(self._historico) > MAX_HISTORICO:
                del self._historico[0]
            mortos = []
            for q in self._assinantes:
                try:
                    q.put_nowait(evento)
                except queue.Full:
                    mortos.append(q)
            for q in mortos:
                self._assinantes.remove(q)

    def limpar(self) -> None:
        with self._trava:
            self._historico.clear()

    def telemetria(self) -> dict:
        """Retrato atual das medidas, com historico para as sparklines."""
        with self._trava:
            # A ordem vem de ORDEM_PID; o que nao estiver la vai depois, para
            # que um PID novo apareca sem precisar mexer no painel.
            conhecidos = [p for p in ORDEM_PID if p in self.medidas]
            extras = sorted(p for p in self.medidas if p not in ORDEM_PID)
            saida = []
            for pid in conhecidos + extras:
                m = dict(self.medidas[pid])
                m["serie"] = list(self.series.get(pid, []))
                saida.append(m)
            return {
                "agora": time.time(),
                "estado": self.estado_fw,
                "frames_ok": self.frames_ok,
                "rejeitados": self.rejeitados,
                "uptime_s": self.uptime_s,
                "ultimo_hb": self.ultimo_hb,
                "medidas": saida,
                "dtcs": dict(self.dtcs),
                "dtc_erros": dict(self.dtc_erros),
                "dtc_lido_em": self.dtc_lido_em,
                "modo": self.modo_fw,
                "ligacao": {
                    "aberta": self.ligacao_aberta,
                    "desde": self.ligacao_desde,
                },
                "veiculo": {
                    "alvo": self.alvo_veiculo,
                    "reset": self.reset_motivo,
                    "tensao_v": self.tensao_v,
                    "pids_suportados": self.pids_suportados,
                },
                "eventos": list(self.eventos),
            }

    def _interpretar(self, tipo: str, texto: str) -> None:
        """Extrai o estado do firmware das linhas de log."""
        if tipo in ("ok", "erro") and (": concluido" in texto or ": falhou" in texto):
            # Resultado das acoes do painel (gravar, compilar, testes).
            self._evento("ok" if tipo == "ok" else "erro", texto)
            return
        if tipo != "serial":
            return
        self._eventos_e_ligacao(texto)
        m = RE_DTC.search(texto)
        if m:
            tipo, conteudo = m.group(1), m.group(2).strip()
            if tipo == "total":
                self.dtc_lido_em = time.time()
                return
            self.dtc_erros.pop(tipo, None)
            # "nenhum" pode vir com complemento: "nenhum (a ECU respondeu NO
            # DATA)". Por igualdade exata, o complemento viraria um CODIGO
            # falso na lista — exatamente o erro que a mudanca quis evitar.
            if conteudo == "nenhum" or conteudo.startswith("nenhum "):
                self.dtcs[tipo] = []
            elif conteudo.startswith("nao consegui ler"):
                self.dtcs.pop(tipo, None)
                self.dtc_erros[tipo] = conteudo
            elif conteudo.startswith("ha mais codigos"):
                pass
            else:
                self.dtcs.setdefault(tipo, [])
                if conteudo not in self.dtcs[tipo]:
                    self.dtcs[tipo].append(conteudo)
            return
        m = RE_HB.search(texto)
        if m:
            # A batida tambem carrega o estado: e o que permite ao painel
            # saber onde o firmware esta mesmo entrando no meio da sessao.
            self.estado_fw = m.group(1)
            self.frames_ok = int(m.group(2))
            self.rejeitados = int(m.group(3))
            self.uptime_s = int(m.group(4))
            self.ultimo_hb = time.time()
            if m.group(5):
                self.modo_fw = m.group(5)
            return
        if RE_LAB_ENTROU.search(texto):
            self.modo_fw = "lab"
            return
        if RE_LAB_SAIU.search(texto):
            self.modo_fw = "carro"
            return
        m = RE_ESTADO.search(texto)
        if m:
            self.ultimo_evento = m.group(2)
            self.estado_fw = m.group(3)
            # Voltou a operar: o firmware zerou o backoff (RetryPolicy::
            # on_success), mas nao ha linha de log dizendo isso. Sem limpar
            # aqui, o painel guardaria para sempre o ultimo "[retry] tentativa
            # N" que viu — e mostraria "Polling / tentativa 32", duas coisas
            # que nao podem ser verdade juntas.
            #
            # Isso ja custou tempo de investigacao: em 29/08/2026 essa mesma
            # tela apontou para um bug de backoff que era real (PR #19), e
            # depois continuou apontando para um que nao existia mais.
            if self.estado_fw == "Polling":
                self.tentativa = 0
                self.proximo_retry_ms = 0
            return
        m = RE_RETRY.search(texto)
        if m:
            self.tentativa = int(m.group(1))
            self.proximo_retry_ms = int(m.group(2))
            return
        m = RE_VERSAO.search(texto)
        if m:
            self.versao_fw = m.group(1)
            # Boot: o laboratorio vive so na RAM, entao reiniciar sempre
            # volta ao carro. Sem isto, o painel mostraria "lab" ate a
            # proxima batida, depois de um reset.
            self.modo_fw = "carro"
            return
        m = RE_MEDIDA.search(texto)
        if m:
            pid = m.group(1).upper()
            try:
                valor = float(m.group(2))
            except ValueError:
                return
            agora = time.time()
            self.medidas[pid] = {
                "pid": pid,
                "nome": NOMES_PID.get(pid, f"PID {pid}"),
                "valor": valor,
                "unidade": m.group(3),
                "t": agora,
            }
            serie = self.series.setdefault(pid, [])
            serie.append([agora, valor])
            if len(serie) > MAX_PONTOS:
                del serie[: len(serie) - MAX_PONTOS]



class LeitorSerial(threading.Thread):
    """Le a serial continuamente e publica cada linha no Hub.

    Sabe se soltar da porta: durante uma gravacao, o `pio` precisa dela com
    exclusividade. Ver `pausar()` / `retomar()`.
    """

    def __init__(self, hub: Hub, porta: str | None, baud: int) -> None:
        super().__init__(daemon=True)
        self.hub = hub
        self.porta = porta
        self.baud = baud
        self.ser: serial.Serial | None = None
        self.pausado = threading.Event()
        self.conectado = False
        self._parar = threading.Event()
        # Backoff de reconexao. Sem ele, um erro persistente vira laco
        # apertado: fecha, reabre, falha, repete — dezenas de vezes por
        # segundo, e o log util some no meio.
        #
        # O caso real que provocou isso: DOIS processos com a mesma porta
        # aberta (o painel e um `pio device monitor`, por exemplo). A porta
        # serial e exclusiva, e o pyserial reclama com
        # "device reports readiness to read but returned no data".
        # A disputa e legitima e vai acontecer; o que nao pode e o painel
        # reagir a ela com um laco de reconexao.
        #
        # E a mesma licao do RetryPolicy do firmware — ver
        # lib/kanri_core/include/kanri_core/retry_policy.h.
        self._espera = 0.0
        self._ultimo_erro = ""
        self._avisou_aberta = False

    def pausar(self) -> None:
        """Solta a porta para que outro processo possa usa-la."""
        self.pausado.set()
        deadline = time.time() + 3
        while self.ser is not None and time.time() < deadline:
            time.sleep(0.05)

    def retomar(self) -> None:
        self.pausado.clear()

    def _erro(self, msg: str) -> None:
        """Publica um erro, sem repetir a mesma mensagem em sequencia."""
        if msg != self._ultimo_erro:
            self.hub.publicar("erro", msg)
            self._ultimo_erro = msg

    def enviar_linha(self, texto: str) -> bool:
        """Escreve uma linha no serial, como se alguem tivesse digitado.

        E assim que o painel conversa com o console de configuracao do
        firmware (ver lib/kanri_config/command_parser.h).
        """
        if self.ser is None:
            return False
        try:
            self.ser.write((texto + "\r\n").encode("utf-8", errors="replace"))
            self.ser.flush()
            return True
        except Exception as exc:
            self._erro(f"falha ao enviar: {exc}")
            return False

    def resetar_placa(self) -> bool:
        """Pulso DTR/RTS — o mesmo reset do botao EN da placa."""
        if self.ser is None:
            return False
        try:
            self.ser.setDTR(False)
            self.ser.setRTS(True)
            time.sleep(0.15)
            self.ser.setRTS(False)
            # A placa leva um instante para voltar. Ler nesse meio tempo
            # produz o mesmo erro de "readiness to read but returned no data".
            time.sleep(0.2)
            return True
        except Exception as exc:  # pragma: no cover - depende do hardware
            self.hub.publicar("erro", f"falha ao resetar: {exc}")
            return False

    def run(self) -> None:
        while not self._parar.is_set():
            if self.pausado.is_set():
                self._fechar()
                time.sleep(0.2)
                continue

            if self.ser is None:
                if self._espera > 0:
                    time.sleep(self._espera)
                porta = self.porta or achar_porta()
                if porta is None:
                    if self.conectado:
                        self.conectado = False
                        self._erro("porta serial desapareceu")
                    self._recuar()
                    continue
                try:
                    self.ser = serial.Serial(porta, self.baud, timeout=0.5)
                    self.conectado = True
                    # Anunciar a abertura so uma vez por sessao estavel: numa
                    # disputa de porta, o par abre/falha se repete, e avisar
                    # toda vez enche o log tanto quanto o erro.
                    if not self._avisou_aberta:
                        self.hub.publicar(
                            "info", f"serial aberta em {porta} @ {self.baud}")
                        self._avisou_aberta = True
                except Exception as exc:
                    self.conectado = False
                    # No Windows a disputa aparece aqui, na ABERTURA, como
                    # "Acesso negado" — o Windows recusa o segundo processo.
                    # No Linux a abertura costuma passar e quem falha e a
                    # leitura (ver o comentario do backoff, no __init__).
                    # Nos dois casos o painel so recua e tenta de novo: ele
                    # NUNCA toma a porta de quem ja esta com ela.
                    # Dica certa para cada causa: "porta sumiu" leva a olhar o
                    # cabo; "porta ocupada" leva a fechar o outro programa.
                    if porta_presente(porta):
                        dica = ("outro programa esta com a porta: o terminal "
                                "serial do navegador, um segundo painel, ou "
                                "`pio device monitor`")
                    else:
                        dica = "a porta nao existe agora: confira o cabo USB"
                    self._erro(
                        f"nao consegui abrir {porta}: {exc}\n"
                        f"  ({dica}. O painel tenta de novo sozinho.)")
                    self._recuar()
                    continue

            try:
                linha = self.ser.readline()
            except Exception as exc:
                self._erro(f"leitura falhou: {exc}")
                self._fechar()
                self._recuar()
                continue

            # So zeramos o backoff depois de uma LEITURA que deu certo.
            # Zerar ao abrir seria inutil: abrir a porta quase sempre
            # funciona mesmo quando outro processo ja a tem — o que falha
            # e a leitura. Com o reset no lugar errado, o backoff nunca
            # chegava a crescer.
            self._espera = 0.0
            self._ultimo_erro = ""

            if linha:
                texto = linha.decode("utf-8", errors="replace").rstrip("\r\n")
                if texto:
                    self.hub.publicar("serial", texto)

    def _recuar(self) -> None:
        """Dobra a espera ate 2 s. Mesma ideia do backoff do firmware."""
        self._espera = 0.25 if self._espera == 0 else min(self._espera * 2, 2.0)

    def _fechar(self) -> None:
        self._avisou_aberta = False
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None
            self.conectado = False


def rodar_comando(hub: Hub, leitor: LeitorSerial, argv: list[str],
                  rotulo: str, precisa_da_serial: bool) -> None:
    """Executa um comando externo transmitindo a saida linha a linha.

    Se `precisa_da_serial`, solta a porta antes e reabre depois — sem isso o
    upload falha com "could not open port".
    """
    if precisa_da_serial:
        hub.publicar("info", "soltando a porta serial para o comando...")
        leitor.pausar()
    try:
        hub.publicar("cmd", f"$ {' '.join(argv)}")
        proc = subprocess.Popen(
            argv, cwd=str(RAIZ), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1,
        )
        assert proc.stdout is not None
        for linha in proc.stdout:
            hub.publicar("cmd", linha.rstrip("\r\n"))
        codigo = proc.wait()
        if codigo == 0:
            hub.publicar("ok", f"{rotulo}: concluido com sucesso")
        else:
            hub.publicar("erro", f"{rotulo}: falhou (codigo {codigo})")
    except FileNotFoundError:
        hub.publicar("erro", f"{rotulo}: executavel nao encontrado ({argv[0]})")
    except Exception as exc:
        hub.publicar("erro", f"{rotulo}: {exc}")
    finally:
        if precisa_da_serial:
            leitor.retomar()
            hub.publicar("info", "porta serial devolvida ao painel")


# ---------------------------------------------------------------------------
#  Emulador de ELM327 (modo laboratorio)
# ---------------------------------------------------------------------------
#  O emulador mora em tools/kanri-emulador/ e funciona sozinho pela linha de
#  comando. Aqui o painel so o liga, desliga e mostra o estado: e o que deixa
#  o laboratorio a um clique de distancia.

sys.path.insert(0, str(RAIZ / "tools" / "kanri-emulador"))
try:
    import elm327_emulado as emulado
except ImportError:  # pragma: no cover - so se a pasta sumir
    emulado = None

# Uma porta COM de Bluetooth no Windows traz o MAC do aparelho no hwid
# ("..._LOCALMFG&0046\8&...&0&30C92264B19A_C00000000"). A de ENTRADA (o PC
# esperando alguem) tem MAC zerado. E assim que se distingue a COM de SAIDA
# do "Kanri", que e a que o emulador precisa abrir.
RE_MAC_HWID = re.compile(r"&([0-9A-F]{12})_", re.IGNORECASE)


def portas_bluetooth() -> list[dict]:
    """Portas COM de Bluetooth, marcando quais sao de saida (com MAC)."""
    saida = []
    for p in sorted(list_ports.comports(), key=lambda q: q.device):
        texto = f"{p.description} {p.hwid}"
        eh_bluetooth = "BTHENUM" in texto.upper() or "bluetooth" in texto.lower()
        if p.vid is not None or not eh_bluetooth:
            continue
        m = RE_MAC_HWID.search(p.hwid or "")
        mac = m.group(1).upper() if m else ""
        saida.append({
            "porta": p.device,
            "descricao": p.description,
            "saida": bool(mac) and mac != "0" * 12,
            "mac": ":".join(mac[i:i + 2] for i in range(0, 12, 2)) if mac and mac != "0" * 12 else "",
        })
    return saida


class GerenteEmulador:
    """Liga, desliga e descreve o emulador para o painel."""

    def __init__(self, hub: "Hub", leitor: "LeitorSerial") -> None:
        self.hub = hub
        self.leitor = leitor
        self.sessao = None
        self.emu = None
        self._trava = threading.Lock()
        self._amostra = (0.0, 0)  # (instante, pedidos OBD) para medir a taxa
        self._taxa = 0.0

    def iniciar(self, porta: str, cenario: str, latencia_ms: float) -> tuple[bool, str]:
        if emulado is None:
            return False, "emulador nao encontrado em tools/kanri-emulador"
        if not porta:
            return False, "escolha a porta COM de saida do Kanri"
        # A porta do ESP32 pelo USB e do painel: abrir o emulador nela
        # roubaria o log e mandaria respostas de ELM327 para o firmware.
        if porta == (self.leitor.porta or achar_porta()):
            return False, f"{porta} e a porta do ESP32 pelo USB, nao a do Bluetooth"
        if cenario not in emulado.CENARIOS:
            return False, f"cenario desconhecido: {cenario}"
        latencia_ms = max(5.0, min(2000.0, latencia_ms))
        self.parar()
        with self._trava:
            self.emu = emulado.Elm327Emulado(emulado.Motor(cenario), latencia_ms)
            self.sessao = emulado.Sessao(porta, self.emu, self.hub.publicar)
            self.sessao.start()
            self._amostra = (time.time(), 0)
            self._taxa = 0.0
        return True, ""

    def parar(self) -> None:
        with self._trava:
            sessao, self.sessao = self.sessao, None
        if sessao is not None:
            sessao.parar()
            sessao.join(2.0)

    def recomecar(self) -> bool:
        with self._trava:
            if self.emu is None:
                return False
            self.emu.reiniciar_cenario()
            return True

    def estado(self) -> dict:
        with self._trava:
            s, e = self.sessao, self.emu
            base = {
                "disponivel": emulado is not None,
                "cenarios": emulado.CENARIOS if emulado else {},
                "latencia_padrao_ms": emulado.LATENCIA_PID_MS if emulado else 63,
                "rodando": bool(s and s.is_alive()),
                "aberta": bool(s and s.aberta),
                "porta": s.porta if s else "",
                "erro": s.erro if s else "",
            }
            if e is None:
                return base
            agora = time.time()
            t0, n0 = self._amostra
            if agora - t0 >= 2.0:
                self._taxa = (e.stats.pedidos_obd - n0) / (agora - t0)
                self._amostra = (agora, e.stats.pedidos_obd)
            base.update({
                "cenario": e.motor.cenario,
                "latencia_ms": e.latencia_ms,
                "tempo_cenario_s": e.tempo(),
                "pedidos": e.stats.pedidos,
                "pedidos_obd": e.stats.pedidos_obd,
                "obd_por_s": self._taxa,
                "alertas": e.stats.alertas,
                "ultimo_alerta": e.stats.ultimo_alerta,
                "ultimos": e.stats.ultimos[-6:],
                "valores": e.motor.valores(e.tempo()),
            })
            return base


class ServidorPainel(ThreadingHTTPServer):
    """ThreadingHTTPServer que nao faz alarde quando o navegador vai embora.

    Uma aba que fecha antes de terminar o pedido derruba a conexao num ponto
    onde o nosso codigo nem roda — dentro da biblioteca HTTP —, e o padrao do
    Python e imprimir o traceback inteiro. E rotina, nao defeito.

    So ConnectionError e silenciado. Qualquer outro erro continua aparecendo:
    esconder erro de verdade seria pior que um aviso feio.
    """

    def handle_error(self, request, client_address) -> None:
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hub: Hub
    leitor: LeitorSerial
    baud: int
    emulador: "GerenteEmulador"

    def log_message(self, fmt, *args):  # silencia o log de acesso
        pass

    # -- helpers ------------------------------------------------------------
    def _json(self, payload: dict, status: int = 200) -> None:
        corpo = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _chunk(self, texto: str) -> None:
        dados = texto.encode("utf-8")
        self.wfile.write(f"{len(dados):X}\r\n".encode() + dados + b"\r\n")
        self.wfile.flush()

    # -- rotas --------------------------------------------------------------
    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            corpo = UI.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)
        elif self.path.startswith("/vendor/"):
            self._vendor()
        elif self.path == "/api/status":
            porta = self.leitor.porta or achar_porta()
            self._json({
                "porta": porta,
                "porta_existe": porta_presente(porta),
                "log_arquivo": (str(self.hub.registro.caminho_de_hoje())
                                if self.hub.registro and self.hub.registro.ativo
                                else None),
                "serial_aberta": self.leitor.conectado,
                "pausado": self.leitor.pausado.is_set(),
                "baud": self.baud,
                "estado_fw": self.hub.estado_fw,
                "ultimo_evento": self.hub.ultimo_evento,
                "tentativa": self.hub.tentativa,
                "proximo_retry_ms": self.hub.proximo_retry_ms,
                "versao_fw": self.hub.versao_fw,
                "modo_fw": self.hub.modo_fw,
                "frames_ok": self.hub.frames_ok,
                "rejeitados": self.hub.rejeitados,
                "uptime_s": self.hub.uptime_s,
                "ultimo_hb": self.hub.ultimo_hb,
                "pio": achar_pio(),
                "projeto": str(RAIZ),
            })
        elif self.path == "/api/telemetry":
            self._json(self.hub.telemetria())
        elif self.path == "/api/emulador":
            self._json(self.emulador.estado())
        elif self.path == "/api/emulador/portas":
            self._json({"portas": portas_bluetooth()})
        elif self.path == "/api/stream":
            self._stream()
        else:
            self._json({"erro": "rota desconhecida"}, 404)

    def do_POST(self) -> None:
        pio = achar_pio()

        # Sem ESP32 plugado, o PlatformIO ADIVINHA a porta: no Linux escolhe
        # /dev/ttyS0 (a serial legada da placa-mae), no Windows uma COM
        # qualquer — as vezes a do Bluetooth. O erro que sai aponta para o
        # lugar errado: quem le vai procurar problema de permissao ou de
        # driver, quando o cabo e que esta fora.
        #
        # Recusar aqui, com o motivo certo, e mais util do que deixar a
        # ferramenta chutar.
        porta_atual = self.leitor.porta or achar_porta()
        if self.path == "/api/flash" and not porta_atual:
            self.hub.publicar(
                "erro",
                "nenhum ESP32 detectado: confira o cabo USB. No Windows, "
                "confira tambem no Gerenciador de Dispositivos se ele aparece "
                "em 'Portas (COM e LPT)' — ver CONTRIBUTING.md")
            self._json({"ok": False, "erro": "nenhuma porta serial detectada"}, 400)
            return

        acoes = {
            # A porta vai EXPLICITA. Sem isso o PlatformIO auto-detecta e pode
            # escolher outra serial da maquina.
            "/api/flash": (
                [pio or "pio", "run", "-e", "esp32dev", "-t", "upload",
                 "--upload-port", porta_atual or ""],
                "gravacao", True),
            "/api/build": (
                [pio or "pio", "run", "-e", "esp32dev"], "compilacao", False),
            "/api/test": (
                [pio or "pio", "test", "-e", "native"], "testes", False),
        }
        if self.path in acoes:
            argv, rotulo, precisa = acoes[self.path]
            if pio is None:
                self._json({"ok": False, "erro": "PlatformIO nao encontrado"}, 400)
                return
            threading.Thread(
                target=rodar_comando,
                args=(self.hub, self.leitor, argv, rotulo, precisa),
                daemon=True,
            ).start()
            self._json({"ok": True, "iniciado": rotulo})
        elif self.path == "/api/reset":
            ok = self.leitor.resetar_placa()
            if ok:
                self.hub.publicar("info", "reset enviado (pulso DTR/RTS)")
            else:
                self.hub.publicar("erro", "reset falhou: serial nao esta aberta")
            self._json({"ok": ok})
        elif self.path == "/api/chip":
            esptool = list(RAIZ.glob(".pio/**/esptool.py"))
            script = str(Path.home() / ".platformio/packages/tool-esptoolpy/esptool.py")
            porta = self.leitor.porta or achar_porta() or ""
            threading.Thread(
                target=rodar_comando,
                args=(self.hub, self.leitor,
                      [sys.executable, script, "--port", porta, "chip_id"],
                      "deteccao do chip", True),
                daemon=True,
            ).start()
            self._json({"ok": True})
        elif self.path == "/api/send":
            tamanho = int(self.headers.get("Content-Length", 0) or 0)
            # Limite explicito: o console do firmware recusa acima de 96
            # caracteres, e nao ha motivo para aceitar mais aqui.
            if tamanho > 512:
                self._json({"ok": False, "erro": "linha longa demais"}, 400)
                return
            corpo = self.rfile.read(tamanho).decode("utf-8", errors="replace")
            try:
                texto = json.loads(corpo).get("linha", "")
            except Exception:
                texto = ""
            texto = texto.strip()
            if not texto:
                self._json({"ok": False, "erro": "linha vazia"}, 400)
                return
            # Registra ANTES de enviar. O firmware responde em poucos ms —
            # mais rapido que o write()+flush() voltar — e, registrando
            # depois, o log mostrava a resposta antes da pergunta. Se o envio
            # falhar, a linha de erro logo abaixo desmente o "> comando".
            if self.leitor.ser is None:
                self.hub.publicar("erro", f"serial fechada: nao enviei '{texto}'")
                self._json({"ok": False})
                return
            self.hub.publicar("cmd", f"> {texto}")
            ok = self.leitor.enviar_linha(texto)
            self._json({"ok": ok})
        elif self.path == "/api/clear":
            self.hub.limpar()
            self._json({"ok": True})
        elif self.path == "/api/emulador/iniciar":
            tamanho = int(self.headers.get("Content-Length", 0) or 0)
            if tamanho > 512:
                self._json({"ok": False, "erro": "pedido longo demais"}, 400)
                return
            try:
                corpo = json.loads(self.rfile.read(tamanho).decode("utf-8") or "{}")
                porta = str(corpo.get("porta", "")).strip()
                cenario = str(corpo.get("cenario", "partida-fria"))
                latencia = float(corpo.get("latencia_ms", 63))
            except (ValueError, TypeError):
                self._json({"ok": False, "erro": "pedido malformado"}, 400)
                return
            ok, erro = self.emulador.iniciar(porta, cenario, latencia)
            self._json({"ok": ok, "erro": erro}, 200 if ok else 400)
        elif self.path == "/api/emulador/parar":
            self.emulador.parar()
            self._json({"ok": True})
        elif self.path == "/api/emulador/recomecar":
            self._json({"ok": self.emulador.recomecar()})
        else:
            self._json({"erro": "rota desconhecida"}, 404)

    def _vendor(self) -> None:
        """Serve os arquivos de terceiros que acompanham o painel.

        Eles sao versionados junto (vendorizados) em vez de vir de um CDN
        porque esta ferramenta precisa funcionar OFFLINE — na garagem, ou no
        carro, que e justamente onde o ESP32 vai estar.
        """
        nome = self.path.rsplit("/", 1)[-1]
        # Trava de path traversal: so nome simples, nada de ".." ou barras.
        if not nome or "/" in nome or ".." in nome or nome.startswith("."):
            self._json({"erro": "caminho invalido"}, 400)
            return
        arquivo = Path(__file__).parent / "vendor" / nome
        if not arquivo.is_file():
            self._json({"erro": "nao encontrado"}, 404)
            return
        tipos = {".js": "application/javascript", ".css": "text/css",
                 ".woff2": "font/woff2", ".svg": "image/svg+xml"}
        corpo = arquivo.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",
                         tipos.get(arquivo.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(corpo)

    def _stream(self) -> None:
        """Server-Sent Events: uma conexao aberta por navegador.

        Usamos SSE em vez de WebSocket porque o fluxo e so de mao unica
        (servidor -> navegador) e o SSE cabe na biblioteca padrao do Python,
        sem dependencia extra.
        """
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        q = self.hub.assinar()
        try:
            self._chunk(": conectado\n\n")
            ultimo_ping = time.time()
            while True:
                try:
                    evento = q.get(timeout=1.0)
                    self._chunk(f"data: {json.dumps(evento)}\n\n")
                except queue.Empty:
                    # Comentario periodico: mantem a conexao viva atraves de
                    # proxies e detecta navegador fechado.
                    if time.time() - ultimo_ping > 15:
                        self._chunk(": ping\n\n")
                        ultimo_ping = time.time()
        except ConnectionError:
            # Aba fechada ou recarregada no meio do stream. ConnectionError e
            # a familia inteira: BrokenPipe (Linux), Reset e Aborted (Windows,
            # WinError 10054 e 10053). Listar so os do Linux deixava o
            # Windows imprimir um traceback a cada aba fechada.
            pass
        finally:
            self.hub.cancelar(q)


def main() -> None:
    p = argparse.ArgumentParser(description="Painel local do Kanri")
    p.add_argument("--port", type=int, default=8765, help="porta HTTP")
    p.add_argument("--serial", default=None, help="porta serial (auto se omitido)")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--log-dir", default=str(RAIZ / "logs"),
                   help="pasta dos logs serial-AAAA-MM-DD.log (padrao: logs/)")
    p.add_argument("--no-log", action="store_true",
                   help="nao gravar o log em arquivo")
    args = p.parse_args()

    registro = None if args.no_log else RegistroSerial(Path(args.log_dir))
    hub = Hub(registro)
    leitor = LeitorSerial(hub, args.serial, args.baud)
    leitor.start()

    Handler.hub = hub
    Handler.leitor = leitor
    Handler.baud = args.baud
    Handler.emulador = GerenteEmulador(hub, leitor)

    # 127.0.0.1 de proposito: este painel EXECUTA COMANDOS (gravar firmware,
    # compilar). Expor na rede sem autenticacao deixaria qualquer um no mesmo
    # Wi-Fi gravar firmware no seu ESP32. Ver README.md desta pasta.
    servidor = ServidorPainel(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}"

    print(f"Kanri Console  ->  {url}")
    print(f"  projeto : {RAIZ}")
    print(f"  serial  : {args.serial or achar_porta() or 'nao detectada'}")
    print(f"  pio     : {achar_pio() or 'NAO ENCONTRADO'}")
    print(f"  log     : {registro.caminho_de_hoje() if registro else 'desligado'}")
    print("  (Ctrl+C para sair)")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nencerrando...")
        servidor.shutdown()


if __name__ == "__main__":
    main()
