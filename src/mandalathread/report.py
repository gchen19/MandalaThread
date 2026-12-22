"""Render a completed run into a self-contained Markdown report card (spec §4).

This module assembles surfaces MandalaThread already produces — the typed
:class:`~mandalathread.models.RunMetrics` (:mod:`mandalathread.ingest`), the outcome
classifier and fix-recipe table (:mod:`mandalathread.patterns`), the tile-fit gate
(:mod:`mandalathread.tiles`), and the flow's own KLayout layout PNG — into one
glanceable artifact: a verdict banner, a signoff scorecard, the layout image, a
metrics table, and *MandalaThread's read* (the classification + proposed recipes).

The card is deliberately Markdown so it renders inline on GitHub and in PR diffs
and drops straight into ``docs/demos/`` as portfolio. It is **deterministic**: no
wall-clock timestamp is emitted (any date shown is derived from the run id), so
the output snapshots cleanly under test.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from . import ingest
from .models import OutcomeClass, RunMetrics
from .patterns import classify, match_recipes
from .tiles import fits_tt_tile, tile_utilisation

if TYPE_CHECKING:  # avoid a runtime import cycle (flow lazy-imports this module)
    from .iterate import IterateResult
    from .verify import Coverage, TestFailure, VcdWindow

# Verdict banner per outcome: (emoji, headline).
_VERDICT = {
    OutcomeClass.CLEAN: ("✅", "CLEAN SIGNOFF"),
    OutcomeClass.PATTERN_KNOWN: ("◑", "ITERATING (fix known)"),
    OutcomeClass.NEEDS_JUDGMENT: ("◑", "NEEDS JUDGMENT"),
    OutcomeClass.FLOW_ERROR: ("❌", "FLOW ERROR"),
}

_PASS = {True: "✅ pass", False: "❌ fail", None: "▫️ n/a"}


# ---------------------------------------------------------------------------
# small formatting helpers (all None-safe and locale-free for stable snapshots)
# ---------------------------------------------------------------------------
def _dash(value: object) -> str:
    return "—" if value is None else str(value)


def _ns(value: Optional[float], *, signed: bool = False) -> str:
    if value is None:
        return "—"
    return f"{value:+.3f} ns" if signed else f"{value:.3f} ns"


def _um2(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:,.0f} µm²"


def _pct(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:.2f}%"


def _power(value_w: Optional[float]) -> str:
    """Adaptive power units: mW down to ~1 µW, then µW (avoids '0.000 mW')."""
    if value_w is None:
        return "—"
    if abs(value_w) >= 1e-3:
        return f"{value_w * 1e3:.3f} mW"
    return f"{value_w * 1e6:.3f} µW"


def _count(value: Optional[int]) -> str:
    return "—" if value is None else f"{value:,}"


def find_render(run_dir: str | Path) -> Optional[Path]:
    """Locate the flow's layout PNG: prefer ``final/render/``, else a render step."""
    run_dir = Path(run_dir)
    final = sorted((run_dir / "final" / "render").glob("*.png"))
    if final:
        return final[0]
    for step in sorted(run_dir.glob("*-klayout-render")):
        pngs = sorted(step.glob("*.png"))
        if pngs:
            return pngs[0]
    return None


def _run_id(run_dir: Path) -> str:
    return run_dir.name


def _cfg(rm: RunMetrics, key: str) -> Optional[object]:
    return rm.provenance.config_snapshot.get(key)


def _scorecard(rm: RunMetrics) -> str:
    s = rm.signoff
    die = rm.area.die_area_um2
    pdk = rm.provenance.pdk or "sky130A"
    fits = fits_tt_tile(die, pdk=pdk)
    budget = tile_utilisation(die, pdk=pdk)
    fit_word = {True: "✅ fits", False: "❌ exceeds", None: "▫️ n/a"}[fits]
    fit_detail = "—" if budget is None else f"{budget * 100:.1f}% of a 1×1 tile"
    rows = [
        ("DRC", _PASS[s.drc_pass], f"{_count(s.drc_violation_count)} violations"),
        ("LVS", _PASS[s.lvs_pass], f"{_count(s.lvs_error_count)} errors"),
        ("Antenna", _PASS[s.antenna_pass],
         f"{_count(rm.routing.antenna_violations)} violations"),
    ]
    if str(_cfg(rm, "DESIGN_NAME") or "").startswith("tt_um_"):
        rows.append(("Tile fit (1×1)", fit_word, fit_detail))
    out = ["| Check | Result | Detail |", "|---|---|---|"]
    out += [f"| {c} | {r} | {d} |" for c, r, d in rows]
    return "\n".join(out)


