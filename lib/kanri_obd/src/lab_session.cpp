#include "kanri_obd/lab_session.h"

#include "kanri_core/i_clock.h"

namespace kanri::obd {

void LabSession::enter(std::uint32_t now_ms) {
  active_ = true;
  since_ms_ = now_ms;
}

void LabSession::exit() { active_ = false; }

void LabSession::touch(std::uint32_t now_ms) {
  if (active_) since_ms_ = now_ms;
}

std::uint32_t LabSession::idle_remaining_ms(std::uint32_t now_ms) const {
  if (!active_) return 0;
  // Subtracao, nunca comparacao de instantes: o millis() envolve a cada
  // ~49 dias, e "agora < prazo" daria errado justamente nessa hora.
  const std::uint32_t passou = core::elapsed_ms(now_ms, since_ms_);
  return passou >= kLabIdleTimeoutMs ? 0 : kLabIdleTimeoutMs - passou;
}

bool LabSession::consume_idle_expiry(std::uint32_t now_ms) {
  if (!active_ || idle_remaining_ms(now_ms) > 0) return false;
  active_ = false;
  return true;
}

}  // namespace kanri::obd
