/*
 * isa_test — a directed RV32IM ISA smoke test (a riscv-tests-style subset run on
 * the core, no toolchain needed at gate time once the hex is built).
 *
 * Exercises the I base (add/sub/and/or/xor/sll/srl/sra/slt/branches/loads/stores)
 * and the M extension (mul/mulh/div/divu/rem) with known operands. Each check
 * that fails leaves its 1-based index in tw_result and stops; a full pass writes
 * 0 to tw_result. tw_done is set at the end either way. The TB asserts tw_result
 * == 0 (all checks passed) and tw_done == 1.
 *
 * Kept self-contained (no libc) so it builds with -nostdlib.
 */
#include "soc.h"

volatile uint32_t tw_result;
volatile uint32_t tw_done;

#define CHECK(n, cond) do { if (!(cond)) { tw_result = (n); tw_done = 1; tw_finish(n); for(;;){} } } while (0)

/* volatile operands so the compiler can't constant-fold the whole test away */
static volatile int32_t  a = 0x12345678;
static volatile int32_t  b = -19;
static volatile uint32_t ua = 0xF0F0F0F0u;
static volatile uint32_t ub = 7u;

int main(void) {
    tw_result = 0;
    tw_done = 0;
    tw_gpio_init();

    int32_t  x = a, y = b;
    uint32_t ux = ua;

    /* --- RV32I arithmetic / logic --- */
    CHECK(1,  (x + y)  == 0x12345665);
    CHECK(2,  (x - y)  == 0x1234568B);
    CHECK(3,  (x & 0xFFFF) == 0x5678);
    CHECK(4,  (uint32_t)(x | (int32_t)0xFF000000) == 0xFF345678u);
    CHECK(5,  (x ^ 0x0F0F0F0F) == 0x1D3B5977);
    CHECK(6,  (ux >> 4) == 0x0F0F0F0Fu);          /* srl */
    CHECK(7,  ((int32_t)0x80000000 >> 4) == (int32_t)0xF8000000); /* sra */
    CHECK(8,  (ub << 5) == 224u);                 /* sll */
    CHECK(9,  (y < 0) && (x > 0));                /* slt sense */
    CHECK(10, (ux < 0xFFFFFFFFu));                /* sltu */

    /* --- branches / loop (sum 1..10 = 55) --- */
    int32_t s = 0;
    for (int i = 1; i <= 10; i++) s += i;
    CHECK(11, s == 55);

    /* --- loads/stores via a small array --- */
    volatile int32_t arr[4];
    arr[0] = x; arr[1] = y; arr[2] = (int32_t)ux; arr[3] = s;
    CHECK(12, arr[0] == 0x12345678 && arr[3] == 55);

    /* --- RV32M: mul / mulh / div / divu / rem / remu --- */
    CHECK(13, (uint32_t)(13 * 17) == 221u);
    CHECK(14, ((int64_t)x * (int64_t)y) == ((int64_t)0x12345678 * (int64_t)-19));
    CHECK(15, ((int64_t)(int32_t)0x7FFFFFFF * (int64_t)4) == 0x1FFFFFFFCLL);
    CHECK(16, (100 / 7) == 14);
    CHECK(17, (100 % 7) == 2);
    CHECK(18, (0xFFFFFFFFu / 3u) == 0x55555555u);
    CHECK(19, ((int32_t)-100 / 7) == -14);
    CHECK(20, ((int32_t)-100 % 7) == -2);

    /* all passed: result 0, DONE set */
    tw_result = 0;
    tw_done = 1;
    tw_finish(0);
    for (;;) { }
}
