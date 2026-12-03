#include "kanri_obd/poll_rotation.h"

namespace kanri::obd {

PriorityRotation::PriorityRotation(std::size_t count, std::size_t prioritario)
    : count_(count), prio_(prioritario) {}

bool PriorityRotation::pode(PollFilter filtro, void* ctx, std::size_t i) const {
  return filtro == nullptr || filtro(ctx, i);
}

int PriorityRotation::next(PollFilter filtro, void* ctx) {
  if (count_ == 0) return -1;
  const bool tem_prio = prio_ < count_ && pode(filtro, ctx, prio_);

  if (tem_prio && vez_do_prio_) {
    vez_do_prio_ = false;
    return static_cast<int>(prio_);
  }

  // A vez e de um dos outros: o proximo, em rodizio, que possa ser pedido.
  // No maximo uma volta inteira — sem laco infinito se ninguem puder.
  for (std::size_t volta = 0; volta < count_; ++volta) {
    const std::size_t i = (proximo_outro_ + volta) % count_;
    if (i == prio_ || !pode(filtro, ctx, i)) continue;
    proximo_outro_ = (i + 1) % count_;
    vez_do_prio_ = true;
    return static_cast<int>(i);
  }

  // Nenhum outro pode: o prioritario fica com todas as vagas, se puder.
  return tem_prio ? static_cast<int>(prio_) : -1;
}

}  // namespace kanri::obd
