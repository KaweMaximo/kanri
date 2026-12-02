// ============================================================================
//  Testes do modo laboratorio
// ============================================================================
//  O que precisa ser verdade:
//    - fora do laboratorio, nada acontece (o carro e o padrao);
//    - sem PC conectado, ele SEMPRE sai sozinho no prazo: nao existe
//      laboratorio eterno puxando da bateria;
//    - com o PC conectado, o prazo e renovado;
//    - o aviso de "venceu" sai uma vez so;
//    - nada disso quebra quando o millis() envolve.
// ============================================================================

#include <unity.h>

#include <cstdint>

#include "kanri_obd/lab_session.h"

using kanri::obd::kLabIdleTimeoutMs;
using kanri::obd::LabSession;

void setUp(void) {}
void tearDown(void) {}

void test_comeca_fora_do_laboratorio(void) {
  LabSession lab;
  TEST_ASSERT_FALSE(lab.active());
  TEST_ASSERT_EQUAL_UINT32(0, lab.idle_remaining_ms(0));
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(0xFFFFFFFFU));
}

void test_prazo_padrao_e_trinta_minutos(void) {
  TEST_ASSERT_EQUAL_UINT32(1800000U, kLabIdleTimeoutMs);
}

void test_sem_pc_sai_sozinho_exatamente_no_prazo(void) {
  LabSession lab;
  lab.enter(1000);
  TEST_ASSERT_TRUE(lab.active());
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(1000 + kLabIdleTimeoutMs - 1));
  TEST_ASSERT_TRUE(lab.active());
  TEST_ASSERT_TRUE(lab.consume_idle_expiry(1000 + kLabIdleTimeoutMs));
  TEST_ASSERT_FALSE(lab.active());
}

void test_aviso_de_prazo_sai_uma_vez_so(void) {
  LabSession lab;
  lab.enter(0);
  TEST_ASSERT_TRUE(lab.consume_idle_expiry(kLabIdleTimeoutMs));
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(kLabIdleTimeoutMs + 1));
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(0xFFFFFFF0U));
}

void test_tempo_restante_diminui_ate_zero(void) {
  LabSession lab;
  lab.enter(0);
  TEST_ASSERT_EQUAL_UINT32(kLabIdleTimeoutMs, lab.idle_remaining_ms(0));
  TEST_ASSERT_EQUAL_UINT32(kLabIdleTimeoutMs - 60000U, lab.idle_remaining_ms(60000));
  TEST_ASSERT_EQUAL_UINT32(0, lab.idle_remaining_ms(kLabIdleTimeoutMs));
  TEST_ASSERT_EQUAL_UINT32(0, lab.idle_remaining_ms(kLabIdleTimeoutMs * 2U));
}

// Com o PC conectado, o firmware chama touch() a cada volta: o laboratorio
// dura o quanto o trabalho durar.
void test_pc_conectado_renova_o_prazo(void) {
  LabSession lab;
  lab.enter(0);
  lab.touch(kLabIdleTimeoutMs - 10U);
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(kLabIdleTimeoutMs + 100U));
  TEST_ASSERT_TRUE(lab.active());
  TEST_ASSERT_TRUE(lab.consume_idle_expiry(2U * kLabIdleTimeoutMs - 10U));
}

// touch() fora do laboratorio nao pode ligar nada.
void test_touch_fora_do_laboratorio_nao_entra(void) {
  LabSession lab;
  lab.touch(5000);
  TEST_ASSERT_FALSE(lab.active());
  TEST_ASSERT_EQUAL_UINT32(0, lab.idle_remaining_ms(5000));
}

// Sair na mao nao e vencer: quem mandou `normal` ja sabe.
void test_sair_na_mao_nao_gera_aviso(void) {
  LabSession lab;
  lab.enter(0);
  lab.exit();
  TEST_ASSERT_FALSE(lab.active());
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(kLabIdleTimeoutMs * 3U));
}

// Mandar `lab` de novo recomeca a contagem.
void test_reentrar_recomeca_a_contagem(void) {
  LabSession lab;
  lab.enter(0);
  lab.enter(1000000U);
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(kLabIdleTimeoutMs + 5U));
  TEST_ASSERT_TRUE(lab.consume_idle_expiry(1000000U + kLabIdleTimeoutMs));
}

// O millis() do ESP32 envolve a cada ~49,7 dias. Um laboratorio aberto logo
// antes disso tem de continuar aberto depois, e vencer no prazo certo.
void test_sobrevive_ao_millis_envolvendo(void) {
  LabSession lab;
  const std::uint32_t quase_fim = 0xFFFFFFFFU - 999U;  // 1 s antes de envolver
  lab.enter(quase_fim);
  TEST_ASSERT_FALSE(lab.consume_idle_expiry(5000U));  // ja envolveu
  TEST_ASSERT_EQUAL_UINT32(kLabIdleTimeoutMs - 6000U, lab.idle_remaining_ms(5000U));
  TEST_ASSERT_TRUE(lab.consume_idle_expiry(kLabIdleTimeoutMs - 1000U));
}

// INVARIANTE: de qualquer instante inicial, sem touch(), o laboratorio fica
// ativo EXATAMENTE durante [inicio, inicio + prazo), e restante + decorrido
// da sempre o prazo. Varre o intervalo inteiro, incluindo o envolvimento.
void test_invariante_ativo_exatamente_durante_o_prazo(void) {
  const std::uint32_t inicios[] = {0U, 12345U, 0xFFFFF000U, 0xFFFFFFFFU};
  const std::uint32_t passo_base = kLabIdleTimeoutMs / 200U;
  for (const std::uint32_t inicio : inicios) {
    for (std::uint32_t passou = 0; passou <= kLabIdleTimeoutMs + passo_base;
         passou += passo_base) {
      LabSession lab;
      lab.enter(inicio);
      const std::uint32_t agora = inicio + passou;
      const bool dentro = passou < kLabIdleTimeoutMs;
      if (dentro) {
        TEST_ASSERT_EQUAL_UINT32(kLabIdleTimeoutMs, lab.idle_remaining_ms(agora) + passou);
      } else {
        TEST_ASSERT_EQUAL_UINT32(0, lab.idle_remaining_ms(agora));
      }
      TEST_ASSERT_EQUAL(!dentro, lab.consume_idle_expiry(agora));
      TEST_ASSERT_EQUAL(dentro, lab.active());
    }
  }
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_comeca_fora_do_laboratorio);
  RUN_TEST(test_prazo_padrao_e_trinta_minutos);
  RUN_TEST(test_sem_pc_sai_sozinho_exatamente_no_prazo);
  RUN_TEST(test_aviso_de_prazo_sai_uma_vez_so);
  RUN_TEST(test_tempo_restante_diminui_ate_zero);
  RUN_TEST(test_pc_conectado_renova_o_prazo);
  RUN_TEST(test_touch_fora_do_laboratorio_nao_entra);
  RUN_TEST(test_sair_na_mao_nao_gera_aviso);
  RUN_TEST(test_reentrar_recomeca_a_contagem);
  RUN_TEST(test_sobrevive_ao_millis_envolvendo);
  RUN_TEST(test_invariante_ativo_exatamente_durante_o_prazo);
  return UNITY_END();
}
