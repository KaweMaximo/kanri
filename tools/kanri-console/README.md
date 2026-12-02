# Kanri Console

Painel web local para acompanhar o ESP32 enquanto você desenvolve.

Funciona em **Linux e Windows**. Use o script de partida da raiz, que acha
sozinho um Python com `pyserial`:

```bash
./start.sh                  # Linux
```

```powershell
.\start.ps1                 # Windows
```

Os dois abrem em http://127.0.0.1:8765. Instalação no Windows (driver,
Python, PlatformIO): ver [CONTRIBUTING](../../CONTRIBUTING.md#windows).

## O que ele mostra

| Painel | Conteúdo |
|---|---|
| **Conexão** | Porta serial detectada, se está aberta, e qual chip respondeu |
| **Estado do firmware** | O estado atual da máquina de estados, lido dos logs em tempo real (`Boot`, `Degraded`, `Polling`…) |
| **Retentativas** | Número da tentativa e intervalo do backoff |
| **Log ao vivo** | Saída serial com carimbo de tempo, colorida por tipo de linha |

## O que ele faz

| Botão | Comando por baixo |
|---|---|
| **Gravar firmware** | `pio run -e esp32dev -t upload` |
| **Reiniciar** | Pulso DTR/RTS na serial (mesmo reset do botão EN) |
| **Compilar** | `pio run -e esp32dev` |
| **Rodar testes** | `pio test -e native` |
| **Detectar chip** | `esptool chip_id` |

A saída de cada comando aparece no mesmo log, ao vivo.

## O detalhe que faz funcionar: a porta é exclusiva

Só **um** processo pode abrir a porta serial (`/dev/ttyUSB0`, `COM3`) por vez.
Se o painel ficasse segurando a porta, `pio run -t upload` falharia com
*"could not open port"*.

Então, ao gravar, o painel:

1. fecha a serial e avisa no log;
2. roda o `pio`, transmitindo a saída;
3. reabre a serial e volta a mostrar o log do firmware.

É a mesma razão pela qual você não consegue ter o monitor serial do VS Code
aberto e gravar ao mesmo tempo.

O contrário também vale: se **outro programa** já estiver com a porta (o
terminal serial do Chrome, por exemplo), o painel **não a toma**. Ele avisa
uma vez e tenta de novo, com intervalo crescente, até a porta ser liberada.

## Como ele acha a porta

Pelo `serial.tools.list_ports`, que pergunta ao sistema operacional quais
portas existem **sem abrir nenhuma**. Vale igual em Linux e Windows, porque
compara o **VID:PID** do chip USB (o "RG" dele), e não o nome da porta:

| Chip | VID:PID |
|---|---|
| CP210x (o deste projeto) | `10C4:EA60` |
| CH340 | `1A86:7523` |
| CH9102 | `1A86:55D4` |
| FT232 | `0403:6001` |

Se nenhum desses aparecer, vale qualquer outra porta USB. Portas **sem**
VID ficam de fora de propósito: no Windows são as COM do Bluetooth; no
Linux, as `/dev/ttyS*` da placa-mãe. Gravar numa delas por engano não daria
certo, e a mensagem de erro apontaria para o lugar errado.

## Log em arquivo: `logs/serial-AAAA-MM-DD.log`

Cada linha que o painel recebe também é gravada em arquivo, um por dia:

```
19:43:07.756 [estado] Boot --(BootDone)--> ScanningAdapter
19:43:07.757 [painel:cmd] > teste
```

Linhas sem rótulo vieram do ESP32. As com `[painel:...]` são do próprio painel:
comando enviado, erro, saída do `pio`.

**Por que existe:** a porta é exclusiva, mas um arquivo pode ser lido por
quantos programas quiserem ao mesmo tempo. Você acompanha pelo navegador
enquanto outra ferramenta (um `tail -f`, um `Get-Content -Wait`, ou uma sessão
de IA) lê o arquivo, sem disputar a porta.

A pasta `logs/` está no `.gitignore`: os logs podem conter o MAC do adaptador e
dados do carro, e crescem todo dia.

Se o disco falhar, o painel desliga só o log em arquivo, avisa uma vez e segue
funcionando.

## Segurança

O servidor escuta **apenas em `127.0.0.1`** — não na rede.

Isso é deliberado: o painel **executa comandos** na sua máquina (gravar
firmware, compilar). Se escutasse em `0.0.0.0`, qualquer um na mesma rede Wi-Fi
poderia gravar firmware no seu ESP32 ou disparar builds. Não há autenticação,
justamente porque o acesso é restrito à sua própria máquina.

**Não mude o bind para `0.0.0.0`** sem colocar autenticação antes.

## Por que o log filtra "display" por padrão

O `SerialDisplay` do firmware redesenha a moldura da tela a cada 500 ms — são
sete linhas ASCII por ciclo. Sem filtro, elas afogam as linhas que importam
(`[estado]`, `[retry]`).

O servidor classifica cada linha e o painel deixa a categoria `display`
desligada por padrão. Ligue no chip `display` se quiser ver a tela como ela
aparece no monitor serial. Linhas idênticas consecutivas também são agrupadas
com um contador `×N`.

## Backoff na reconexão da serial

A porta serial é exclusiva de um processo. Se outro processo a abrir (um
segundo painel, ou `pio device monitor`), o `pyserial` falha com
*"device reports readiness to read but returned no data"*.

O painel **não** reage a isso reconectando em laço apertado — isso gerava
dezenas de mensagens por segundo e escondia o log útil. Ele recua
progressivamente (0,25 s → 2 s) e não repete a mesma mensagem em sequência.

É a mesma lição do `RetryPolicy` do firmware, e vale pelo mesmo motivo:
insistir sem pausa transforma um problema em ruído.

## Requisitos

- Python 3.9+
- `pyserial` — já vem com o PlatformIO. Se rodar fora do venv:
  `pip install pyserial` (ver [CONTRIBUTING](../../CONTRIBUTING.md#instalando-o-platformio))

Sem dependência de rede: a interface não carrega nada de CDN.

## Opções

Valem igual para `./start.sh` e `.\start.ps1`, que repassam tudo ao
`server.py`:

```bash
./start.sh --port 9000          # outra porta HTTP
./start.sh --serial /dev/ttyUSB1   # Linux: força a porta
./start.sh --baud 115200
./start.sh --no-browser         # não abrir o navegador
./start.sh --log-dir /tmp/kanri # logs em outra pasta
./start.sh --no-log             # não gravar log em arquivo
```

```powershell
.\start.ps1 --serial COM3       # Windows: força a porta
```
