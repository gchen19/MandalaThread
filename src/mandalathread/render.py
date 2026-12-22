"""Write a ``Diagram`` as Mermaid or DOT text, and a whole design as one HTML page.

Names in a design can hold any character (Verilog's escaped names), and a run may come
from someone else. Nothing from a design is written without escaping for its format.
The page needs no network and no script: with JavaScript off it only loses the
highlighting of a block's connections.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional, Sequence

from .netlist_source import RTL
from .render_path import die_svg, path_rows, path_svg, where
from .render_svg import STYLE, escape, matrix_note, picture, printable
from .views_diagram import Diagram, Shape, shorten, trimmed

__all__ = ["dot", "mermaid", "page", "path_page", "path_text", "terminal"]

# --- Mermaid ------------------------------------------------------------------------------

_MERMAID_SAFE = re.compile(r"[A-Za-z0-9 _.,+*/()=-]")


def _mm(text: str) -> str:
    """Mermaid reads ``#91;`` as a character code inside a quoted label. Everything that
    could be syntax, Markdown or HTML goes that way."""
    out = "".join(c if _MERMAID_SAFE.match(c) else f"#{ord(c)};" for c in text)
    # A label that starts like a list item is read as Markdown.
    return re.sub(r"^([-*+]|\d+\.)(?= )", lambda m: "".join(f"#{ord(c)};" for c in m[0]), out)


def _badges(s: Shape) -> list[str]:
    out = []
    for word, names in (("clock", s.clocks), ("reset", s.resets)):
        if names:
            more = f" +{len(names) - 2}" if len(names) > 2 else ""
            out.append(f"{word} {', '.join(names[:2])}{more}")
    return out


_MERMAID_SHAPE = {"port": ('(["', '"])'), "memory": ('[("', '")]'), "macro": ('[["', '"]]')}


def mermaid(d: Diagram) -> tuple[str, list[str]]:
    """Mermaid text that GitHub renders, and the notes that belong under it."""
    if d.too_big:
        d = trimmed(d)
    num = {s.id: f"n{i}" for i, s in enumerate(d.shapes)}
    out = ["flowchart LR"]
    # These two lines are plain text up to the end of the line and know no escapes.
    out.append("  accTitle: " + re.sub(r"[^\w .,()-]", "_", f"Block diagram of {d.title}"))
    out.append("  accDescr: " + re.sub(r"[^\w .,()-]", "_", d.describe().replace(":", ",")
                                       .replace(";", ",")))
    names = {s.id: s.title for s in d.shapes}
    for s in d.shapes:
        a, b = _MERMAID_SHAPE.get(s.kind, ('["', '"]'))
        label = "<br/>".join(_mm(x) for x in [s.title, *s.lines, *_badges(s)])
        out.append(f"  {num[s.id]}{a}{label}{b}")
    for e in d.edges:
        both = bool(e.ab and e.ba)
        x, y, label = e.a, e.b, e.ab_text
        if both:
            # Mermaid chooses which box is on the left, so an arrow sign could mislead.
            parts = [f"to {shorten(names[end], 20)}: {t}"
                     for end, t in ((e.b, e.ab_text), (e.a, e.ba_text)) if t]
            text = "<br/>".join(map(_mm, parts))
        else:
            if not e.ab:
                x, y, label = e.b, e.a, e.ba_text
            text = _mm(label)
        arrow = {(False, False): "-->", (True, False): "<-->", (False, True): "-.->",
                 (True, True): "<-.->"}[both, e.control]
        out.append(f"  {num[x]} {arrow}" + (f'|"{text}"|' if text else "") + f" {num[y]}")
    loose = [num[s.id] for s in d.shapes if s.kind in ("logic", "outside")]
    if loose:
        out.append("  classDef loose stroke-dasharray:5 3")
        out.append(f"  class {','.join(loose)} loose")
    return "\n".join(out) + "\n", d.notes


# --- DOT ----------------------------------------------------------------------------------


def _dq(text: str) -> str:
    """A DOT string. A backslash would start one of DOT's own escapes."""
    return '"' + printable(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def dot(d: Diagram) -> tuple[str, list[str]]:
    """Graphviz text and its notes."""
    if d.too_big:
        d = trimmed(d)
    num = {s.id: f"n{i}" for i, s in enumerate(d.shapes)}
    shape = {"port": "cds", "memory": "cylinder", "macro": "box3d"}
    out = [f"digraph {_dq(d.title)} {{", "  rankdir=LR;",
           '  node [shape=box, fontname="monospace"];', '  edge [fontname="monospace"];']
    for s in d.shapes:
        # Joined after quoting: the \n between the lines is DOT's, not the design's.
        label = "\\n".join(_dq(x)[1:-1] for x in [s.title, *s.lines, *_badges(s)])
        extra = f", shape={shape[s.kind]}" if s.kind in shape else ""
        if s.kind in ("logic", "outside"):
            extra += ", style=dashed"
        out.append(f'  {num[s.id]} [label="{label}"{extra}];')
    for e in d.edges:
        style = ", style=dashed" if e.control else ""
        for x, y, nets, label in ((e.a, e.b, e.ab, e.ab_text), (e.b, e.a, e.ba, e.ba_text)):
            if nets:
                out.append(f"  {num[x]} -> {num[y]} [label={_dq(label)}{style}];")
    return "\n".join([*out, "}"]) + "\n", d.notes


# --- HTML ---------------------------------------------------------------------------------

_PAGE_STYLE = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1a2230;--dim:#4d596b;--line:#cfd6e1;--soft:#f3f5f9;
--link:#17477c;--bad:#b3261e;--warn:#fdf3df}
@media (prefers-color-scheme:dark){:root{--bg:#14181f;--fg:#e8ecf3;--dim:#aab4c3;--line:#3a4354;
--soft:#1c222c;--link:#b5d6f8;--bad:#ff8a80;--warn:#35290f}}
*{box-sizing:border-box}
body{margin:0 auto;max-width:1240px;padding:24px 20px 60px;background:var(--bg);color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
h1{font-size:1.6rem;margin:0 0 4px}h2{font-size:1.25rem;margin:40px 0 8px}
h3{font-size:1.05rem;margin:28px 0 6px}h1,h2,h3{overflow-wrap:anywhere}
p,ul{margin:8px 0;max-width:80ch}.dim{color:var(--dim)}a{color:var(--link)}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"DejaVu Sans Mono",monospace;
font-size:.9em}
nav a{margin-right:16px;white-space:nowrap}
.note{background:var(--warn);padding:10px 14px;border-radius:6px;max-width:none}
.bad{color:var(--bad);font-weight:600}
.fig{overflow:auto;border:1px solid var(--line);border-radius:6px;max-height:85vh;margin:10px 0}
.fig svg{display:block}
#fit:checked~main .fig svg{width:100%;height:auto}
:focus-visible{outline:3px solid var(--link);outline-offset:2px}
.scroll{overflow-x:auto}table{border-collapse:collapse;margin:10px 0;font-size:.92rem}
th,td{text-align:left;vertical-align:top;padding:5px 14px 5px 0;border-bottom:1px solid var(--line)}
td{overflow-wrap:break-word;max-width:40em}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
caption{text-align:left;color:var(--dim);padding-bottom:4px}
summary{cursor:pointer;color:var(--link);padding:4px 0}
.dimmed{opacity:.18}
@media print{.fig{max-height:none;overflow:visible}.fig svg{max-width:100%;height:auto}}
"""

# Optional. Pointing at or tabbing to a block fades what is not connected to it.
_SCRIPT = """
document.querySelectorAll('.fig svg').forEach(function(svg){
 var nodes=svg.querySelectorAll('.mt-node'),edges=svg.querySelectorAll('.mt-edge');
 function show(id){var near={};near[id]=1;
  edges.forEach(function(e){var a=e.dataset.a,b=e.dataset.b,on=id===null||a===id||b===id;
   if(on){near[a]=near[b]=1}e.classList.toggle('dimmed',!on)});
  nodes.forEach(function(n){n.classList.toggle('dimmed',id!==null&&!near[n.dataset.n])})}
 nodes.forEach(function(n){
  ['mouseenter','focusin'].forEach(function(t){n.addEventListener(t,function(){show(n.dataset.n)})});
  ['mouseleave','focusout'].forEach(function(t){n.addEventListener(t,function(){show(null)})})})
});
"""


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]], caption: str = "",
           numbers: Sequence[int] = ()) -> str:
    def cell(tag: str, i: int, v: Any) -> str:
        cls = ' class="n"' if i in numbers else ""
        scope = ' scope="col"' if tag == "th" else ""
        return f"<{tag}{scope}{cls}>{escape(str(v))}</{tag}>"

    body = "".join("<tr>" + "".join(cell("td", i, v) for i, v in enumerate(r)) + "</tr>"
                   for r in rows)
    cap = f"<caption>{escape(caption)}</caption>" if caption else ""
    return (f'<div class="scroll"><table>{cap}<thead><tr>'
            + "".join(cell("th", i, h) for i, h in enumerate(head))
            + f"</tr></thead><tbody>{body}</tbody></table></div>")


def _figure(svg: str, label: str) -> str:
    # tabindex lets the keyboard scroll a picture that is wider than the window.
    return (f'<div class="fig" tabindex="0" role="region" aria-label="{escape(label, True)}">'
            f"{svg}</div>")


def _notes(notes: Iterable[str]) -> str:
    items = "".join(f"<li>{escape(n)}</li>" for n in notes)
    return f'<ul class="dim">{items}</ul>' if items else ""


def _html(title: str, body: str) -> str:
    return ("<!DOCTYPE html>\n"
            '<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            "style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
            f"<title>{escape(title)}</title><style>{_PAGE_STYLE}{STYLE}</style></head><body>"
            f"{body}<script>{_SCRIPT}</script></body></html>\n")


_FIT = ('<input type="checkbox" id="fit"> <label for="fit">Fit pictures to the window '
        "width</label>")

MAX_NETS = 12
MAX_ROWS = 400


def connection_rows(d: Diagram) -> tuple[list[tuple[str, str, int, str]], str]:
    """Every connection as (from, to, wires, nets), and a caption if rows are cut."""
    names = {s.id: s.title for s in d.shapes}
    rows = []
    for e in d.edges:
        for a, b, nets in ((e.a, e.b, e.ab), (e.b, e.a, e.ba)):
            if nets:
                known = [f"{k} [{v}]" if v > 1 else k for k, v in nets.items() if k]
                more = f", +{len(known) - MAX_NETS} more" if len(known) > MAX_NETS else ""
                rows.append((names[a], names[b], sum(nets.values()),
                             ", ".join(known[:MAX_NETS]) + more))
    rows.sort(key=lambda r: (r[0], r[1]))
    cut = (f"The first {MAX_ROWS} of {len(rows)} connections."
           if len(rows) > MAX_ROWS else "")
    return rows[:MAX_ROWS], cut


def _diagram(d: Diagram, ident: str, links: dict[str, str]) -> str:
    notes = list(d.notes)
    if d.too_big:
        notes.insert(0, matrix_note(d))
    svg = picture(d, ident, lambda key: f"#{links[key]}" if key in links else None, style=False)
    if not d.edges:
        notes.insert(0, "No data connections inside this module.")
    rows, cut = connection_rows(d)
    head = ("From", "To", "Pairs" if d.registers else "Wires", "Nets")
    if d.registers:
        table = _table(head[:2], [r[:2] for r in rows], cut)
    else:
        table = _table(head, rows, cut, (2,))
    return (_figure(svg, f"Diagram of {d.title}, scrollable") + _notes(notes)
            + f"<details><summary>The same as a table ({len(rows)} rows)</summary>"
            + table + "</details>")


def path_section(x: dict[str, Any]) -> str:
    """The timing path as a chart, the die map and the facts."""
    cls = ' class="bad"' if x["violated"] else ""
    head, _, rest = x["summary"].partition(". ")
    _, cut = path_rows(x)
    facts = [("Start", _end(x["start"])), ("End", _end(x["end"])),
             ("Capturing clock edge", _ns(x["capture_edge_ns"])),
             ("Launch clock or input delay", _ns(x["launch_ns"])),
             (f"{x['check'].capitalize()} time of the end register", _ns(x["setup_ns"])),
             ("Data arrives", _ns(x["arrival_ns"])), ("Data required", _ns(x["required_ns"])),
             ("Slack", _ns(x["slack_ns"])), ("Report", x["report"])]
    rows = [(s["cell"], s.get("type") or "input port", where(s), s.get("net", ""),
             s.get("fanout", ""), f"{s['wire_ns']:.3f}", f"{s['delay_ns']:.3f}",
             f"{s['at_ns']:.3f}") for s in x["stages"][:MAX_ROWS]]
    die = die_svg(x, style=False)
    return (f"<p{cls}>{escape(head)}.</p><p>{escape(rest)}</p>"
            + _figure(path_svg(x, style=False), "Timing path chart, scrollable")
            + _notes([*([cut] if cut else []), *x["notes"]])
            + _table(("Fact", "Value"), [f for f in facts if f[1]])
            + "<details><summary>Every cell of the path as a table</summary>"
            + _table(("Cell", "Type", "Block", "Drives net", "Fanout", "Wire ns", "Cell ns",
                      "At ns"), rows, "Block names marked likely are inferred from the named "
                     "signals around the cell.", (4, 5, 6, 7)) + "</details>"
            + ("<h3>On the die</h3>" + _figure(die, "Die map of the path, scrollable")
               if die else ""))


def _ns(v: Optional[float]) -> str:
    return "" if v is None else f"{v:g} ns"


def _end(e: dict[str, Any]) -> str:
    if "register" in e:
        return f"{e['register']}, cell {e['cell']}, in {e.get('block') or 'the top module'}"
    return f"{e['kind']} {e['cell']}".strip()


def path_page(x: dict[str, Any]) -> str:
    title = f"Timing path {x['index']}"
    return _html(title, f"<h1>{escape(title)}</h1>{_FIT}<main>{path_section(x)}</main>")


def terminal(lines: Iterable[str]) -> str:
    """Lines for a terminal or a CI log. A name from a design must not send control codes
    or start a line that GitHub Actions reads as a command."""
    return "".join(re.sub(r"^(\s*)(?=::|##\[)", r"\1?", printable(ln)) + "\n" for ln in lines)


def path_text(x: dict[str, Any]) -> str:
    """The path for a terminal."""
    out = [x["summary"], "", "Along the path:"]
    wide = max(len(leg["block"]) for leg in x["route"])
    for leg in x["route"][:40]:
        cells = f"{leg['cells']} cell{'' if leg['cells'] == 1 else 's'}"
        out.append(f"  {leg['block']:<{wide}}  {leg['ns']:7.3f} ns  {cells}")
    if len(x["route"]) > 40:
        out.append(f"  ... and {len(x['route']) - 40} more stretches")
    slow = sorted(x["stages"], key=lambda s: -s["delay_ns"] - s["wire_ns"])[:5]
    out += ["", "Slowest cells:"]
    for s in slow:
        fan = f", fanout {s['fanout']}" if s.get("fanout") else ""
        out.append(f"  {s['delay_ns'] + s['wire_ns']:7.3f} ns  {s['cell']} "
                   f"({s.get('type') or 'input port'}{fan}), block: {where(s)}")
    out += ["", *x["notes"], f"Report: {x['report']}"]
    return terminal(out)


def reset_name(r: dict[str, Any], source: str) -> str:
    if r["name"] or r["kind"] == "clear":
        return r["name"] or "made by logic"
    # Only an RTL netlist shows synchronous resets, so elsewhere nothing found is no proof.
    return "no reset" if source == RTL else "none visible"


def page(o: dict[str, Any], diagrams: list[Diagram], skipped: list[str],
         path: Optional[dict[str, Any]] = None) -> str:
    """One page for a design: ``o`` is the overview, the first diagram is the main one."""
    links = {d.module: f"m{i}" for i, d in enumerate(diagrams)}
    main, rest = diagrams[0], diagrams[1:]
    nav = [("structure", "Structure")]
    if path:
        nav.insert(0, ("path", "Timing path"))
    nav += [("clocks", "Clocks and resets"), ("blocks", "Blocks")]
    if o.get("pins"):
        nav.append(("pins", "Pins"))
    if rest:
        nav.append(("modules", "Inside the blocks"))
    out = [f"<h1>{escape(o['top'])}</h1><p>{escape(o['summary'])}</p>"]
    if o["notes"]:
        out += [f'<p class="note">{escape(n)}</p>' for n in o["notes"]]
    out.append("<nav aria-label=\"Sections\">" + "".join(
        f'<a href="#{i}">{t}</a>' for i, t in nav) + f"</nav>{_FIT}<main>")
    if path:
        word = "Failing timing path" if path["violated"] else "Tightest timing path"
        out.append(f'<h2 id="path">{word}</h2>' + path_section(path))
    out.append('<h2 id="structure">Structure</h2>')
    if main.title != o["top"]:
        wrap = " The modules above it only wrap it." if main.title == o["main_module"] else ""
        out.append(f"<p>This is the inside of <code>{escape(main.title)}</code>.{wrap}</p>")
    out.append(f'<div id="{links[main.module]}"></div>' + _diagram(main, "d0", links))

    out.append('<h2 id="clocks">Clocks and resets</h2>')
    out.append(_table(
        ("Clock", "Starts at", "Edge", "Register bits", "Memory bits", "Derived from", "Used in"),
        [(c["name"], c["source"], c["edge"], c["register_bits"], c["memory_bits"],
          ", ".join(p for p in c["derived_from"] if p != c["name"]),
          ", ".join(c["blocks"]))
         for c in o["clocks"]], "Clocks" if o["clocks"] else "No clocked cells.", (3, 4)))
    out.append(_table(
        ("Reset", "Kind", "Active", "Starts at", "Register bits", "Used in"),
        [(reset_name(r, o["source"]),
          "" if r["kind"] == "none" else r["kind"], r["active"],
          "combined with logic" if r["source"] == "logic" else r["source"],
          r["register_bits"], ", ".join(r["blocks"])) for r in o["resets"]],
        "Resets. A clear is a synchronous reset that logic makes, for example at the end of "
        "a count.", (4,)))
    if o["crossings"]:
        out.append(_table(
            ("From clock", "To clock", "Same origin", "Register pairs", "Examples"),
            [(c["from"], c["to"], "yes" if c["related"] else "no", c["pairs"],
              "; ".join(c["examples"])) for c in o["crossings"]],
            "Clock crossings to check. These are candidates: whether a synchronizer or the "
            "clock gating makes them safe was not checked.", (3,)))
    elif len({c["name"] for c in o["clocks"]}) > 1:
        out.append("<p>No register of one clock feeds a register of another.</p>")

    out.append('<h2 id="blocks">Blocks</h2>')
    area = any("area_um2" in m for m in o["modules"])
    head = ["Module", "Instances", "Register bits", "Memory bits", "Cells"] + (
        ["Area um2"] if area else [])
    out.append(_table(head, [
        [m["name"], m["instances"], m["register_bits"], m["memory_bits"], m["cells"]]
        + ([m.get("area_um2", "")] if area else []) for m in o["modules"]],
        "Per instance, with everything inside it. " + o["size_note"], range(1, len(head))))
    if o.get("modules_left_out"):
        out.append(f"<p>{o['modules_left_out']} smaller modules are not listed.</p>")

    if o.get("pins"):
        out.append('<h2 id="pins">Tiny Tapeout pins</h2>' + _table(
            ("Pin", "Name in info.yaml", "Direction", "Connects to"),
            [(p["pin"], p["label"], p["direction"], ", ".join(p["blocks"]) or p["state"])
             for p in o["pins"]]))
    if rest:
        out.append('<h2 id="modules">Inside the blocks</h2>')
        for i, d in enumerate(rest, 1):
            out.append(f'<h3 id="{links[d.module]}">{escape(d.title)}</h3>'
                       + _diagram(d, f"d{i}", links))
    if skipped:
        shown = ", ".join(skipped[:30]) + (f" +{len(skipped) - 30} more" if len(skipped) > 30
                                           else "")
        out.append(f"<p>Not drawn here: {escape(shown)}. Use <code>--module NAME</code> to draw "
                   "one of them.</p>")
    out.append("</main>")
    return _html(f"{o['top']}: structure", "".join(out))
