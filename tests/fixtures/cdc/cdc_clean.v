// CDC CLEAN twin: the same clkA -> clkB crossing, now through a 2-FF
// synchronizer. `data_a` is sampled by `sync0` and re-sampled by `sync1`, both
// in the clkB domain, before any clkB logic consumes it. The first flop may go
// metastable; the second gives it a full clkB period to resolve.
//
// Oracle: the CDC pass must report NO finding (synchronizer present on every
// crossing).
module cdc_top (
    input  wire clkA,
    input  wire clkB,
    input  wire rst_n,
    input  wire d,
    output wire q
);
    // --- clkA domain: launch ---
    reg data_a;
    always @(posedge clkA or negedge rst_n)
        if (!rst_n) data_a <= 1'b0;
        else        data_a <= d;

    // --- clkB domain: 2-FF synchronizer ---
    reg sync0, sync1;
    always @(posedge clkB or negedge rst_n)
        if (!rst_n) {sync1, sync0} <= 2'b0;
        else        {sync1, sync0} <= {sync0, data_a};

    assign q = sync1;
endmodule
