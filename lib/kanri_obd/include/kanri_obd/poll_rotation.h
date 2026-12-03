#pragma once
// ============================================================================
//  kanri_obd/poll_rotation.h — Qual PID pedir agora
// ============================================================================
//  O barramento tem uma capacidade fixa de respostas por segundo. A pergunta
//  e como reparti-la.
//
//  O RODIZIO SIMPLES (o de antes) dava a mesma fatia a todo mundo: com cinco
//  PIDs, cada um recebia 1/5 das leituras. Mas as grandezas mudam em ritmos
//  muito diferentes — medido no Lancer em 02/12/2026:
//
//      rotacao ........ salta centenas de rpm em decimos de segundo
//      temperatura .... ~10 C por MINUTO no pior momento do aquecimento
//      tensao ......... estavel em +-0,1 V
//
//  Dar a mesma fatia a temperatura e a rotacao desperdica o barramento com o
//  que nao muda, e deixa o visor de rotacao (o que o motorista olha) relendo
//  a cada ~1 s. Com prioridade, a rotacao entra em TODA SEGUNDA leitura:
//
//      R, temp, R, borboleta, R, tensao, R, velocidade, R, temp, ...
//
//  Os demais continuam sendo lidos — em rodizio entre si, nas vagas que
//  sobram. Nenhum fica sem leitura.
//
//  Logica pura: quem decide se um PID "vale a pena" (a ECU o suporta?) e o
//  chamador, por uma funcao. Nada de hardware aqui.
// ============================================================================

#include <cstddef>

namespace kanri::obd {

/// Diz se o item `indice` do rodizio pode ser pedido agora.
using PollFilter = bool (*)(void* ctx, std::size_t indice);

class PriorityRotation {
 public:
  /// @param count        quantos itens ha no rodizio
  /// @param prioritario  o indice do item que entra a cada duas leituras
  ///                     (fora da faixa: nenhum tem prioridade, vira rodizio
  ///                     simples)
  PriorityRotation(std::size_t count, std::size_t prioritario);

  /// O proximo indice a pedir, ou -1 se nenhum item pode ser pedido.
  ///
  /// Com `filtro` nulo, todos podem. Nunca devolve um item que o filtro
  /// recusa: pedir um PID que a ECU nao tem so rende NO DATA e tempo perdido.
  int next(PollFilter filtro, void* ctx);

 private:
  bool pode(PollFilter filtro, void* ctx, std::size_t i) const;

  std::size_t count_;
  std::size_t prio_;
  std::size_t proximo_outro_ = 0;
  bool vez_do_prio_ = true;
};

}  // namespace kanri::obd
