# Emulador de ELM327

O PC fazendo o papel do **ELM327 + a ECU do Lancer 2.0 (4B11)**, para
desenvolver e estudar a leitura sem o carro por perto.

## Como usar

O jeito normal é pelo **Kanri Console**: no modo laboratório, aparece o card
**Emulador de ELM327**.

1. No painel: **Ações → Entrar no laboratório**. O ESP32 vira o adaptador
   Bluetooth "Kanri".
2. Na primeira vez, pareie o "Kanri" no Windows (*Adicionar dispositivo →
   Bluetooth → Kanri*). O Windows cria uma porta COM de **saída** para ele.
3. No card do emulador: a porta de saída já vem escolhida (o painel a
   reconhece pelo MAC). Escolha o cenário e clique em **Iniciar**.

Em segundos o ESP32 conecta, inicializa o "ELM327" e entra em `Polling`. O
Dashboard passa a mostrar os números do emulador, com a faixa violeta lembrando
que **não são do carro**.

Sem o painel, pela linha de comando:

```powershell
python tools/kanri-emulador/elm327_emulado.py COM5 --cenario partida-fria
```

## Cenários

| Cenário | De onde vem |
|---|---|
| `partida-fria` | **captura real** de 02/12/2026: 25 → 84 °C em ~8 min, marcha lenta 1.570 → 955 rpm, borboleta 16,4 → 12,9%, tensão caindo a 10,8 V na partida |
| `marcha-lenta-quente` | **captura real**, o fim dela: 953 rpm (±8), 84 °C, 14,1 V |
| `ignicao-on` | **captura real**, o começo dela: motor parado, 25 °C, 12,0 V |
| `aceleradas` | **sintético**: a marcha lenta quente com subidas a 3.000 rpm a cada 8 s. Ainda não capturamos aceleradas |

**Recomeçar cenário** volta o relógio do cenário para zero. Na partida a frio,
isso é dar a partida de novo.

## O que ele imita

- **Latências medidas no carro:** ~63 ms por PID (ajustável no painel), ~33 ms
  por comando AT, ~0,8 s no `ATZ`, ~2,4 s na primeira busca de protocolo, com o
  `SEARCHING...` do adaptador real.
- **O protocolo do ELM327:** eco (`ATE0/1`), espaços (`ATS0/1`), linefeed
  (`ATL0/1`), `ATSP0`, `ATRV`, o prompt `>`.
- **Códigos de falha como o Lancer respondeu:** gravados e pendentes =
  nenhum; permanentes (modo 0A) = `NO DATA`.
- **Só os 5 PIDs capturados** (`0C`, `05`, `11`, `42`, `0D`). O resto recebe
  `NO DATA`. O mapa de suporte (`0100`/`0120`/`0140`) é **provisório**: é
  montado a partir desses 5 até lermos o mapa real do carro.

## Segurança

Qualquer pedido de **escrita** (modos `04`, `08`, `14`, `2E`, `31`, `3E`,
`ATSH`, `ATPP`) recebe `?`, como o ELM327 faz com o que não entende, e vira
**alerta vermelho** no painel. O contador "Pedidos de escrita" tem de ficar em
zero. Se um dia subir, o firmware mandou algo que a allowlist de `safety.h`
deveria ter barrado.

É um segundo par de olhos, e não um substituto: a regra continua sendo
imposta pelo firmware e testada em `test_safety_guard`.

## Testes

```powershell
python -m unittest discover -s tools/kanri-emulador -v
```

São 26 casos: protocolo, segurança, mapa de suporte (com uma varredura de 300
conjuntos aleatórios) e o perfil conferido contra a captura. O ruído é
determinístico (semente fixa): o mesmo instante do mesmo cenário dá sempre o
mesmo número.