def _metrics_table(rm: RunMetrics) -> str:
    t, a, r, p = rm.timing, rm.area, rm.routing, rm.power
    rows = [
        ("Timing", "worst negative slack (WNS)", _ns(t.wns_ns, signed=True)),
        ("", "total negative slack (TNS)", _ns(t.tns_ns, signed=True)),
        ("", "setup / hold violations",
         f"{_count(t.setup_violations)} / {_count(t.hold_violations)}"),
        ("", "clock period", _ns(t.clock_period_ns)),
        ("Area", "die area", _um2(a.die_area_um2)),
        ("", "utilisation", _pct(a.utilization_pct)),
        ("", "instances", _count(a.instance_count)),
        ("Routing", "wirelength",
         "—" if r.wirelength_um is None else f"{r.wirelength_um:,.0f} µm"),
        ("Power", "total", _power(p.total_w)),
        ("", "leakage", _power(p.leakage_w)),
    ]
    out = ["| Group | Metric | Value |", "|---|---|---|"]
    out += [f"| {g} | {m} | {v} |" for g, m, v in rows]
    return "\n".join(out)


def _proposes(changes: dict) -> str:
    if not changes:
        return "—"
    return ", ".join(f"`{k}={v}`" for k, v in changes.items())


def _cdc_section(rm: RunMetrics) -> str:
    """Render CDC / reset-init lint findings (observability arc O-6).

    Silent (returns "") when there are none, so a single-clock, fully-reset run's
    card is unchanged — the additive hook never adds noise to a clean design.
    """
    findings = getattr(rm, "cdc", None)
    if not findings:
        return ""
    label = {"cdc": "CDC", "reset_init": "reset-init"}
    rows = ["| Class | Signal | Clocks | Synchronizer | Detail |",
            "|---|---|---|---|---|"]
    for f in findings:
        clocks = (
            f"{f.src_clock} → {f.dst_clock}"
            if f.kind == "cdc" else _dash(f.dst_clock)
        )
        sync = {True: "✅ present", False: "❌ missing", None: "—"}[f.synchronizer_present]
        rows.append(
            f"| {label.get(f.kind, f.kind)} | `{f.signal}` | {clocks} | {sync} "
            f"| {f.detail} |"
        )
    return "\n".join(["## CDC / reset-domain lint", "", *rows])


def _congestion_section(rm: RunMetrics) -> str:
    """Render congestion hotspots + clustered DRC violations (observability arc O-5).

    Two spatial-localization surfaces folded into one section so the report card
    gains a single additive block:

    * ranked routing-congestion hotspots from the GRT-0096 report
      (:attr:`Routing.hotspots`), and
    * signoff DRC violations clustered by ``(rule, region)``
      (:func:`mandalathread.spatial.cluster_violations` over
      :attr:`Signoff.violations`).

    Silent (returns "") when there is neither congestion overflow nor a
    clusterable DRC violation, so a clean run's card is unchanged — the hook
    never adds noise. Top 6 of each are shown.
    """
    from .spatial import cluster_violations

    hotspots = getattr(rm.routing, "hotspots", None) or []
    clusters = cluster_violations(rm.signoff.violations, kind="drc")
    if not hotspots and not clusters:
        return ""

    parts: list[str] = ["## Spatial localization"]
    if hotspots:
        parts += [
            "",
            "**Routing congestion (top hotspots):**",
            "",
            "| Layer | Overflow | Usage | Max H / V |",
            "|---|---|---|---|",
        ]
        for h in hotspots[:6]:
            parts.append(
                f"| `{h.region}` | {_count(h.overflow)} | {_pct(h.usage_pct)} "
                f"| {h.max_h} / {h.max_v} |"
            )
    if clusters:
        total = sum(c.count for c in clusters)
        parts += [
            "",
            f"**DRC clusters ({total} violations in {len(clusters)} rule/region "
            "group(s)):**",
            "",
            "| Rule | Region | Count | Source |",
            "|---|---|---|---|",
        ]
        for c in clusters[:6]:
            parts.append(
                f"| `{c.rule}` | {c.region} | {_count(c.count)} | {_dash(c.source)} |"
            )
    return "\n".join(parts)


