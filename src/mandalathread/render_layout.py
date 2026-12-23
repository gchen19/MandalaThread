"""Place boxes and lines for a left-to-right block diagram. Pure Python, no Graphviz.

The usual layered method: break cycles, give every box a column, order the columns to
avoid crossings, then set heights. Two things make the result readable without any
collision checks afterwards:

* every column of boxes is followed by a column of labels. A line's label gets a slot
  there like a box does, so labels cannot overlap each other or a box;
* a line that passes a column gets a slot in it too. Curves only run in the empty strips
  between columns, so no line crosses a box.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

GAP_BOX = 18.0  # between two boxes in a column
GAP_LINE = 7.0  # around lines and labels
MARGIN = 16.0
SWEEPS = 24


@dataclass
class Box:
    id: str
    w: float
    h: float
    side: str = ""  # "source" or "sink" pins input and output ports
    x: float = 0.0  # left
    y: float = 0.0  # top


@dataclass
class Line:
    a: str
    b: str
    weight_ab: float = 1.0
    weight_ba: float = 0.0
    label_w: float = 0.0
    above: float = 0.0  # text height above the line (what runs to the right)
    below: float = 0.0
    trunk: bool = False  # share one line with the other trunk lines from the same box
    # results
    flipped: bool = False  # drawn from b (left) to a (right)
    points: list[tuple[float, float]] = field(default_factory=list)
    label_x: float = 0.0
    label_y: float = 0.0


@dataclass
class _Slot:
    column: int
    up: float  # room needed above and below the centre
    down: float
    box: Optional[Box] = None
    y: float = 0.0
    order: float = 0.0


def _acyclic(ids: list[str], arcs: list[tuple[str, str, float]],
             side: dict[str, str]) -> dict[str, int]:
    """An order of the boxes with little weight pointing backwards (Eades et al.)."""
    out: dict[str, dict[str, float]] = {i: {} for i in ids}
    into: dict[str, dict[str, float]] = {i: {} for i in ids}
    for a, b, w in arcs:
        out[a][b] = out[a].get(b, 0) + w
        into[b][a] = into[b].get(a, 0) + w
    left, right, rest = [], [], [i for i in ids]
    for i in list(rest):
        if side[i]:
            (left if side[i] == "source" else right).append(i)
            rest.remove(i)
    gone = set(left) | set(right)
    head: list[str] = []
    tail: list[str] = []
    while rest:
        pick = next((i for i in rest if not any(j not in gone for j in out[i])
                     and any(j not in gone for j in into[i])), None)
        if pick is not None:
            tail.append(pick)
        else:
            pick = max(rest, key=lambda i: (
                sum(w for j, w in out[i].items() if j not in gone)
                - sum(w for j, w in into[i].items() if j not in gone)))
            head.append(pick)
        gone.add(pick)
        rest.remove(pick)
    middle = head + tail[::-1]
    for _ in range(4):  # then move single boxes to where they fit best
        moved = False
        for i in list(middle):
            old = middle.index(i)
            others = middle[:old] + middle[old + 1:]
            # Weight pointing backwards if i is put before others[k].
            cost = sum(out[j].get(i, 0) for j in others)
            costs = [cost]
            for j in others:
                cost += out[i].get(j, 0) - out[j].get(i, 0)
                costs.append(cost)
            new = min(range(len(costs)), key=lambda k: (costs[k], abs(k - old)))
            if costs[new] < costs[old] - 1e-9:
                middle = others[:new] + [i] + others[new:]
                moved = True
        if not moved:
            break
    return {i: n for n, i in enumerate(left + middle + right)}


def _columns(ids: list[str], arcs: list[tuple[str, str]]) -> dict[str, int]:
    """Longest path from the left, then move boxes next to what they connect to."""
    succ, pred = defaultdict(list), defaultdict(list)
    for a, b in arcs:
        succ[a].append(b)
        pred[b].append(a)
    col = dict.fromkeys(ids, 0)
    changed = True
    while changed:
        changed = False
        for a, b in arcs:
            if col[b] < col[a] + 1:
                col[b] = col[a] + 1
                changed = True
    for _ in range(4):
        for i in sorted(ids, key=lambda i: -col[i]):
            low = max((col[p] + 1 for p in pred[i]), default=None)
            high = min((col[s] - 1 for s in succ[i]), default=None)
            if low is None and high is not None:
                col[i] = high
            elif low is not None and high is not None and high > low:
                col[i] = high if len(succ[i]) > len(pred[i]) else low
    first = min(col.values(), default=0)
    return {i: c - first for i, c in col.items()}


def _crossings(upper: list[int], links: dict[int, list[int]], pos: dict[int, int]) -> int:
    """Crossings between two neighbouring columns (counted as inversions)."""
    seq = [p for u in upper for p in sorted(pos[v] for v in links.get(u, ()))]
    if not seq:
        return 0
    size = max(seq) + 2
    tree, total = [0] * (size + 1), 0
    for n, p in enumerate(seq):
        i, seen = p + 1, 0
        while i:
            seen += tree[i]
            i &= i - 1
        total += n - seen
        i = p + 1
        while i <= size:
            tree[i] += 1
            i += i & -i
    return total


def _fit(want: list[float], weight: list[float], gaps: list[float]) -> list[float]:
    """Positions closest to ``want`` that keep the order and at least ``gaps`` apart
    (least squares by pooling neighbours that violate the order)."""
    shift, total = [0.0], 0.0
    for g in gaps:
        total += g
        shift.append(total)
    blocks: list[list[float]] = []  # value, weight, count
    for w0, k, s in zip(want, weight, shift):
        blocks.append([w0 - s, k, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v, k2, n = blocks.pop()
            u = blocks[-1]
            u[0] = (u[0] * u[1] + v * k2) / (u[1] + k2)
            u[1] += k2
            u[2] += n
    out: list[float] = []
    for v, _, n in blocks:
        out += [v] * int(n)
    return [v + s for v, s in zip(out, shift)]


class _Layout:
    def __init__(self, boxes: list[Box], lines: list[Line]) -> None:
        self.lines = lines
        self.slots: list[_Slot] = []
        self.at: dict[str, int] = {}
        self.chain: list[list[int]] = []  # per line: slots from left to right
        self.label_slot: list[int] = []
        ids = [b.id for b in boxes]
        side = {b.id: b.side for b in boxes}
        arcs = []
        for ln in lines:
            forward = ln.weight_ab >= ln.weight_ba
            if side[ln.a] == "source" or side[ln.b] == "sink":
                forward = True
            elif side[ln.b] == "source" or side[ln.a] == "sink":
                forward = False
            net = abs(ln.weight_ab - ln.weight_ba) + 0.1
            arcs.append((ln.a, ln.b, net) if forward else (ln.b, ln.a, net))
        rank = _acyclic(ids, arcs, side)
        self.lines_lr = []
        for ln in lines:
            ln.flipped = rank[ln.a] > rank[ln.b]
            self.lines_lr.append((ln.b, ln.a) if ln.flipped else (ln.a, ln.b))
        ends: dict[tuple[str, bool], int] = defaultdict(int)
        for ln, (a, b) in zip(lines, self.lines_lr):
            ends[(a, True)] += not ln.trunk
            ends[(b, False)] += 1
        for b in boxes:  # room for every line that ends on a side
            b.h = max(b.h, 11.0 * max(ends[(b.id, True)], ends[(b.id, False)]) + 10)
        col = _columns(ids, self.lines_lr)
        for b in boxes:
            self.at[b.id] = self._slot(2 * col[b.id], b.h / 2, b.h / 2, b)
        crowd: dict[int, float] = defaultdict(float)
        trunks: dict[tuple[str, int], int] = {}  # (box, column) -> slot
        order = sorted(range(len(lines)), key=lambda i: col[self.lines_lr[i][1]]
                       - col[self.lines_lr[i][0]])
        self.chain = [[] for _ in lines]
        self.label_slot = [0] * len(lines)
        for i in order:
            ln, (a, b) = lines[i], self.lines_lr[i]
            c0, c1 = 2 * col[a], 2 * col[b]
            if ln.trunk:
                self.chain[i] = [self.at[a]] + [
                    trunks[a, c] if (a, c) in trunks else
                    trunks.setdefault((a, c), self._slot(c, 2, 2))
                    for c in range(c0 + 1, c1)] + [self.at[b]]
                self.label_slot[i] = self.chain[i][1]
                continue
            choice = min(range(c0 + 1, c1, 2), key=lambda c: (crowd[c], c))
            crowd[choice] += ln.above + ln.below + GAP_LINE
            chain = [self.at[a]]
            for c in range(c0 + 1, c1):
                if c == choice:
                    s = self.label_slot[i] = self._slot(c, max(2, ln.above), max(2, ln.below))
                else:
                    s = self._slot(c, 2, 2)
                chain.append(s)
            self.chain[i] = chain + [self.at[b]]
        self.columns: list[list[int]] = [
            [] for _ in range(max((s.column for s in self.slots), default=0) + 1)]
        for n, s in enumerate(self.slots):
            self.columns[s.column].append(n)
        self.right: dict[int, list[int]] = defaultdict(list)
        self.left: dict[int, list[int]] = defaultdict(list)
        for a, b in dict.fromkeys(x for ch in self.chain for x in zip(ch, ch[1:])):
            self.right[a].append(b)
            self.left[b].append(a)

    def _slot(self, column: int, up: float, down: float, box: Optional[Box] = None) -> int:
        self.slots.append(_Slot(column, up, down, box))
        return len(self.slots) - 1

    def order(self) -> None:
        def total() -> int:
            n = 0
            for a, b in zip(self.columns, self.columns[1:]):
                pos = {v: i for i, v in enumerate(b)}
                n += _crossings(a, self.right, pos)
            return n

        best, best_n = [list(c) for c in self.columns], total()
        for sweep in range(SWEEPS):
            down = sweep % 2 == 0
            cols = range(1, len(self.columns)) if down else range(len(self.columns) - 2, -1, -1)
            for c in cols:
                other = self.columns[c - 1 if down else c + 1]
                pos = {v: i for i, v in enumerate(other)}
                links = self.left if down else self.right
                here = {v: i for i, v in enumerate(self.columns[c])}

                def key(v: int) -> tuple[float, int]:
                    ps = sorted(pos[u] for u in links[v])
                    if not ps:
                        return (here[v], here[v])
                    mid = len(ps) // 2
                    median = ps[mid] if len(ps) % 2 else (ps[mid - 1] + ps[mid]) / 2
                    return (median + 0.001 * sum(ps) / len(ps), here[v])

                self.columns[c].sort(key=key)
            self._swap_neighbours()
            n = total()
            if n < best_n:
                best, best_n = [list(c) for c in self.columns], n
                if n == 0:
                    break
        self.columns = best
        self.crossings = best_n

    def _swap_neighbours(self) -> None:
        for c, col in enumerate(self.columns):
            around = []
            if c:
                around.append(({v: i for i, v in enumerate(self.columns[c - 1])}, self.left))
            if c + 1 < len(self.columns):
                around.append(({v: i for i, v in enumerate(self.columns[c + 1])}, self.right))
            for i in range(len(col) - 1):
                u, v = col[i], col[i + 1]
                now = swapped = 0
                for pos, links in around:
                    for a in links[u]:
                        for b in links[v]:
                            now += pos[a] > pos[b]
                            swapped += pos[a] < pos[b]
                if swapped < now:
                    col[i], col[i + 1] = v, u

    def _pins(self) -> None:
        """Where lines leave a box: spread over its side, in the order of their targets."""
        row = {v: i for col in self.columns for i, v in enumerate(col)}
        self.pin: dict[tuple[int, int, bool], float] = {}
        for links, right in ((self.right, True), (self.left, False)):
            ends: dict[int, list[int]] = defaultdict(list)
            for i, chain in enumerate(self.chain):
                ends[chain[0] if right else chain[-1]].append(i)
            for n, idx in ends.items():
                idx.sort(key=lambda i: row[self.chain[i][1 if right else -2]])
                h = self.slots[n].up * 2
                span = h - 14
                nexts = list(dict.fromkeys(self.chain[i][1 if right else -2] for i in idx))
                for i in idx:
                    k = nexts.index(self.chain[i][1 if right else -2])
                    self.pin[(n, i, right)] = ((k + 0.5) / len(nexts) - 0.5) * span

    def heights(self) -> None:
        self._pins()
        slots = self.slots
        near: dict[int, list[tuple[int, float, float, bool]]] = defaultdict(list)
        for i, chain in enumerate(self.chain):
            for k in range(len(chain) - 1):
                a, b = chain[k], chain[k + 1]
                pa = self.pin.get((a, i, True), 0.0) if k == 0 else 0.0
                pb = self.pin.get((b, i, False), 0.0) if k == len(chain) - 2 else 0.0
                # Straight long lines matter more than straight stubs.
                w = 1.0 + 7.0 * (slots[a].box is None) * (slots[b].box is None)
                near[a].append((b, w, pb - pa, True))
                near[b].append((a, w, pa - pb, False))
        gaps = []
        for col in self.columns:
            g = []
            for u, v in zip(col, col[1:]):
                both = slots[u].box and slots[v].box
                g.append(slots[u].down + slots[v].up + (GAP_BOX if both else GAP_LINE))
            gaps.append(g)
            y = 0.0
            for i, v in enumerate(col):
                slots[v].y = y
                y += g[i] if i < len(g) else 0
            for v in col:
                slots[v].y -= y / 2
        n = len(self.columns)
        for sweep in range(60):
            # Look one way, then the other, then both ways.
            way = sweep % 3
            cols = range(n) if way != 1 else range(n - 1, -1, -1)
            for c in cols:
                col = self.columns[c]
                want, weight = [], []
                for v in col:
                    links = [x for x in near[v] if way == 2 or x[3] == (way == 1)]
                    links = links or near[v]
                    total = sum(w for _, w, _, _ in links)
                    if total:
                        want.append(sum((slots[u].y + d) * w for u, w, d, _ in links) / total)
                    else:
                        want.append(slots[v].y)
                    weight.append(max(total, 0.5))
                for v, y in zip(col, _fit(want, weight, gaps[c])):
                    slots[v].y = y

    def place(self) -> tuple[float, float]:
        slots, lines = self.slots, self.lines
        widths = [0.0] * len(self.columns)
        for i, chain in enumerate(self.chain):
            c = slots[self.label_slot[i]].column
            widths[c] = max(widths[c], lines[i].label_w)
        for s in slots:
            if s.box:
                widths[s.column] = max(widths[s.column], s.box.w)
        steep = [0.0] * len(self.columns)
        for i, chain in enumerate(self.chain):
            for a, b in zip(chain, chain[1:]):
                c = slots[a].column
                steep[c] = max(steep[c], abs(slots[a].y - slots[b].y))
        xs, x = [], MARGIN
        for c, w in enumerate(widths):
            xs.append(x)
            x += w + min(70.0, 24.0 + 0.12 * steep[c])
        right = xs[-1] + widths[-1] + MARGIN if xs else 2 * MARGIN
        top = min((s.y - s.up for s in slots), default=0) - MARGIN
        for s in slots:
            s.y -= top
        for s in slots:
            if s.box:
                s.box.x = xs[s.column] + (widths[s.column] - s.box.w) / 2
                s.box.y = s.y - s.box.h / 2
        for i, chain in enumerate(self.chain):
            ln, first, last = lines[i], chain[0], chain[-1]
            a, b = slots[first].box, slots[last].box
            assert a is not None and b is not None
            pts = [(a.x + a.w, slots[first].y + self.pin[(first, i, True)])]
            for v in chain[1:-1]:
                c = slots[v].column
                pts += [(xs[c], slots[v].y), (xs[c] + widths[c], slots[v].y)]
            pts.append((b.x, slots[last].y + self.pin[(last, i, False)]))
            ln.points = pts
            c = slots[self.label_slot[i]].column
            ln.label_x = xs[c] + widths[c] / 2
            ln.label_y = slots[self.label_slot[i]].y
        bottom = max((s.y + s.down for s in slots), default=0) + MARGIN
        return right, bottom


def layout(boxes: list[Box], lines: list[Line]) -> tuple[float, float]:
    """Set ``x``/``y`` of the boxes and ``points`` of the lines; return (width, height).

    A line's points come in pairs: straight from an odd one to the next, a curve in
    between. Boxes without lines are put in rows below the rest.
    """
    used = {ln.a for ln in lines} | {ln.b for ln in lines}
    tied = [b for b in boxes if b.id in used]
    loose = [b for b in boxes if b.id not in used]
    width, height = 2 * MARGIN, MARGIN
    if tied:
        lay = _Layout(tied, lines)
        lay.order()
        lay.heights()
        width, height = lay.place()
    if loose:
        limit = max(width, 900.0)
        x, y, row = MARGIN, height + (4 if tied else 0), 0.0
        for b in loose:
            if x + b.w + MARGIN > limit and x > MARGIN:
                x, y, row = MARGIN, y + row + GAP_BOX, 0.0
            b.x, b.y = x, y
            x += b.w + GAP_BOX
            row = max(row, b.h)
            width = max(width, x - GAP_BOX + MARGIN)
        height = y + row + MARGIN
    return width, height
