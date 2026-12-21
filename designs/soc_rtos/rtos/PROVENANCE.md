# RTOS provenance — FreeRTOS-Kernel (SoC Arc S-4)

## What is vendored

The **FreeRTOS-Kernel** core scheduler, vendored under
`FreeRTOS-Kernel/` (a subset — only the files this port needs):

| Path | Role |
|---|---|
| `FreeRTOS-Kernel/tasks.c` | the scheduler core (task lists, tick, context-switch hook, task notifications) |
| `FreeRTOS-Kernel/list.c` | the intrusive list primitives the scheduler uses |
| `FreeRTOS-Kernel/queue.c` | queues/semaphores (vendored for completeness; **not linked** by the demo, which uses task notifications — see the boot Makefile) |
| `FreeRTOS-Kernel/portable/MemMang/heap_4.c` | the coalescing heap allocator |
| `FreeRTOS-Kernel/include/*.h` | the kernel public headers |
| `FreeRTOS-Kernel/LICENSE.md` | the upstream MIT license (verbatim) |

## Source + version

- **Upstream:** https://github.com/FreeRTOS/FreeRTOS-Kernel
- **Pinned commit:** `e146d6444c3d80b60dc75735438dc6c21d533747` (branch `main`,
  cloned 2026-06-20).
- **Version:** `V11.1.0+` (`tskKERNEL_VERSION_NUMBER` in `include/task.h`).
- **License:** **MIT** (`LICENSE.md`). MIT permits vendoring + modification with
  attribution; the license text is kept verbatim and unmodified.

The vendored core C files are **unmodified** from upstream.

## What is ORIGINAL to MandalaThread (the port)

The stock FreeRTOS GCC/RISC-V port
(`upstream portable/GCC/RISC-V`) is **incompatible with PicoRV32**: it uses the
standard RISC-V trap CSRs (`mstatus`/`mtvec`/`mepc`/`mcause`), `ecall`, and `mret`,
none of which PicoRV32 implements (PicoRV32 uses its own IRQ ABI — ADR D-015).

So the **port layer is original to MandalaThread**, written against the PicoRV32 IRQ
ABI (`maskirq`/`setq`/`getq`/`retirq` custom opcodes + the CLINT):

| Path | Role |
|---|---|
| `port/portmacro.h` | the port type/critical-section/yield contract |
| `port/port.c` | `pxPortInitialiseStack`, `xPortStartScheduler`, the CLINT-tick + MSI-yield IRQ dispatcher, critical sections via `maskirq` |
| `port/portasm.S` | the PROGADDR_IRQ context-save/dispatch/restore trampoline + first-task launch, using the PicoRV32 q-register IRQ ABI |

The application + glue (`../fw/main.c`, `start.S`, `app.ld`, `FreeRTOSConfig.h`,
`socrtos.h`, `libc_min.c`) are likewise original to MandalaThread.

## Why FreeRTOS (ADR D-018)

See `docs/decisions.md` D-018 for the RTOS choice (FreeRTOS vs Zephyr) and the
rationale for the custom PicoRV32 port.