def render_verify_section(
    failures: "list[TestFailure]",
    coverage: "Optional[Coverage]" = None,
    window: "Optional[VcdWindow]" = None,
) -> str:
    """Render functional-verify findings (observability arc O-2) as a card section.

    Three sub-parts, each silent when empty so a clean pass adds no noise:
    a localized-failure table (cycle/time + signal + expected/got), the waveform
    slice around the first failure as a fenced text table, and a coverage line
    that **names the missing bins**. Returns "" when there is nothing to show —
    the additive hook never alters a clean, full-coverage run's card.
    """
    from .verify import format_coverage  # local import: avoids a load-time cycle

    parts: list[str] = []
    if failures:
        rows = ["| Test | When | Signal | Expected | Got |", "|---|---|---|---|---|"]
        for f in failures:
            when = (
                f"cycle {f.cycle}" if f.cycle is not None
                else (f"t={f.time}{f.time_unit or ''}" if f.time is not None else "—")
            )
            rows.append(
                f"| `{f.test or '—'}` | {when} | `{f.signal or '—'}` | "
                f"{_dash(f.expected)} | {_dash(f.got)} |"
            )
        parts += ["### Functional failures", "", *rows, ""]
    if window is not None and window.times:
        unit = f" ({window.timescale})" if window.timescale else ""
        parts += [
            f"### Waveform around failure{unit}",
            "",
            "```",
            window.to_text(),
            "```",
            "",
        ]
    if coverage is not None and coverage.points_total:
        parts += ["### Functional coverage", "", format_coverage(coverage), ""]
    if not parts:
        return ""
    return "\n".join(["## Functional verification", "", *parts]).rstrip()


def _lint_section(rm: RunMetrics) -> str:
    """Render structured synth/lint warnings (observability arc O-1).

    Silent (returns "") when there are none, so a lint-clean run's card is
    unchanged. Escalating classes (inferred latch / undriven / multiply-driven
    net) are flagged ⚠ — they're functional bugs no physical metric reveals.
    """
    warnings = getattr(rm, "lint", None)
    if not warnings:
        return ""
    from .lintwarn import ESCALATING_RULES

    rows = ["| Severity | Rule | Location (file:line:signal) | Message |",
            "|---|---|---|---|"]
    for w in warnings:
        flag = "⚠ " if w.rule in ESCALATING_RULES else ""
        rows.append(
            f"| {flag}{w.severity} | `{w.rule}` | `{w.location}` | {w.message} |"
        )
    return "\n".join(["## Synth / lint warnings", "", *rows])


_TIMING_TOP_N = 5  # failing paths to show on the card (worst-first)


def _timing_section(rm: RunMetrics) -> str:
    """Render the top-N failing timing paths (observability arc O-4).

    Silent (returns "") when timing met / no STA report was ingested, so a clean
    run's card is unchanged — the additive hook never adds noise to a clean design.
    """
    paths = getattr(rm.timing, "failing_paths", None)
    if not paths:
        return ""
    rows = ["| # | Startpoint | Endpoint | Slack | Kind | Worst-path cells |",
            "|---|---|---|---|---|---|"]
    for i, p in enumerate(paths[:_TIMING_TOP_N], start=1):
        cells = ", ".join(f"`{c}`" for c in p.stages) if p.stages else "—"
        rows.append(
            f"| {i} | `{p.startpoint}` | `{p.endpoint}` | {_ns(p.slack_ns, signed=True)} "
            f"| {p.path_type} | {cells} |"
        )
    extra = len(paths) - _TIMING_TOP_N
    title = "## Failing timing paths"
    note = f"\n\n_…and {extra} more failing path(s)._" if extra > 0 else ""
    return "\n".join([title, "", *rows]) + note


def _read_section(rm: RunMetrics) -> str:
    outcome = classify(rm)
    recipes = match_recipes(rm)
    blurb = {
        OutcomeClass.CLEAN: "signoff clean and timing met; run accepted.",
        OutcomeClass.PATTERN_KNOWN: "a seeded fix-recipe matches — auto-applicable.",
        OutcomeClass.NEEDS_JUDGMENT: "ambiguous; escalated to the judgment layer.",
        OutcomeClass.FLOW_ERROR: "the flow did not complete.",
    }[outcome]
    lines = [f"**Outcome:** `{outcome.value}` — {blurb}", ""]
    if not recipes:
        lines.append("_No known fix applies._")
        return "\n".join(lines)
    lines += ["| Recipe | Action | Proposes | Rationale |", "|---|---|---|---|"]
    for r in recipes:
        action = "auto" if r.auto else "escalate"
        lines.append(
            f"| `{r.name}` | {action} | {_proposes(r.changes)} | {r.title} {r.why} |"
        )
    return "\n".join(lines)


