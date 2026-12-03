# Kanri 管理

**Telemetria OBD2 read-only para ESP32.** Lê os dados do carro por um
adaptador ELM327 Bluetooth e mostra num display.

*Kanri* (管理) significa "gestão", "monitoramento" em japonês.

> ### ⚠️ Somente leitura. Sem exceção.
> Este firmware **nunca** escreve na ECU do veículo. Só os oito modos OBD2 de
> **leitura** são permitidos (`01`, `02`, `03`, `05`, `06`, `07`, `09`, `0A`),
> e essa regra é imposta por código com testes que rodam em todo Pull Request:
> não é só uma promessa no README. Limpar códigos (`04`), comandar atuadores
> (`08`) e o `ATSH` ficam de fora, sempre.
> Leia **[docs/SAFETY.md](docs/SAFETY.md)** antes de contribuir.

| | |
|---|---|
| **Versão** | 0.1.0 publicada; o que veio depois está em `[Não lançado]` no [CHANGELOG](CHANGELOG.md) |
| **Veículo alvo** | Mitsubishi Lancer 2.0 2014, motor 4B11 |
| **Adaptador** | ELM327 Placa Dupla VS1.5 (PIC18F25K80), Bluetooth Classic |
| **Placa** | ESP32 **clássico** (WROOM-32 / DevKit v1) — [não serve S3/C3](docs/HARDWARE.md#placa-tem-que-ser-esp32-clássico) |
| **Framework** | Arduino sobre ESP-IDF, via PlatformIO |
| **Testes** | centenas de casos no PC em segundos, **100% de cobertura de linhas** em `lib/` (números em [TESTING.md](docs/TESTING.md)) |

---

## Estado atual: o que existe e o que não existe

O Kanri **já lê o carro**. Em 02/12/2026, a primeira captura real com o Lancer
registrou a partida a frio inteira (25 → 84 °C, marcha lenta de 1.570 → 955
rpm), sem nenhuma queda de ligação.

| ✅ Funcionando e testado | ⏳ Ainda não |
|---|---|
| Bluetooth Classic com o ELM327: por nome ou direto pelo MAC, com PIN | VIN e calibração (modo `09`) |
| Sequência AT, leitura de PIDs e conversão para unidades | Monitores de prontidão (PID `01`) |
| Descoberta dos PIDs que a ECU suporta (`0100`/`0120`/`0140`) | Mais PIDs no rodízio (STFT/LTFT, sonda lambda) |
| **Rodízio com prioridade**: rotação relida a cada ~160 ms | Leitura ainda mais rápida: ver a issue #50 |
| Códigos de falha gravados, pendentes e permanentes (`03`/`07`/`0A`) | *Deep sleep* para não drenar a bateria |
| Portão read-only (allowlist de modos, PIDs e comandos AT) | Placa e caixa definitivas |
| Mostrador de 7 segmentos (MAX7219) com **rampa** entre leituras | |
| Barra de LEDs, potenciômetro e sensor de luz com brilho automático | |
| Configuração gravada na flash (NVS), validada ao ler | |
| Máquina de estados com fail-safe, backoff e watchdog | |
| **Modo laboratório**: o PC no lugar do carro, com o emulador | |
| Kanri Console: painel web local (Linux e Windows) | |

---

## Arquitetura

```mermaid
graph LR
    CAR["🚗 Lancer 4B11<br/>ECU"]
    OBD["Conector OBD2<br/><i>CAN 500 kbit/s</i>"]
    ELM["Adaptador ELM327<br/><i>Bluetooth Classic</i>"]
    ESP["ESP32-WROOM-32"]
    DISP["Display"]

    CAR <-->|"somente leitura<br/>8 modos de leitura"| OBD
    OBD <--> ELM
    ELM <-->|"SPP / texto ASCII"| ESP
    ESP --> DISP

    style CAR fill:#5a1a1a,stroke:#ff4a4a,color:#fff
    style ESP fill:#1a3a5a,stroke:#4a9eff,color:#fff
```

Internamente, o projeto separa **lógica pura** (testável no PC) de **código de
hardware**:

```mermaid
graph TD
    MAIN["src/main.cpp<br/><i>a cola</i>"]
    HAL["src/hal/<br/><i>adaptadores de hardware</i>"]

    CORE["kanri_core<br/>máquina de estados,<br/>backoff, telemetria"]
    OBD["kanri_obd<br/>parser ELM327,<br/>portão read-only"]
    CFG["kanri_config<br/>settings, validação"]
    DISP["kanri_display<br/>view model"]

    FAKES["test/helpers/<br/><i>dublês de teste</i>"]

    MAIN --> HAL
    MAIN --> CORE & OBD & CFG & DISP
    HAL -.implementa as portas.-> OBD
    HAL -.implementa as portas.-> DISP
    FAKES -.implementam as MESMAS portas.-> OBD
    FAKES -.implementam as MESMAS portas.-> DISP
    OBD --> CORE
    DISP --> CORE

    style CORE fill:#1a3a5a,stroke:#4a9eff,color:#fff
    style OBD fill:#1a3a5a,stroke:#4a9eff,color:#fff
    style CFG fill:#1a3a5a,stroke:#4a9eff,color:#fff
    style DISP fill:#1a3a5a,stroke:#4a9eff,color:#fff
    style HAL fill:#5a3a1a,stroke:#ff9e4a,color:#fff
    style MAIN fill:#5a3a1a,stroke:#ff9e4a,color:#fff
    style FAKES fill:#1a5a3a,stroke:#4aff9e,color:#fff
```

O ponto central: `src/hal/` (hardware real) e `test/helpers/` (dublês)
implementam **as mesmas interfaces**. É isso que faz os testes rodarem no PC
sem simulação aproximada.

Detalhes em **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## Por que Arduino e não ESP-IDF puro?

Você vai ver muita gente dizer que ESP-IDF é "o profissional". Para **este**
projeto, e para quem está começando em firmware, Arduino é a escolha certa:

| | Arduino (escolhido) | ESP-IDF puro |
|---|---|---|
| **Bluetooth Classic SPP** | `BluetoothSerial` — funciona em ~10 linhas | Configurar Bluedroid na mão: GAP, SPP callbacks, event loop |
| **Bibliotecas de display** | Centenas prontas (`U8g2`, `TFT_eSPI`, `LVGL`) | Poucas; muitas vezes é preciso portar |
| **Material de aprendizado** | Enorme, e voltado a iniciante | Bom, mas assume conhecimento de RTOS |
| **Controle fino** | Menos | Total |
| **Curva de aprendizado** | Suave | Íngreme |

O detalhe que resolve o dilema: **o framework Arduino do ESP32 roda *em cima*
do ESP-IDF.** Não é um beco sem saída — dá para chamar API do IDF direto
quando precisar. O `main.cpp` já faz isso com o watchdog (`esp_task_wdt_*`).

E a decisão fica ainda mais barata por causa da arquitetura: **a lógica de
negócio em `lib/` não inclui `Arduino.h`.** Se algum dia migrar para ESP-IDF
puro, você reescreve os quatro arquivos de `src/hal/` — não o projeto.

---

## Como rodar

### 1. Instalar o PlatformIO

> ⚠️ `pip install platformio` **não funciona** no Ubuntu 24.04+ / Debian 12+
> (PEP 668 — o Python do sistema é *externally managed*).

```bash
# Opção mais idiomática (precisa de sudo uma vez)
sudo apt install pipx && pipx ensurepath
pipx install platformio gcovr
```

Sem `sudo`, ou para outras opções, veja
**[CONTRIBUTING.md](CONTRIBUTING.md#instalando-o-platformio)**.

### 2. Rodar os testes (não precisa de hardware)

```bash
pio test -e native
```

Isso compila a lógica pura com o `g++` do seu PC e roda todos os testes em
segundos. No Windows, isso exige um `g++` (MinGW); sem ele, o CI roda os
testes em todo PR.
**Rode isso antes de qualquer commit.**

> **Política do projeto: código novo em `lib/` chega com teste.** Não é
> recomendação — o CI exige **100% de cobertura de linhas** e bloqueia PR que
> mexa em `lib/` sem mexer em `test/`. Ver **[docs/TESTING.md](docs/TESTING.md)**.

### 3. Compilar o firmware

```bash
pio run -e esp32dev
```

### 4. Gravar no ESP32

```bash
pio run -e esp32dev -t upload
pio device monitor          # 115200 baud
```

### 5. Ou use o painel

```bash
./start.sh                  # Linux   — abre http://127.0.0.1:8765
```

```powershell
.\start.ps1                 # Windows — idem
```

Um painel web local que mostra o **estado do firmware ao vivo** (lido dos logs
da máquina de estados), o log serial com carimbo de tempo, e botões para
gravar, reiniciar, compilar e rodar os testes — sem decorar comando nenhum.

Ele escuta **apenas em `127.0.0.1`**, porque executa comandos na sua máquina.
Cada linha da serial também vai para `logs/serial-AAAA-MM-DD.log`, que outros
programas podem ler enquanto o painel segura a porta.
Detalhes em [`tools/kanri-console/`](tools/kanri-console/).

### Atalhos úteis

| Comando | O que faz |
|---------|-----------|
| `pio test -e native -f test_safety_guard` | Roda só uma suíte |
| `pio test -e native_coverage` + `gcovr --root . --filter 'lib/.*'` | Mede cobertura |
| `pio test -e native -v` | Mostra cada asserção |
| `pio run -e esp32dev -t clean` | Limpa o build |
| `pio run -t size` | Detalha o uso de flash e RAM |

---

## Estrutura do projeto

```
kanri/
├── platformio.ini          # ambientes de build (esp32dev e native)
├── CLAUDE.md               # convenções do projeto (leia se for contribuir)
│
├── lib/                    # LÓGICA PURA — sem Arduino.h, testável no PC
│   ├── kanri_core/         # máquina de estados, backoff, telemetria, LED, botão
│   ├── kanri_obd/          # ELM327, portão read-only, PIDs, DTC, rodízio, laboratório
│   ├── kanri_config/       # settings, validação, console de comandos
│   └── kanri_display/      # 7 segmentos, MAX7219, brilho, suavização
│
├── src/                    # FIRMWARE — aqui pode Arduino.h
│   ├── main.cpp            # a cola: escolhe adaptadores e junta tudo
│   └── hal/                # adaptadores de hardware
│
├── test/                   # TESTES — rodam no PC
│   ├── helpers/            # dublês (FakeClock, FakeTransport, …)
│   └── test_*/             # uma suíte por módulo (contagem em docs/TESTING.md)
│
├── start.sh / start.ps1    # sobe o painel de desenvolvimento (Linux / Windows)
├── tools/
│   ├── kanri-console/      # painel web local (estado, logs, gravar, laboratório)
│   └── kanri-emulador/     # o PC no lugar do ELM327 + ECU, para o laboratório
│
└── docs/
    ├── SAFETY.md           # ⚠️ requisitos de segurança — leia primeiro
    ├── TESTING.md          # política de testes (obrigatória)
    ├── ARCHITECTURE.md     # decisões de projeto e diagramas
    ├── HARDWARE.md         # veículo, placa, adaptador, alimentação
    └── ROADMAP.md          # o que vem em cada versão
```

---

## Hardware

⚠️ **Ligar um ESP32 direto nos 12 V do carro destrói o ESP32.** A rede
elétrica veicular vai de 6 V (partida) a 40 V+ (*load dump*). Os requisitos
obrigatórios de alimentação estão em
**[SAFETY.md § 5](docs/SAFETY.md#5-requisitos-elétricos--a-rede-de-12-v-é-hostil)**
e a topologia recomendada em
**[HARDWARE.md](docs/HARDWARE.md#alimentação--leia-antes-de-ligar-qualquer-coisa)**.

| Item | O que usar |
|------|-----------|
| Placa | ESP32-WROOM-32 / DevKit v1 (**não** S3, C3 ou C6) |
| Adaptador | ELM327 Placa Dupla VS1.5 / PIC18F25K80, **Bluetooth Classic** — [por que esse é dos bons](docs/HARDWARE.md#adaptador-elm327--o-modelo-confirmado-deste-projeto) |
| Alimentação | Buck ≥40 V entrada, ≥1 A + TVS + proteção de polaridade + fusível |
| Display | A definir na v0.3 |

---

## Contribuindo

Leia **[CLAUDE.md](CLAUDE.md)** (convenções), **[docs/SAFETY.md](docs/SAFETY.md)**
(requisitos) e **[docs/TESTING.md](docs/TESTING.md)** (política de testes) primeiro.

Resumo do fluxo:

```bash
git switch -c feat/nome-da-coisa
# ... trabalha ...
pio test -e native          # tem que estar verde
git commit -m "feat(obd): descrição curta"
git push -u origin feat/nome-da-coisa
gh pr create
```

- `main` é protegida: só recebe merge via PR com os **6 checks** verdes
- Commits seguem [Conventional Commits](https://www.conventionalcommits.org/pt-br/)
- Código novo em `lib/` chega com teste — cobrado por cobertura de 100% das linhas
- Mudança de código ou infra atualiza o [CHANGELOG.md](CHANGELOG.md) — também cobrado
- Versionamento [SemVer](https://semver.org/lang/pt-BR/)

---

## Licença

MIT — ver [LICENSE](LICENSE).
