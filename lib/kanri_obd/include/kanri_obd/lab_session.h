#pragma once
// ============================================================================
//  kanri_obd/lab_session.h — Modo laboratorio: o PC no lugar do carro
// ============================================================================
//  PARA QUE ISSO EXISTE
//
//  Desenvolver a leitura OBD so com o carro ligado e lento, gasta bateria, e o
//  carro so mostra o que quer naquele dia. No modo laboratorio, um PC finge
//  ser o ELM327 + a ECU, e o ESP32 conversa com ele sem saber a diferenca.
//
//  POR QUE O ESP32 VIRA ESCRAVO NO LABORATORIO
//  -------------------------------------------
//  No carro, o ESP32 e MESTRE: ele chama o ELM327. Tentamos fazer o mesmo com
//  o PC e nao fechou (02/12/2026):
//    - chamando o PC, o Windows pergunta "Permitir?" a uma pessoa, e o clique
//      chega depois dos 10 s em que o ESP32 espera (`status:9`);
//    - o PC chamando o ESP32-mestre, o Windows o acha, mas desiste: um mestre
//      nao oferece porta serial para quem liga para ele.
//  Como ESCRAVO, o ESP32 se apresenta como um adaptador comum, e o Windows
//  pareia do jeito padrao. Depois de aberto, o canal serial e simetrico: o
//  firmware manda `ATZ`, `010C`... e le as respostas do mesmo jeito.
//
//  Bonus: nao precisa trocar o MAC do adaptador. A configuracao do carro fica
//  intacta, e sair do laboratorio e voltar a ela.
//
//  POR QUE TEM PRAZO
//  -----------------
//  O aparelho fica no OBD2, cujo pino 16 e energizado mesmo com o carro
//  desligado — ele quase nunca reinicia. Um modo laboratorio esquecido ficaria
//  esperando um PC para sempre, sem ler o carro e puxando da bateria. Entao:
//  30 min SEM o PC conectado e ele volta sozinho ao normal. Com o PC
//  conectado, o prazo e renovado a cada volta do laco.
//
//  A SEGURANCA NAO MUDA: o modo troca so quem esta do outro lado do radio. Todo
//  pedido continua passando por safety.h antes de sair.
//
//  Logica pura: entra o relogio, sai a decisao. O radio fica em src/hal/.
// ============================================================================

#include <cstdint>

namespace kanri::obd {

/// Quanto tempo o modo laboratorio espera, sem PC conectado, antes de
/// voltar sozinho ao carro.
constexpr std::uint32_t kLabIdleTimeoutMs = 30U * 60U * 1000U;

class LabSession {
 public:
  /// Entra no laboratorio (ou, se ja estiver, recomeca a contagem).
  void enter(std::uint32_t now_ms);

  /// Sai na mao (comando `normal`). Nao gera aviso de prazo vencido.
  void exit();

  /// Esta no laboratorio? Decide o papel do radio e para onde conectar.
  bool active() const { return active_; }

  /// Houve PC conectado agora: zera a contagem de ociosidade.
  void touch(std::uint32_t now_ms);

  /// Quanto falta para sair sozinho, em ms. 0 se fora do laboratorio.
  std::uint32_t idle_remaining_ms(std::uint32_t now_ms) const;

  /// Devolve true UMA vez, quando o prazo de ociosidade vence, e sai do
  /// laboratorio. O firmware usa isso para voltar o radio ao modo do carro
  /// e avisar no log exatamente uma vez.
  bool consume_idle_expiry(std::uint32_t now_ms);

 private:
  std::uint32_t since_ms_ = 0;
  bool active_ = false;
};

}  // namespace kanri::obd
