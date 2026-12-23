# Security Policy

MandalaThread reads the output of LibreLane runs, in CI jobs too, and can run LibreLane. What
matters for security is how it reads untrusted files, what the CI action prints, and what the
MCP server may do on a host.

## Supported versions

The project is pre-1.0. Only the latest `main` receives security fixes. Pin the toolchain/PDK
(nix-eda + ciel) as described in [`RELEASING.md`](RELEASING.md) for reproducible,
auditable builds.

## Reporting a vulnerability

**Please do not open a public issue for security vulnerabilities.**

Report privately to **george@gctechnologyconsulting.com** with:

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
- **MCP server.** `mandalathread-mcp` speaks stdio only. It reads run and design
  directories, and `start_harden` and `start_iterate` run the local LibreLane on a config you
  name. A LibreLane config and its Tcl hooks are code, so treat hardening a design as running
  it. Every path argument except `pdk_root` must resolve inside `MANDALATHREAD_ROOT` (default: the directory
  the server started in); `/` and the home directory are refused as the root. This guards
  against a confused agent. It is not a sandbox: a config inside the root can name Verilog
  files outside it, a run directory can contain links that lead out, and the PDK is read from
  wherever it is installed.
- **Looking at a design.** `inspect`, `lint`, `cdc`, `lec` and the MCP tools that draw a design
  run your Yosys on its Verilog, with calls into C functions (DPI) switched off. Yosys is not
  a sandbox either: look at a design from someone you do not trust in a container.
- **OpenROAD handoff.** The script from `handoff` loads the run's SDC file, which OpenROAD
  executes as Tcl. Do not load a run from someone you do not trust.
- **CI action.** `action.yml` runs on logs and project files that a pull request can control.
  It uses the standard library only, needs no token, refuses links that lead out of the
  project and everything under `.git`, and escapes what it quotes. Its `headline` and `first-fix` outputs still quote
  logs: pass them to a script through `env:`, never as `${{ }}` inside `run:`. A way to make
  it issue workflow commands or leak a file is in scope.
- **Out of scope.** Vulnerabilities in the underlying engines (Yosys, OpenROAD,
  Magic, KLayout, Netgen), in LibreLane itself, or in the PDKs should be reported
  upstream to those projects. We will help route a report if you're unsure.
