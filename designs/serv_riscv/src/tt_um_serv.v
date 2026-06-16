/*
 * tt_um_serv — the SERV bit-serial RV32I core (Olof Kindgren, ISC) wrapped for a
 * Tiny Tapeout tile. Work order docs/work/08-serv-riscv.md.
 *
 * This is INTEGRATION of silicon-proven RTL, not CPU design. The vendored SERV
 * sources live in src/serv/ (see src/serv/PROVENANCE.md). We instantiate
 * serv_rf_top — the variant that bundles SERV's latch/flop register file, so
 * there is NO SRAM macro (that is deferred to order 09).
 *
 * Memory map (Harvard split — SERV has separate instruction and data buses):
 *   - Instruction bus -> on-chip ROM holding a tiny hand-encoded RV32I firmware
 *     (a counter written to the GPIO output). RESET_PC = 0.
 *   - Data bus -> a minimal GPIO MMIO. A store to GPIO_BASE latches the low byte
 *     onto uo_out; a load from GPIO_BASE+4 returns ui_in.
 *
 * Firmware (hand-encoded; no riscv toolchain needed — see ROM below):
 *     lui  x1, 0x80000     ; x1 = 0x80000000 (GPIO base)
 *     addi x2, x0, 0       ; counter = 0
 *  L: sw   x2, 0(x1)       ; *GPIO = counter      (uo_out = counter[7:0])
 *     addi x2, x2, 1       ; counter++
 *     jal  x0, L           ; loop forever
 *
 * uio is reserved for a future QSPI program loader (ROM cut: all inputs, oe=0).
 */
`default_nettype none

module tt_um_serv (
    input  wire [7:0] ui_in,    // firmware-readable GPIO input byte
    output wire [7:0] uo_out,   // firmware-visible GPIO output byte (the observable)
    input  wire [7:0] uio_in,   // reserved for future QSPI loader (unused)
    output wire [7:0] uio_out,  // driven 0 (ROM cut)
    output wire [7:0] uio_oe,   // driven 0 = all uio inputs (ROM cut)
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam [31:0] GPIO_BASE = 32'h8000_0000;   // store-to-out / load-from-in base

    wire rst = ~rst_n;

    // ------------------------------------------------------------------ //
    // SERV instruction & data buses
    // ------------------------------------------------------------------ //
    wire [31:0] ibus_adr;
    wire        ibus_cyc;
    reg  [31:0] ibus_rdt;
    reg         ibus_ack;

    wire [31:0] dbus_adr;
    wire [31:0] dbus_dat;
    wire [3:0]  dbus_sel;
    wire        dbus_we;
    wire        dbus_cyc;
    reg  [31:0] dbus_rdt;
    reg         dbus_ack;

    serv_rf_top #(
        .RESET_PC (32'd0),
        .WITH_CSR (1)
    ) cpu (
        .clk          (clk),
        .i_rst        (rst),
        .i_timer_irq  (1'b0),
        .o_ibus_adr   (ibus_adr),
        .o_ibus_cyc   (ibus_cyc),
        .i_ibus_rdt   (ibus_rdt),
        .i_ibus_ack   (ibus_ack),
        .o_dbus_adr   (dbus_adr),
        .o_dbus_dat   (dbus_dat),
        .o_dbus_sel   (dbus_sel),
        .o_dbus_we    (dbus_we),
        .o_dbus_cyc   (dbus_cyc),
        .i_dbus_rdt   (dbus_rdt),
        .i_dbus_ack   (dbus_ack),
        // Extension / MDU interface unused (MDU=0)
        .o_ext_rs1    (),
        .o_ext_rs2    (),
        .o_ext_funct3 (),
        .i_ext_rd     (32'd0),
        .i_ext_ready  (1'b0),
        .o_mdu_valid  ()
    );

    // ------------------------------------------------------------------ //
    // Instruction ROM (hand-encoded firmware). Single-cycle-delayed ack,
    // matching SERV's servant_ram convention (ack <= cyc & ~ack).
    // ------------------------------------------------------------------ //
    localparam integer ROM_WORDS = 8;
    reg [31:0] rom [0:ROM_WORDS-1];
    initial begin
        rom[0] = 32'h800000B7;   // lui  x1, 0x80000
        rom[1] = 32'h00000113;   // addi x2, x0, 0
        rom[2] = 32'h0020A023;   // sw   x2, 0(x1)
        rom[3] = 32'h00110113;   // addi x2, x2, 1
        rom[4] = 32'hFF9FF06F;   // jal  x0, -8   (back to rom[2])
        rom[5] = 32'h00000013;   // nop
        rom[6] = 32'h00000013;   // nop
        rom[7] = 32'h00000013;   // nop
    end

    wire [$clog2(ROM_WORDS)-1:0] rom_idx = ibus_adr[$clog2(ROM_WORDS)+1:2];
    always @(posedge clk) begin
        if (rst) ibus_ack <= 1'b0;
        else     ibus_ack <= ibus_cyc & ~ibus_ack;
        ibus_rdt <= rom[rom_idx];
    end

    // ------------------------------------------------------------------ //
    // GPIO MMIO on the data bus.
    //   store to GPIO_BASE   -> latch dbus_dat[7:0] onto uo_out
    //   load  from GPIO_BASE+4 -> return {24'b0, ui_in}
    // ------------------------------------------------------------------ //
    reg [7:0] gpio_out;
    wire      sel_in = (dbus_adr == (GPIO_BASE + 32'd4));
    always @(posedge clk) begin
        if (rst) begin
            dbus_ack <= 1'b0;
            gpio_out <= 8'd0;
        end else begin
            dbus_ack <= dbus_cyc & ~dbus_ack;
            if (dbus_cyc & dbus_we & ~dbus_ack)        // first cycle of the access
                gpio_out <= dbus_dat[7:0];
            dbus_rdt <= sel_in ? {24'b0, ui_in} : {24'b0, gpio_out};
        end
    end

    assign uo_out  = gpio_out;
    assign uio_out = 8'b0;
    assign uio_oe  = 8'b0;

    wire _unused = &{ena, uio_in, dbus_sel, dbus_adr[31:3], ibus_adr[31:$clog2(ROM_WORDS)+2], 1'b0};

endmodule

`default_nettype wire