def render_card(
    rm: RunMetrics, run_dir: str | Path, render_rel: Optional[str], title: str
) -> str:
    """Build the Markdown report card for an ingested run."""
    run_dir = Path(run_dir)
    emoji, headline = _VERDICT[classify(rm)]
    prov = rm.provenance
    die, util = rm.area.die_area_um2, rm.area.utilization_pct

    if render_rel is not None:
        caption = f"*{title} — die {_um2(die)}, {_pct(util)} utilisation*"
        layout = f"![{title} layout]({render_rel})\n\n{caption}"
    else:
        layout = "_No layout render found for this run._"

    cfg_bits = []
    for key in ("CLOCK_PERIOD", "FP_CORE_UTIL"):
        val = _cfg(rm, key)
        if val is not None:
            cfg_bits.append(f"`{key}={val}`")
    cfg_line = ", ".join(cfg_bits) if cfg_bits else "—"

    timing_section = _timing_section(rm)
    timing_block = ["", timing_section] if timing_section else []
    cdc_section = _cdc_section(rm)
    cdc_block = ["", cdc_section] if cdc_section else []

    congestion_section = _congestion_section(rm)
    congestion_block = ["", congestion_section] if congestion_section else []
    lint_section = _lint_section(rm)
    lint_block = ["", lint_section] if lint_section else []

    return "\n".join(
        [
            f"# {emoji} {headline} — {title}",
            "",
            f"`{_run_id(run_dir)}` · {_dash(prov.pdk)} · "
            f"LibreLane {_dash(prov.librelane_version)}",
            "",
            "## Signoff scorecard",
            "",
            _scorecard(rm),
            "",
            "## Layout",
            "",
            layout,
            "",
            "## Metrics",
            "",
            _metrics_table(rm),
            *timing_block,
            *cdc_block,
            *congestion_block,
            *lint_block,
            "",
            "## MandalaThread's read",
            "",
            _read_section(rm),
            "",
            "## Provenance",
            "",
            f"- **PDK:** {_dash(prov.pdk)} · **flow:** {_dash(prov.flow)} · "
            f"**LibreLane:** {_dash(prov.librelane_version)}",
            f"- **Config:** {cfg_line}",
            f"- **Steps ran:** {len(prov.per_step_status)}",
            "- **Raw metrics:** `final/metrics.json`",
            "",
            "---",
            "*Generated by `mandalathread report` — assembled from the run's structured "
            "surfaces (no re-run).*",
            "",
        ]
    )


def report_card_markdown(
    run_dir: str | Path, *, latest: bool = False, title: Optional[str] = None
) -> str:
    """Render a run's report card to a Markdown string (no file written).

    The in-memory form of :func:`write_report`'s in-place branch — the layout
    image is referenced run-relative. Used to expose the card as an MCP resource
    (roadmap P4c) without touching disk.
    """
    run_dir = ingest.find_latest_run(run_dir) if latest else Path(run_dir)
    rm = ingest.ingest_run(run_dir)
    render = find_render(run_dir)
    render_rel = None if render is None else render.relative_to(run_dir).as_posix()
    return render_card(rm, run_dir, render_rel, title or run_dir.name)


def write_report(
    run_dir: str | Path,
    *,
    out_dir: Optional[str | Path] = None,
    latest: bool = False,
    title: Optional[str] = None,
    librelane_version: Optional[str] = None,
    metrics: Optional[RunMetrics] = None,
) -> Path:
    """Ingest ``run_dir`` and write a Markdown report card; return its path.

    Without ``out_dir`` the card is written to ``<run_dir>/report.md`` and the
    layout render is referenced in place. With ``out_dir`` a *self-contained*
    bundle is written (``report.md`` + a copied ``render.png``) so it can be
    committed or moved freely (e.g. into ``docs/demos/``).

    Pass ``metrics`` to reuse an already-ingested :class:`RunMetrics` (e.g. the
    flow runner does this to avoid re-reading ``metrics.json``).
    """
    run_dir = ingest.find_latest_run(run_dir) if latest else Path(run_dir)
    rm = metrics if metrics is not None else ingest.ingest_run(
        run_dir, librelane_version=librelane_version
    )
    title = title or run_dir.name
    render = find_render(run_dir)

    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        render_rel: Optional[str] = None
        if render is not None:
            shutil.copyfile(render, out_dir / "render.png")
            render_rel = "render.png"
        target = out_dir / "report.md"
    else:
        target = run_dir / "report.md"
        render_rel = (
            None if render is None
            else render.relative_to(run_dir).as_posix()
        )

    target.write_text(render_card(rm, run_dir, render_rel, title))
    return target


