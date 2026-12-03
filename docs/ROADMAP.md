# Roadmap — Kanri

Uma etapa por vez, cada uma em sua *feature branch*, cada uma com testes.
A regra: **uma versão só fecha quando o `pio test -e native` está verde e a
`main` tem a tag.**

> **Onde estamos (02/12/2026):** o trabalho das etapas v0.2.0 e v0.3.0 está
> pronto e testado, e o firmware já leu o Lancer de verdade (partida a frio
> inteira, sem queda de Bluetooth). Ele ainda **não foi lançado como versão**:
> está em `[Não lançado]` no [CHANGELOG](../CHANGELOG.md), e o `version.h`
> continua em `0.1.0`. Fechar a versão (subir o `version.h`, abrir a seção
> no CHANGELOG e criar a tag) é a próxima decisão de release.

---

## ✅ v0.1.0 — Fundação *(última versão publicada)*

O esqueleto, a rede de segurança e o CI.

- [x] Estrutura PlatformIO com dois ambientes: `esp32dev` e `native`
- [x] Quatro módulos com interfaces definidas e responsabilidade documentada
- [x] **Portão read-only** (`safety.h`) com allowlist de modos, PIDs e comandos AT
- [x] **Parser ELM327** completo, com sanitização e validação
- [x] Máquina de estados com invariantes de fail-safe
- [x] Backoff exponencial
- [x] Configuração com validação e `clamp_to_valid()`
- [x] Testes unitários rodando no PC, com **100% de cobertura de linhas**
      em `lib/`, incluindo *fuzz* determinístico
- [x] Política de testes cobrada pelo CI (cobertura + PR que mexe em `lib/`
      sem mexer em `test/` é bloqueado) — ver [TESTING.md](TESTING.md)
- [x] Watchdog armado
- [x] CI no GitHub Actions: build + testes em todo PR
- [x] Documentação de segurança, arquitetura e hardware

**Como verificar:** `pio test -e native` → tudo verde (contagem atual em
[TESTING.md](TESTING.md)). `pio run -e esp32dev` → compila.

---

## ✅ v0.2.0 — Conexão e leitura de PIDs *(pronta, não lançada)*

O primeiro dado real vindo do carro.

### Bluetooth
- [x] `src/hal/bt_serial_transport.h/.cpp` — Bluetooth Classic SPP
- [x] Varredura procurando pelo **nome** (`adapter_name`, tipicamente `OBDII`)
- [x] Conexão direta por `adapter_mac`, que pula a varredura
- [x] Pareamento com PIN, com tratamento de timeout
- [x] Reconexão automática usando a `RetryPolicy`
- [x] `board_build.partitions = huge_app.csv` no `platformio.ini`

### Protocolo ELM327
- [x] `ObdClient::initialize()` — sequência `ATZ`, `ATE0`, `ATL0`, `ATS0`, `ATH0`, `ATSP0`
- [x] `ObdClient::read_pid()` — envio, leitura até o prompt `>`, timeout
- [x] `ObdClient::read_adapter_voltage()` — comando `ATRV`
- [x] Retentativa apenas em falha transitória (`is_transient()`)

### Decodificação
- [x] Fórmulas de conversão por PID (RPM = `(A*256+B)/4`, temperatura = `A-40`, …)
- [x] Testes de conversão com valores conhecidos, incluindo os extremos
- [x] Validação de faixa física: 9.000 rpm num 4B11 é dado corrompido, não leitura

### Descoberta
- [x] Consultar PIDs `0x00`, `0x20`, `0x40` ao conectar
- [x] Consultar somente o que a ECU declarou suportar

### Códigos de falha
- [x] Gravados, pendentes e permanentes (modos `03`, `07`, `0A`)
- [x] `NO DATA` num pedido de códigos é lido como "nenhum código", não como erro

### Persistência
- [x] `NvsConfigStore` real usando a lib `Preferences`
- [x] `clamp_to_valid()` aplicado em toda leitura da flash

### Testes
- [x] `ObdClient` testado com `FakeTransport`: resposta parcial, timeout,
      lixo no meio, resposta atrasada do PID anterior

