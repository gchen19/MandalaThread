"""Render a completed run into a self-contained Markdown report card (spec §4).

This module assembles surfaces TapeWright already produces — the typed
:class:`~tapewright.models.RunMetrics` (:mod:`tapewright.ingest`), the outcome
classifier and fix-recipe table (:mod:`tapewright.patterns`), the tile-fit gate
(:mod:`tapewright.tiles`), and the flow's own KLayout layout PNG — into one
glanceable artifact: a verdict banner, a signoff scorecard, the layout image, a
metrics table, and *TapeWright's read* (the classification + proposed recipes).

The card is deliberately Markdown so it renders inline on GitHub and in PR diffs
and drops straight into ``docs/demos/`` as portfolio. It is **deterministic**: no
wall-clock timestamp is emitted (any date shown is derived from the run id), so
the output snapshots cleanly under test.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from . import ingest
from .models import OutcomeClass, RunMetrics
from .patterns import classify, match_recipes
from .tiles import fits_tt_tile, tile_utilisation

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
    fits = fits_tt_tile(die)
    budget = tile_utilisation(die)
    fit_word = {True: "✅ fits", False: "❌ exceeds", None: "▫️ n/a"}[fits]
    fit_detail = "—" if budget is None else f"{budget * 100:.1f}% of a 1×1 tile"
    rows = [
        ("DRC", _PASS[s.drc_pass], f"{_count(s.drc_violation_count)} violations"),
        ("LVS", _PASS[s.lvs_pass], f"{_count(s.lvs_error_count)} errors"),
        ("Antenna", _PASS[s.antenna_pass],
         f"{_count(rm.routing.antenna_violations)} violations"),
        ("Tile fit (1×1)", fit_word, fit_detail),
    ]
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
        lines.append("_No fix-recipes triggered._")
        return "\n".join(lines)
    lines += ["| Recipe | Action | Proposes | Rationale |", "|---|---|---|---|"]
    for r in recipes:
        action = "auto" if r.auto else "escalate"
        lines.append(
            f"| `{r.name}` | {action} | {_proposes(r.propose(rm))} | {r.rationale} |"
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
            "",
            "## TapeWright's read",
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
            "*Generated by `tapewright report` — assembled from the run's structured "
            "surfaces (no re-run).*",
            "",
        ]
    )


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
