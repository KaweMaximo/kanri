# `test/` — os testes do Kanri

> **Política obrigatória: [docs/TESTING.md](../docs/TESTING.md).**
> Código novo em `lib/` chega com teste — o CI exige 100% de cobertura de
> linhas e bloqueia PR que mexa em `lib/` sem mexer em `test/`.

```bash
pio test -e native                          # tudo, em segundos
pio test -e native -f test_safety_guard     # uma suíte só
pio test -e native -v                        # mostra cada asserção
```

Nada aqui precisa de ESP32, adaptador OBD2 ou carro. O PlatformIO compila a
lógica de `lib/` com o `g++` do seu PC e linka com o framework de teste
[Unity](https://github.com/ThrowTheSwitch/Unity).

## As suítes

Contagem de 02/12/2026. O total oficial fica em
[docs/TESTING.md](../docs/TESTING.md#estado-atual).

| Suíte | Casos | O que garante |
|-------|-------|---------------|
| `test_safety_guard/` | 24 | **Que o firmware não consiga escrever na ECU.** Ver [SAFETY.md](../docs/SAFETY.md) |
| `test_obd_client/` | 44 | Que um pedido proibido não escreva **um único byte** no transporte, e que a conversa com o ELM327 aguente timeout, lixo e resposta atrasada |
| `test_elm327_parser/` | 40 | Que nenhuma resposta malformada do adaptador seja tratada como dado válido |
| `test_pid_decoder/` | 34 | Que a conversão para unidades esteja certa, inclusive nos extremos e fora da faixa física |
| `test_pid_support/` | 25 | Que só se peça à ECU o que ela declarou suportar |
| `test_dtc/` | 15 | Que os códigos de falha sejam lidos certo, e `NO DATA` vire "nenhum" |
| `test_poll_rotation/` | 9 | Que a rotação seja relida mais vezes sem deixar as outras medidas paradas |
| `test_lab_session/` | 11 | Que o modo laboratório sempre volte ao carro sozinho |
| `test_adapter_matcher/` | 22 | Que o firmware escolha o adaptador certo na varredura, pelo nome ou pelo MAC |
| `test_pin_guard/` | 28 | Que o console nunca mexa num pino do ESP32 que travaria o boot, a flash ou a USB |
| `test_settings/` | 24 | Que configuração corrompida na flash não impeça o boot |
| `test_command_parser/` | 43 | Que o console entenda o comando em português ou inglês, e recuse o que não entende |
| `test_state_machine/` | 29 | Que nenhum caminho de falha reinicie o firmware |
| `test_led_pattern/` | 18 | Que cada estado tenha uma piscada distinta, e o ciclo feche |
| `test_button/` | 11 | Que o botão físico não dispare duas vezes por um toque |
| `test_display/` | 26 | Que a tela não exiba número em que não confiamos, e que o erro diga o motivo real |
| `test_seven_seg/` | 17 | Que qualquer valor caiba em 3 dígitos sem mentir |
| `test_max7219/` | 51 | Que os bytes enviados ao chip do mostrador sejam os certos |
| `test_brightness_knob/` | 20 | Que o brilho siga o potenciômetro e a luz ambiente sem tremer |
| `test_smoothing/` | 22 | Que a rampa do visor nunca invente número fora das leituras reais |
| `test_text_format/` | 14 | Que números virem texto certo (arredondamento, extremos, NaN vira traços) |
| **Total** | **527** | Cobertura: **100%** das linhas de `lib/` |

## `helpers/` — os dublês

Header-only, para não precisarem ser compilados separadamente.

| Dublê | Substitui | Para quê |
|-------|-----------|----------|
| `FakeClock` | `millis()` | Testar um timeout de 30 s em microssegundos |
| `FakeTransport` | Bluetooth | Enfileirar exatamente os bytes que quisermos — inclusive lixo binário |
| `FakeElm327` | O adaptador | Um ELM327 que responde, com atraso, `SEARCHING...`, `NO DATA` e silêncio |
| `FakeDisplay` | O display | Afirmar o que apareceria na tela, sem tela |
| `FakeConfigStore` | A flash | Simular leitura falhando, escrita falhando, dados corrompidos |

## Como escrever um teste aqui

```cpp
#include <unity.h>

void setUp(void) {}      // antes de cada caso
void tearDown(void) {}   // depois de cada caso

void test_nome_descritivo_em_portugues(void) {
  TEST_ASSERT_EQUAL_UINT8(esperado, obtido);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_nome_descritivo_em_portugues);
  return UNITY_END();
}
```

**Cada pasta `test_*/` é um binário independente**, com o seu próprio `main()`.
É por isso que o PlatformIO consegue rodar uma suíte isolada com `-f`.

## Prefira invariante a exemplo

O padrão mais valioso deste projeto. Um exemplo escolhido a dedo prova um
caso; uma invariante cobre o que você não pensou.

```cpp
// Exemplo — prova um caso:
void test_modo_04_e_bloqueado(void) { ... }

// Invariante — prova TODOS. Não pode ser enganada por um caso esquecido:
void test_so_os_modos_de_leitura_passam_dos_256(void) {
  for (int mode = 0; mode <= 0xFF; ++mode) {
    // ... exige bloqueio para tudo que não está na lista de leitura
  }
}
```

Já existem exemplos de:

- **varredura exaustiva** — os 256 modos OBD2; todas as combinações de
  estado × evento da máquina de estados
- **fuzz determinístico** — 5.000 entradas pseudoaleatórias no parser,
  verificando invariantes (nunca estoura o buffer, nunca diz "Ok" para um
  modo/PID errado)
- **corrupção simulada** — configuração com todos os bits em 1 (flash
  apagada), tudo zerado, e 500 amostras de ruído
- **verificação de silêncio** — o `FakeTransport` prova que um pedido proibido
  não gera byte algum; é o que separa uma verificação de segurança real de uma
  decorativa

**Semente sempre fixa.** Teste aleatório de verdade falha em dias diferentes,
e ninguém confia num teste que falha sozinho.

## `-Werror` está ligado no ambiente `native`

De propósito: no ambiente de teste, warning é erro. Durante a construção
deste projeto isso já pegou um bug real — um `memset` numa struct que o
compilador sabia não ser um POD trivial (`-Wclass-memaccess`), justamente a
struct que é gravada byte a byte na flash.
