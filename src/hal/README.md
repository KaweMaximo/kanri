# `src/hal/` — Hardware Abstraction Layer (adaptadores)

Aqui vive **todo** o código que fala com hardware de verdade: `Arduino.h`,
`BluetoothSerial`, `Preferences`, drivers de display.

## Por que separado de `lib/`?

Regra de ouro do Kanri:

> Nada em `lib/` inclui `Arduino.h`.

Isso é o que permite rodar `pio test -e native` e ver os testes passarem no
PC em segundos, sem ESP32 conectado. `Arduino.h` não existe no PC — se a
lógica dependesse dele, não haveria como testá-la.

A divisão é o padrão **Ports & Adapters** (também chamado de arquitetura
hexagonal):

| Peça | Onde fica | O que é |
|------|-----------|---------|
| **Porta** (interface) | `lib/<modulo>/include/` | A promessa: `ITransport`, `IDisplay`, `ISevenSeg`, `IClock`, `IConfigStore` |
| **Adaptador real** | `src/hal/` | Cumpre a promessa usando hardware |
| **Adaptador de teste** | `test/helpers/` | Cumpre a promessa usando RAM |

A lógica depende **só da porta**. Trocar OLED por TFT, ou Bluetooth Classic
por BLE, mexe apenas no adaptador.

## Estado atual

| Arquivo | O que faz |
|---------|-----------|
| `arduino_clock.h` | `millis()` do Arduino. |
| `bt_serial_transport.h/.cpp` | Bluetooth Classic SPP. Como **mestre**, conecta no ELM327 do carro (pelo nome ou pelo MAC, com PIN); como **escravo**, aparece como `Kanri` para o PC no modo laboratório. Por causa do `BluetoothSerial`, o `platformio.ini` usa `huge_app.csv`. |
| `nvs_config_store.h/.cpp` | Grava e lê a configuração na flash com a lib `Preferences`. Quem valida o que voltou da flash é a lógica em `lib/kanri_config`. |
| `max7219_display.h/.cpp` | Manda ao chip MAX7219, por SPI, os bytes que `lib/kanri_display/max7219` montou. |
| `gpio_led.h` | Liga e desliga o LED de estado (com suporte a LED ativo em nível baixo). |
| `serial_display.h/.cpp` | "Desenha" a tela no monitor serial: é o que o Kanri Console lê. |
| `null_transport.h` | Transporte que nunca conecta. Não é mais usado no firmware; fica como exemplo mínimo de adaptador e para exercitar o caminho degradado à mão. |

## O que entra depois

- Acordar e dormir (*deep sleep*) conforme o barramento, para não drenar a
  bateria do carro. Ver [docs/ROADMAP.md](../../docs/ROADMAP.md).