# ---------------------------------------------------------------------------
# Trajectory card: render an iterate-loop run (the convergence story) as one
# card. Pairs with the per-run cards above — this is the index, those are the
# detail. Takes the IterateResult duck-typed to avoid a runtime import cycle.
# ---------------------------------------------------------------------------
_ITER_STATE = {
    OutcomeClass.CLEAN: "✅ clean",
    OutcomeClass.PATTERN_KNOWN: "◑ fixable",
    OutcomeClass.NEEDS_JUDGMENT: "◑ judgment",
    OutcomeClass.FLOW_ERROR: "❌ error",
}


def _rel(path_str: str, base_dir: Optional[Path]) -> str:
    if base_dir is None:
        return path_str
    try:
        return Path(path_str).relative_to(base_dir).as_posix()
    except ValueError:
        return path_str


def _traj_verdict(result: "IterateResult") -> tuple[str, str]:
    n = len(result.iterations)
    if result.converged:
        return ("✅", f"CONVERGED in {n} iteration{'s' if n != 1 else ''}")
    fo = result.final_outcome
    if fo is OutcomeClass.NEEDS_JUDGMENT:
        return ("◑", "ESCALATED — needs judgment")
    if fo is OutcomeClass.FLOW_ERROR:
        return ("❌", "FLOW ERROR")
    return ("◑", f"BUDGET EXHAUSTED after {n} iterations")


def _metric_trend(first: dict, last: dict) -> str:
    """One-line headline of what improved (prefer WNS, else DRC, else util)."""
    a, b = first.get("wns_ns"), last.get("wns_ns")
    if a is not None and b is not None and a != b:
        return f"WNS {a:+.3f} → {b:+.3f} ns"
    a, b = first.get("drc"), last.get("drc")
    if a is not None and b is not None and a != b:
        return f"DRC {a} → {b}"
    a, b = first.get("utilization_pct"), last.get("utilization_pct")
    if a is not None and b is not None and a != b:
        return f"utilisation {a:.1f}% → {b:.1f}%"
    return ""


def _trajectory_table(result: "IterateResult") -> str:
    out = [
        "| Iter | State | WNS (ns) | setup viol | DRC | util % | Decision |",
        "|---|---|---|---|---|---|---|",
    ]
    for it in result.iterations:
        s = it.metrics_summary
        state = _ITER_STATE.get(it.outcome, it.outcome.value)
        out.append(
            f"| {it.index + 1} | {state} | {_ns(s.get('wns_ns'), signed=True)} | "
            f"{_count(s.get('setup_violations'))} | {_count(s.get('drc'))} | "
            f"{_pct(s.get('utilization_pct'))} | `{it.decision}` |"
        )
    return "\n".join(out)


_CONFIDENCE_MARK = {"high": "●●●", "medium": "●●○", "low": "●○○"}


def _decisions_section(result: "IterateResult") -> str:
    """Render the per-iteration decision trail (observability arc O-8).

    Each iteration becomes one auditable line carrying the chosen recipe, a
    coarse confidence, the regression-guard outcome, and (for a config-mutating
    fix) the change it applied. The guard outcome is surfaced explicitly so the
    **revert** case NAMES the regressed metric on the card — a trail that omits
    the revert fails the O-8 falsifiability twin. Distilled via
    :func:`mandalathread.history.decision_from_iteration` so the card and
    ``mandalathread why`` share exactly one decision model.
    """
    from .history import decision_from_iteration

    lines: list[str] = []
    for it in result.iterations:
        d = decision_from_iteration(it)
        n = d.index + 1
        conf = _CONFIDENCE_MARK.get(d.confidence, d.confidence)
        head = f"- **Iteration {n} — `{d.recipe}`** _(confidence {conf})_"
        body = f" {d.rationale}".rstrip() if d.rationale else ""
        applied = (
            f" _Applied:_ {_proposes(d.alternatives)}" if d.alternatives else ""
        )
        guard = "" if d.guard_result == "ok" else f" ⟲ **guard:** {d.guard_result}"
        lines.append(head + body + applied + guard)
    return "\n".join(lines) if lines else "_No config changes were needed._"


