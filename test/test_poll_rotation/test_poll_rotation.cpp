// ============================================================================
//  Testes do rodizio com prioridade
// ============================================================================
//  O que precisa ser verdade:
//    - a rotacao (o prioritario) entra em TODA SEGUNDA leitura;
//    - nenhum outro PID fica sem leitura;
//    - um PID que a ECU nao suporta NUNCA e pedido;
//    - sem nada para pedir, a resposta e -1 — e nada de laco infinito.
// ============================================================================

#include <unity.h>

#include <cstdint>

#include "kanri_obd/poll_rotation.h"

using kanri::obd::PriorityRotation;

void setUp(void) {}
void tearDown(void) {}

namespace {

// Filtro por mascara de bits: bit i ligado = o item i pode ser pedido.
bool por_mascara(void* ctx, std::size_t i) {
  const std::uint32_t mascara = *static_cast<std::uint32_t*>(ctx);
  return (mascara >> i) & 1U;
}

}  // namespace

// O rodizio real do firmware: 0=RPM, 1=temp, 2=borboleta, 3=tensao, 4=vel.
void test_rpm_em_toda_segunda_leitura(void) {
  PriorityRotation r(5, 0);
  const int esperado[] = {0, 1, 0, 2, 0, 3, 0, 4, 0, 1, 0, 2};
  for (const int e : esperado) TEST_ASSERT_EQUAL_INT(e, r.next(nullptr, nullptr));
}

void test_ninguem_fica_sem_leitura(void) {
  PriorityRotation r(5, 0);
  int vezes[5] = {};
  for (int k = 0; k < 80; ++k) ++vezes[r.next(nullptr, nullptr)];
  TEST_ASSERT_EQUAL_INT(40, vezes[0]);  // metade
  for (int i = 1; i < 5; ++i) TEST_ASSERT_EQUAL_INT(10, vezes[i]);
}

// A ECU nao tem o PID 2 (borboleta, digamos): ele some do rodizio.
void test_pid_nao_suportado_nunca_e_pedido(void) {
  std::uint32_t mascara = 0b11011;
  PriorityRotation r(5, 0);
  for (int k = 0; k < 50; ++k) TEST_ASSERT_NOT_EQUAL_INT(2, r.next(por_mascara, &mascara));
}

// Sem a rotacao suportada, vira rodizio simples entre os outros.
void test_sem_o_prioritario_vira_rodizio_simples(void) {
  std::uint32_t mascara = 0b11110;
  PriorityRotation r(5, 0);
  const int esperado[] = {1, 2, 3, 4, 1, 2};
  for (const int e : esperado) TEST_ASSERT_EQUAL_INT(e, r.next(por_mascara, &mascara));
}

// So a rotacao suportada: ela fica com todas as leituras.
void test_so_o_prioritario_fica_com_tudo(void) {
  std::uint32_t mascara = 0b00001;
  PriorityRotation r(5, 0);
  for (int k = 0; k < 10; ++k) TEST_ASSERT_EQUAL_INT(0, r.next(por_mascara, &mascara));
}

void test_nada_para_pedir_devolve_menos_um(void) {
  std::uint32_t mascara = 0;
  PriorityRotation r(5, 0);
  TEST_ASSERT_EQUAL_INT(-1, r.next(por_mascara, &mascara));
  PriorityRotation vazio(0, 0);
  TEST_ASSERT_EQUAL_INT(-1, vazio.next(nullptr, nullptr));
}

// Prioritario fora da faixa: ninguem tem prioridade, rodizio simples.
void test_prioritario_invalido_vira_rodizio_simples(void) {
  PriorityRotation r(3, 99);
  const int esperado[] = {0, 1, 2, 0, 1, 2};
  for (const int e : esperado) TEST_ASSERT_EQUAL_INT(e, r.next(nullptr, nullptr));
}

// O suporte muda no meio (reconectou em outro carro): o rodizio se adapta
// na hora, sem pedir o que deixou de existir.
void test_suporte_que_muda_no_meio(void) {
  std::uint32_t mascara = 0b11111;
  PriorityRotation r(5, 0);
  for (int k = 0; k < 7; ++k) r.next(por_mascara, &mascara);
  mascara = 0b00101;  // so RPM e o item 2
  for (int k = 0; k < 20; ++k) {
    const int i = r.next(por_mascara, &mascara);
    TEST_ASSERT_TRUE(i == 0 || i == 2);
  }
}

// INVARIANTE: para todas as 32 mascaras de suporte de 5 itens, em 200
// chamadas: (a) nunca sai item recusado; (b) todo item permitido aparece;
// (c) se a rotacao e outro item sao permitidos, a rotacao tem pelo menos
// metade das leituras; (d) -1 so quando nada e permitido.
void test_invariante_todas_as_mascaras(void) {
  for (std::uint32_t mascara = 0; mascara < 32; ++mascara) {
    PriorityRotation r(5, 0);
    int vezes[5] = {};
    int nenhum = 0;
    for (int k = 0; k < 200; ++k) {
      const int i = r.next(por_mascara, &mascara);
      if (i < 0) { ++nenhum; continue; }
      TEST_ASSERT_TRUE_MESSAGE((mascara >> i) & 1U, "item recusado foi pedido");
      ++vezes[i];
    }
    if (mascara == 0) {
      TEST_ASSERT_EQUAL_INT(200, nenhum);
      continue;
    }
    TEST_ASSERT_EQUAL_INT(0, nenhum);
    for (int i = 0; i < 5; ++i) {
      if ((mascara >> i) & 1U) TEST_ASSERT_TRUE_MESSAGE(vezes[i] > 0, "item permitido ficou sem leitura");
    }
    if ((mascara & 1U) && (mascara & ~1U)) TEST_ASSERT_TRUE(vezes[0] >= 100);
  }
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_rpm_em_toda_segunda_leitura);
  RUN_TEST(test_ninguem_fica_sem_leitura);
  RUN_TEST(test_pid_nao_suportado_nunca_e_pedido);
  RUN_TEST(test_sem_o_prioritario_vira_rodizio_simples);
  RUN_TEST(test_so_o_prioritario_fica_com_tudo);
  RUN_TEST(test_nada_para_pedir_devolve_menos_um);
  RUN_TEST(test_prioritario_invalido_vira_rodizio_simples);
  RUN_TEST(test_suporte_que_muda_no_meio);
  RUN_TEST(test_invariante_todas_as_mascaras);
  return UNITY_END();
}
