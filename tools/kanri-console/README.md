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

Três abas, com o mesmo cabeçalho: estado do firmware, modo (carro ou
laboratório), versão, porta, tempo ligado e o menu **Ações**.

| Aba | Conteúdo |
|---|---|
| **Dashboard** | Saúde da ligação (Bluetooth, leituras por segundo, respostas rejeitadas, códigos de falha), a **rotação** em destaque com a curva dos últimos 60 s, os **eventos** em frases legíveis e as demais medidas com tendência |
| **Diagnóstico** | Veículo (o alvo do firmware, tensão no conector, PIDs suportados, motivo do último reset), códigos de falha gravados, pendentes e permanentes, e a lista dos monitores de prontidão |
| **Console** | Log ao vivo com filtros por tipo, o campo de comando com o menu **Comandos** e o estado da conexão |

**Só dado real.** Todo número vem de uma linha que o firmware mandou. O que o
firmware ainda não lê (VIN, calibração, monitores de prontidão) aparece como
"não lido", e não como um valor de exemplo. Uma medida sem leitura há mais de
3 s vira `--`, a mesma regra do firmware.

Os **eventos** ("Canal Bluetooth aberto com o ELM327", "ECU respondeu") são
montados pelo servidor a partir do log. Uma tentativa de conexão que falha não
vira aviso: só a perda de uma ligação que estava aberta.

## O que ele faz

Menu **Ações**, no cabeçalho:

| Item | Comando por baixo |
|---|---|
| **Gravar firmware** | `pio run -e esp32dev -t upload` |
| **Compilar** | `pio run -e esp32dev` |
| **Rodar testes** | `pio test -e native` |
| **Reiniciar ESP32** | Pulso DTR/RTS na serial (mesmo reset do botão EN) |
| **Detectar chip** | `esptool chip_id` |
| **Ler códigos de falha** | manda `dtc` ao firmware |
| **Entrar no laboratório / Voltar ao carro** | manda `lab` / `normal` |
| **Limpar log** | limpa a tela; o arquivo em `logs/` continua inteiro |

A saída de cada comando aparece no log, ao vivo, e o resultado vira um evento.

## Visual

Tema escuro de instrumento, com cor só onde tem significado: verde operando,
âmbar atenção, vermelho falha, azul dado, violeta laboratório. É CSS e JS
puros, sem framework e sem nada da internet, porque o painel precisa
funcionar na garagem e no carro. As fontes do design (Inter, Space Grotesk,
JetBrains Mono) são usadas se estiverem instaladas; senão, caem nas do
sistema.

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

## Por que o log filtra "display" e "batida" por padrão

O `SerialDisplay` do firmware redesenha a moldura da tela a cada 500 ms — são
sete linhas ASCII por ciclo. A batida `[hb]` sai a cada 3 s. Sem filtro, as
duas afogam as linhas que importam (`[estado]`, `[retry]`).

O servidor classifica cada linha (estado, retry, bluetooth, comandos,
auditoria, firmware, display, batida), e o painel deixa `display` e `batida`
desligadas por padrão. Ligue no filtro se quiser vê-las. Linhas idênticas
consecutivas também são agrupadas com um contador `×N`.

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
