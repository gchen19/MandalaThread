# Example diagrams

All of these come from designs in this repository.

| File | Command |
|---|---|
| [rv32_core.svg](rv32_core.svg) | `mandalathread inspect designs/rv32_core --format svg -o rv32_core.svg` |
| [rv32_core.html](rv32_core.html) | `mandalathread inspect designs/rv32_core --format html -o rv32_core.html` |
| [serv_riscv_4ns_path.html](serv_riscv_4ns_path.html) | `mandalathread path <run> --format html -o serv_riscv_4ns_path.html` |

GitHub shows the source of an HTML file. Download it and open it in a browser.

The timing path is from a LibreLane 3.0.4 run of `designs/serv_riscv` on sky130A with a 4 ns
clock, which is too fast for it. That run is not in the repository.

## rv32_core

![Block diagram of rv32_soc](rv32_core.svg)

## serv_riscv

`mandalathread inspect designs/serv_riscv --format mermaid`

```mermaid
flowchart LR
  accTitle: Block diagram of tt_um_serv
  accDescr: Block diagram of tt_um_serv, 1 block, 1 memory, 3 groups of loose logic, 2 port groups, 7 connections. Widest, uo_out, dbus_ack _1 to cpu, 75 wires, ibus_rdt to cpu, 32 wires, rom to ibus_rdt, 32 wires.
  n0["cpu<br/>serv_rf_top<br/>185 register bits<br/>1152 memory bits<br/>clock clk<br/>reset rst"]
  n1[("rom<br/>256 memory bits")]
  n2["ibus_ack<br/>3 cells<br/>1 register bit<br/>clock clk<br/>reset rst_n"]
  n3["uo_out, dbus_ack +1<br/>10 cells<br/>41 register bits<br/>clock clk<br/>reset rst_n"]
  n4["ibus_rdt<br/>1 cell<br/>32 register bits<br/>clock clk"]
  n5(["ui_in #91;8#93;"])
  n6(["uo_out #91;8#93;"])
  n3 <-->|"to cpu#58; dbus_* #91;33#93;<br/>to uo_out, dbus_ack +1#58; dbus_* #91;42#93;"| n0
  n4 -->|"ibus_rdt #91;32#93;"| n0
  n1 -->|"#91;32#93;"| n4
  n3 --> n6
  n5 --> n3
  n0 -->|"ibus_adr #91;3#93;"| n1
  n2 <-->|"to cpu#58; ibus_ack<br/>to ibus_ack#58; ibus_cyc"| n0
  classDef loose stroke-dasharray:5 3
  class n2,n3,n4 loose
```
