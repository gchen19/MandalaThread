/*
 * boot_rom — on-chip boot ROM holding the first-stage bootloader (SoC Arc S-3).
 *
 * No SRAM macro (D-014): a flop/logic word array preloaded from a $readmemh hex
 * (the bootloader built by the riscv32 toolchain, committed under test/fw_hex/).
 * The core's reset vector points here (PROGADDR_RESET = 0x0000_0000); the ROM is
 * read-only. The bootloader it contains reads the flash header, copies the
 * application's .text/.data from the QSPI FLASH window into the QSPI PSRAM window
 * (via the memory-mapped S-1 controllers), then jumps to the entry in PSRAM.
 *
 * Word-addressed via adr[(AW+1):2]; single-cycle ack. Writes are ignored (ROM)
 * but still ACK so a stray store never hangs the bus. ROM_INIT (a hex path) is
 * passed by the test/harden config; if empty the ROM resets to 0 (the core then
 * traps immediately — a deliberate, observable state).
 *
 * SoC Arc S-5 silicon bake: when `ROM_INIT_HEX` is defined (the LibreLane harden
 * passes the bootloader hex via VERILOG_DEFINES, a parse-time literal), $readmemh is
 * the SOLE memory initializer — the zero-fill loop is excluded on that path. This is
 * load-bearing: yosys lowers the zero loop and $readmemh to separate $meminit cells
 * and merges them by priority (not initial-block order) after flatten, so a zero loop
 * would override $readmemh and bake an ALL-ZERO ROM (the core would trap on its first
 * fetch in GL sim). See ADR D-017 + docs/work/13 (GL-boot fix). RTL sim never defines
 * the macro, so it keeps the zero-loop + ROM_INIT-param path below.
 *
 * Provenance: original to MandalaThread; mirrors the dp_ram pattern from
 * designs/rv32_core/src/dp_ram.v made read-only.
 */
`default_nettype none

module boot_rom #(
    parameter integer WORDS    = 256,        // 1 KiB bootloader ROM
    parameter integer AW       = 8,          // clog2(WORDS)
    parameter         ROM_INIT = ""
) (
    input  wire        clk,
    input  wire        rst,
    input  wire [31:0] wb_adr,
    input  wire [31:0] wb_dat_w,
    input  wire [3:0]  wb_sel,
    input  wire        wb_we,
    input  wire        wb_stb,
    input  wire        wb_cyc,
    output reg  [31:0] wb_dat_r,
    output reg         wb_ack
);
    reg [31:0] mem [0:WORDS-1];
    integer i;
    initial begin
`ifdef ROM_INIT_HEX
        // Synthesis bake path (SoC Arc S-5): yosys executes $readmemh only when the
        // filename is a STRING LITERAL at parse time, so SYNTH_PARAMETERS (a
        // post-parse chparam) cannot bake the ROM — the harden passes the bootloader
        // hex via VERILOG_DEFINES (`ROM_INIT_HEX="...boot.hex"`) instead, which IS a
        // parse-time literal. The booted netlist then holds the real bootloader as
        // constant logic (the silicon ROM is fixed at synthesis; unlike rv32_core's
        // flop RAM it cannot be reloaded in GL). See config_signoff.yaml + ADR D-017.
        //
        // CRITICAL (D-017 GL-boot fix): do NOT also run the zero-fill loop on this
        // path. RTL `initial` blocks apply assignments sequentially, so a zero loop
        // followed by $readmemh leaves the hex words in place — but yosys lowers each
        // statement to a separate `$meminit` port and merges them by *priority*, not
        // source order, after `flatten`. The 256-word zero `$meminit` then overrides
        // the `$readmemh` `$meminit`, baking the ROM to ALL ZEROS — the synthesized
        // first instruction reads 0x00000000 (an illegal insn), so the PicoRV32 traps
        // on its first fetch in GL sim (PC never leaves 0x0). Letting $readmemh be the
        // SOLE memory initializer makes the baked ROM match the RTL contents. RTL sim
        // never defines this macro, so the cocotb ROM_INIT param path below is
        // unaffected. (Any address $readmemh does not cover stays 0 via SETUNDEF at
        // synth / Verilator --x-initial 0 in GL — the bootloader is fully covered.)
        $readmemh(`ROM_INIT_HEX, mem);
`else
        for (i = 0; i < WORDS; i = i + 1) mem[i] = 32'd0;
        if (ROM_INIT != "") begin
            // Simulation / param-driven path (cocotb passes ROM_INIT, a hex path).
            $readmemh(ROM_INIT, mem);
        end
`endif
    end

    wire [AW-1:0] idx = wb_adr[AW+1:2];
    wire access = wb_cyc & wb_stb & ~wb_ack;

    always @(posedge clk) begin
        if (rst) begin
            wb_ack <= 1'b0; wb_dat_r <= 32'd0;
        end else begin
            wb_ack   <= access;        // ack reads AND writes (writes are no-ops)
            wb_dat_r <= mem[idx];      // read-only data
        end
    end

    wire _unused = &{wb_we, wb_sel, wb_dat_w, wb_adr[31:AW+2], 1'b0};

endmodule

`default_nettype wire