**Critério de pronto:** ✅ o firmware conectou no ELM327 do Lancer, leu RPM,
temperatura, tensão e borboleta, e mostrou no monitor serial e no painel.

---

## ✅ v0.3.0 — Mostrador de 7 segmentos no painel *(pronta, não lançada)*

Referência de produto: **FuelTech WB-O2 Nano**. Um número grande, legível de
relance, montado no painel. Ver [HARDWARE.md](HARDWARE.md#display-7-segmentos-3-dígitos-via-max7219).

- [x] `build_frame()` textual completo (serve ao `SerialDisplay` e ao painel web)
- [x] `seven_seg`: formatar um valor para **3 dígitos**, escolhendo sozinho
      quantas casas decimais cabem
- [x] Rótulo curto antes do valor ao trocar de medida (`rPn`, `AGU`, `bAt`)
- [x] Debounce do botão físico, que troca a medida mostrada
- [x] Driver do **MAX7219** por SPI
- [x] Brilho por hardware: potenciômetro + sensor de luz (LDR)
- [x] **Rampa** entre leituras: o número sobe e desce de forma contínua, em
      vez de saltar

**Critério de pronto:** dá para dirigir com o aparelho no painel e ler a
medida sem esforço, trocando de grandeza com um toque. *Falta conferir com o
aparelho montado no carro.*

---

## ✅ Ferramentas de bancada *(prontas, não lançadas)*

Não estavam no plano original; nasceram da necessidade de testar sem ir ao
carro a cada mudança.

- [x] **Kanri Console** (`tools/kanri-console`): painel web local com estado,
      telemetria, gráficos, diagnóstico, console e gravação do firmware.
      Roda no Linux e no Windows (`start.sh` / `start.ps1`)
- [x] **Modo laboratório**: o ESP32 aceita o PC no lugar do carro, com piscada
      própria no LED, e volta sozinho ao carro depois de 30 min sem PC
- [x] **Emulador de ELM327** (`tools/kanri-emulador`) com o perfil da captura
      real do Lancer, controlado pelo painel
- [x] **Rodízio com prioridade**: a rotação é relida a cada ~160 ms (antes,
      ~1,3 s). Próximos passos de velocidade na issue #50

---

## 📋 v0.4.0 — Dashboard e usabilidade

- [ ] Mínimo/máximo por sessão (RPM máximo, temperatura máxima)
- [ ] Alertas configuráveis (ex.: temperatura acima do limite)
- [ ] VIN via Modo 09, com suporte a resposta multi-frame
- [ ] Menu de configuração no próprio aparelho
- [ ] Cadência de leitura adaptativa — *em parte feita* (rodízio com
      prioridade); o resto (vários PIDs por pedido, folga adaptativa) está na
      issue #50
- [ ] Mais PIDs no rodízio: correção de combustível (STFT/LTFT) e sonda lambda
- [ ] Comando `default` no console, que desfaz os modos de teste de uma vez

---

## 📋 v0.5.0 — Instalação permanente

- [ ] *Deep sleep* ao perder o barramento, para o caso de a alimentação não
      ser comutada pela ignição — ESP32 ativo com Bluetooth consome ~120 mA,
      o bastante para impedir a partida depois de alguns dias
- [ ] Religar ao detectar atividade no barramento
- [ ] Placa e caixa definitivas, *plug and play*

---

## 💭 Além disso (ideias, sem compromisso)

- Registro em cartão SD, para análise depois
- Portal Wi-Fi, app ou página para configuração
- Envio de telemetria para a nuvem
- Cálculo de consumo instantâneo a partir de MAF + velocidade
- Suporte a mais de um veículo, com perfis

---

## O que está fora de escopo — permanentemente

Estas não são "ainda não". São **não**, e o motivo está em
[SAFETY.md](SAFETY.md#1-somente-leitura--a-regra-que-não-se-negocia):

- ❌ Limpar códigos de falha (Modo 04)
- ❌ Comandar atuadores (Modo 08)
- ❌ Qualquer escrita na ECU
- ❌ Reprogramação de módulos (remap incluído)
- ❌ Comando `ATSH` (definir header CAN)
