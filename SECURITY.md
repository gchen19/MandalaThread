# Security Policy

MandalaThread is an agent/MCP harness that orchestrates the open digital ASIC flow.
It shells out to the LibreLane toolchain and exposes an MCP tool surface, so the
security-relevant surface is mostly: how it invokes the flow, how it parses
untrusted report files, and what the MCP server is allowed to do on a host.

## Supported versions

The project is pre-1.0 (current version `0.2.0`). Only the latest `main` and the
most recent tagged release receive security fixes. Pin the toolchain/PDK
(nix-eda + ciel) as described in [`RELEASING.md`](RELEASING.md) for reproducible,
auditable builds.

## Reporting a vulnerability

**Please do not open a public issue for security vulnerabilities.**

Report privately to **4622700+gchen19@users.noreply.github.com** with:

- a description of the issue and its impact,
- steps to reproduce (a minimal config/design or MCP call sequence if relevant),
- the MandalaThread version/commit, and the LibreLane/PDK versions in use.

We will acknowledge receipt within a few business days, work with you on a fix and
a coordinated disclosure timeline, and credit you in the changelog unless you
prefer to remain anonymous. If you use GitHub, you may also use **private
vulnerability reporting** ("Report a vulnerability" under the repository's
Security tab) instead of email.

## Scope notes

- **Untrusted inputs.** The harness ingests LibreLane `metrics.json` /
  `resolved.json` and cocotb JUnit `results.xml`. Treat reports from untrusted
  runs as untrusted input; parsing-related issues are in scope.
- **MCP server.** `mandalathread-mcp` speaks stdio only. It can run the local
  toolchain on a config you name (`harden`, `iterate_flow`, `optimize_flow`),
  run `verify_cmd` as a shell command, and read run directories. Treat it as
  running code you chose. Two guard rails apply to a served call, aimed at a
  confused or misdirected agent rather than an attacker:
  - every path argument (`run_dir`, `config`, `out_dir`, `results_xml`, …) and
    every `mandalathread://` resource path must resolve inside the workspace root,
    `MANDALATHREAD_ROOT` (default: the directory the server started in;
    `MANDALATHREAD_ROOT=*` turns this off). Toolchain locations (`librelane_repo`,
    `pdk_root`) are not checked;
  - `tt_gate_trigger` dispatches only to repos listed in
    `MANDALATHREAD_GATE_REPOS` (comma-separated `owner/name`), so an agent cannot
    start workflows on other repos your `gh` token reaches. With no list it
    dispatches nowhere.
  Neither is a sandbox. Issues that let an MCP client exceed its intended
  authority are in scope.
- **Out of scope.** Vulnerabilities in the underlying engines (Yosys, OpenROAD,
  Magic, KLayout, Netgen), in LibreLane itself, or in the PDKs should be reported
  upstream to those projects. We will help route a report if you're unsure.
