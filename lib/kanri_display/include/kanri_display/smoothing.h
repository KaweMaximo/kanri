#pragma once
// ============================================================================
//  kanri_display/smoothing.h — Deixar o painel parecer um instrumento
// ============================================================================
//  Dois problemas diferentes, os dois com a mesma cara de "robotico":
//
//  O VALOR PULA DE SEGUNDO EM SEGUNDO
//  ----------------------------------
//  O rodizio le cinco PIDs, entao cada medida chega a cada ~1 s. Escrevendo
//  direto no mostrador, o numero fica parado um segundo e SALTA. Nao e ruido:
//  e a taxa de atualizacao aparecendo na cara do motorista.
//
//  A correcao nao e ler mais rapido — o barramento OBD tem o ritmo que tem. E
//  ANDAR ate o valor novo, quadro a quadro, no ritmo da TELA (dezenas de Hz).
//  E o que um ponteiro de instrumento faz por inercia mecanica.
//
//  Mas suavizar tudo deixaria o painel LENTO, que e pior que pular: pisar no
//  acelerador e ver a rotacao chegar um segundo depois nao serve. Dai o
//  SALTO: mudanca grande vai direto, mudanca pequena desliza.
//
//  O BRILHO MUDA DE GOLPE
//  ----------------------
//  Girar o potenciometro pula degraus inteiros de intensidade. Caminhar um
//  passo por quadro transforma o degrau em transicao.
//
//  Tudo aqui e funcao pura. Da para ver o painel "andando" no PC.
// ============================================================================

#include <cstdint>

namespace kanri::display {

/// Quanto do caminho ate o valor novo se anda por quadro, em porcentagem.
///
/// 25 % por quadro a 30 Hz chega perto do valor em ~150 ms: rapido o
/// suficiente para nao parecer atrasado, lento o suficiente para o ultimo
/// digito parar de tremer.
constexpr std::uint8_t kSmoothStepPercent = 25;

/// Suaviza um valor que chega em saltos.
class ValueSmoother {
 public:
  /// @param span  a faixa fisica da grandeza (max - min). E dela que sai o
  ///              limiar de salto, porque 100 significa coisas diferentes em
  ///              rpm e em graus: 10% de 8000 rpm sao 800, 10% de 255 graus
  ///              sao 25. Um limiar absoluto serviria a uma medida e
  ///              estragaria as outras.
  explicit ValueSmoother(float span = 100.0F) : span_(span > 0 ? span : 100.0F) {}

  /// Anda um passo em direcao a `alvo` e devolve onde estamos agora.
  float update(float alvo);

  /// Esquece o historico. Chamar quando a leitura fica invalida: sem isso, ao
  /// voltar o valor deslizaria a partir do numero ANTIGO, mostrando por
  /// alguns quadros uma medida que o carro nunca teve.
  void reset();

  bool started() const { return iniciado_; }
  float value() const { return atual_; }

 private:
  float span_;
  float atual_ = 0.0F;
  bool iniciado_ = false;
};

// ---------------------------------------------------------------------------
//  SampleInterpolator: a rampa entre duas leituras reais
// ---------------------------------------------------------------------------
//  O ValueSmoother acima resolve o tremor, mas tem um "salto": mudanca maior
//  que 10% da faixa vai direto. Na rotacao (faixa de 8.000), qualquer coisa
//  acima de 800 rpm entre duas leituras saltava. Numa acelerada, com leitura
//  a cada ~1 s, era salto sempre — o "pulo drastico" visto no laboratorio.
//
//  Este interpolador nao salta. Quando chega uma leitura nova, ele traca uma
//  RETA do valor que esta na tela ate ela, com a duracao do intervalo que
//  vem separando as leituras. O visor anda por essa reta a cada quadro; quando
//  a proxima leitura chega, ele esta chegando ao alvo e emenda a proxima reta.
//
//  O preco e um atraso de UMA leitura (com o rodizio novo, ~130 ms na
//  rotacao). O que nao acontece: mostrar um numero que o carro nao teve. O
//  valor desenhado esta sempre ENTRE o que estava na tela e a leitura real
//  mais nova — nunca alem dela, nunca extrapolado.

/// A rampa mais curta e a mais longa. Abaixo de 40 ms seria um salto com
/// outro nome; acima de 600 ms, uma leitura atrasada viraria uma rampa lenta
/// demais para o visor parecer vivo.
constexpr std::uint32_t kMinRampMs = 40;
constexpr std::uint32_t kMaxRampMs = 600;

class SampleInterpolator {
 public:
  /// Chegou uma leitura real, medida em `t_ms`.
  ///
  /// Leituras nao finitas (NaN, infinito) sao ignoradas: lixo nao entra na
  /// rampa. A primeira leitura vale inteira, sem rampa a partir do zero.
  void sample(float valor, std::uint32_t t_ms);

  /// O valor a desenhar em `agora_ms`. Antes de qualquer leitura, 0.
  float value_at(std::uint32_t agora_ms) const;

  /// Esquece tudo: a proxima leitura vale inteira. Chamar quando a medida
  /// fica invalida, para a volta nao rampar a partir de um valor velho.
  void reset();

  bool started() const { return iniciado_; }

 private:
  float de_ = 0.0F;
  float para_ = 0.0F;
  std::uint32_t inicio_ms_ = 0;
  std::uint32_t duracao_ms_ = 0;
  std::uint32_t ultima_ms_ = 0;
  bool iniciado_ = false;
};

/// Caminha um passo de `atual` para `alvo`, de um em um.
///
/// Existe separada para o brilho, onde o valor e inteiro e pequeno (0..15 no
/// MAX7219) e uma media daria degraus fracionarios que o chip nao tem.
std::uint8_t step_toward(std::uint8_t atual, std::uint8_t alvo);

}  // namespace kanri::display