def _runtime_section(result: "IterateResult") -> str:
    """Render the slowest steps of the final run (observability arc O-8).

    Uses the final run's :class:`~mandalathread.models.Provenance` per-step timing
    (parsed from each step's ``process_stats.json``). Silent (returns "") when no
    per-step timing was ingested — a constructed/fixture-less run's card is
    unchanged. A pathologically slow step is often a bad-config symptom no PPA
    metric reveals, so the slowest step is named first.
    """
    final = getattr(result, "final_run", None)
    metrics = getattr(final, "metrics", None) if final is not None else None
    prov = getattr(metrics, "provenance", None) if metrics is not None else None
    if prov is None or not getattr(prov, "per_step_runtime", None):
        return ""
    slowest = prov.slowest_steps[:_TIMING_TOP_N]
    peaks = {s: m for s, m in prov.per_step_peak_mem.items()}
    total = prov.total_runtime_s
    rows = ["| Step | Runtime | Peak RSS |", "|---|---|---|"]
    for step, secs in slowest:
        mem = peaks.get(step)
        mem_s = "—" if mem is None else f"{mem:,.0f} MiB"
        rows.append(f"| `{step}` | {secs:.3f} s | {mem_s} |")
    head = "## Slowest steps (final run)"
    note = (
        f"\n\n_Total wall-time across {len(prov.per_step_runtime)} timed step(s): "
        f"{total:.3f} s._"
        if total is not None else ""
    )
    return "\n".join([head, "", *rows]) + note


def _verdict_line(result: "IterateResult") -> str:
    n = len(result.iterations)
    if result.converged:
        return f"✅ Converged to clean signoff at iteration {n}."
    fo = result.final_outcome
    if fo is OutcomeClass.NEEDS_JUDGMENT:
        reason = result.iterations[-1].rationale if result.iterations else ""
        return f"◑ Escalated to the judgment layer. {reason}".rstrip()
    if fo is OutcomeClass.FLOW_ERROR:
        return "❌ The flow did not complete; see the run's `log_tail`."
    return f"◑ Budget exhausted after {n} iterations without converging."


def _detail_links(result: "IterateResult", base_dir: Optional[Path]) -> str:
    links = [
        f"- Iteration {it.index + 1}: [report card]({_rel(it.report_path, base_dir)})"
        for it in result.iterations
        if it.report_path
    ]
    return "\n".join(links)


def render_trajectory(
    result: "IterateResult",
    title: str,
    *,
    note: Optional[str] = None,
    base_dir: Optional[Path] = None,
) -> str:
    """Render an :class:`~mandalathread.iterate.IterateResult` as a convergence card."""
    emoji, headline = _traj_verdict(result)
    first = result.iterations[0].metrics_summary if result.iterations else {}
    last = result.iterations[-1].metrics_summary if result.iterations else {}
    trend = _metric_trend(first, last)

    parts = [f"# {emoji} {headline} — {title}", ""]
    if note:
        parts += [f"*{note}*", ""]
    parts += [
        f"{len(result.iterations)} iteration(s)" + (f" · {trend}" if trend else ""),
        "",
        "## Trajectory",
        "",
        _trajectory_table(result),
        "",
        "## Decisions",
        "",
        _decisions_section(result),
        "",
    ]
    runtime_section = _runtime_section(result)
    if runtime_section:
        parts += [runtime_section, ""]
    parts += [
        "## Verdict",
        "",
        _verdict_line(result),
        "",
    ]
    detail = _detail_links(result, base_dir)
    if detail:
        parts += ["## Per-iteration detail", "", detail, ""]
    parts += [
        "---",
        "*Generated by `mandalathread report` from the iterate-loop history.*",
        "",
    ]
    return "\n".join(parts)


def write_trajectory(
    result: "IterateResult",
    out_path: str | Path,
    *,
    title: Optional[str] = None,
    note: Optional[str] = None,
) -> Path:
    """Write a trajectory card to ``out_path``; return it. Links are relativised."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        render_trajectory(
            result, title or out_path.stem, note=note, base_dir=out_path.parent
        )
    )
    return out_path
