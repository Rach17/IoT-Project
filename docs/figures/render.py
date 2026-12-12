"""Draws the report's and the talk's figures as SVG, in the talk's visual identity.

Run `uv run python docs/figures/render.py` after changing a figure or `results/summary.md`.
It writes, for every figure:

- `report/figures/<name>.svg`: blue ink on white, for the Typst report;
- `slides/assets/figures.js`: both variants as strings (`<name>` and `<name>-dark`), which the
  deck inlines so the SVG text uses the deck's web fonts (an SVG in an <img> cannot).

Standard library only. Charts read the campaign means from `results/summary.md`.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_OUT = ROOT / "report" / "figures"
SLIDES_OUT = ROOT / "slides" / "assets" / "figures.js"

SANS = "'DM Sans', 'DM Sans 9pt', 'Helvetica Neue', Helvetica, Arial, sans-serif"
DISPLAY = "'Archivo Variable', 'Archivo', 'Helvetica Neue', Helvetica, Arial, sans-serif"


@dataclass(frozen=True)
class Palette:
    ink: str  # lines, strong fills, headings
    text: str  # body text on the background
    muted: str  # secondary text and guides
    soft: str  # light fills (pills, Compliant band)
    mid: str  # middle fills (Warning band, second series)
    on_ink: str  # text drawn on an `ink` fill
    guide: str  # faint grid lines


LIGHT = Palette(
    ink="#1734CE",
    text="#16182B",
    muted="#6B6F85",
    soft="#E6E9FA",
    mid="#8E9CE8",
    on_ink="#FFFFFF",
    guide="#D5D9EE",
)
DARK = Palette(
    ink="#FFFFFF",
    text="#FFFFFF",
    muted="rgba(255,255,255,0.62)",
    soft="rgba(255,255,255,0.13)",
    mid="rgba(255,255,255,0.45)",
    on_ink="#1734CE",
    guide="rgba(255,255,255,0.22)",
)


# ---------------------------------------------------------------------------- primitives


class Svg:
    """A tiny SVG builder; `name` prefixes ids so several inlined figures never collide."""

    def __init__(self, name: str, w: float, h: float, p: Palette) -> None:
        self.name, self.w, self.h, self.p = name, w, h, p
        self.parts: list[str] = []

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(
        self,
        x: float,
        y: float,
        s: str,
        *,
        size: float = 16,
        weight: int = 400,
        fill: str | None = None,
        anchor: str = "start",
        display: bool = False,
        cls: str = "",
        spacing: float = 0,
    ) -> None:
        family = DISPLAY if display else SANS
        stretch = ' font-stretch="125%"' if display else ""
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        c = f' class="{cls}"' if cls else ""
        self.add(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}"{stretch} font-size="{size}" '
            f'font-weight="{weight}" fill="{fill or self.p.text}" text-anchor="{anchor}"{ls}{c}>'
            f"{esc(s)}</text>"
        )

    def pill(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        label: str,
        *,
        filled: bool = False,
        size: float = 16,
        weight: int = 600,
        sub: str | None = None,
        cls: str = "",
    ) -> None:
        p = self.p
        fill = p.ink if filled else p.soft
        c = f' class="{cls}"' if cls else ""
        self.add(f"<g{c}>")
        self.add(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" '
            f'fill="{fill}" stroke="{p.ink}" stroke-width="1.5"/>'
        )
        color = p.on_ink if filled else p.text
        if sub:
            self.text(
                x + w / 2,
                y + h / 2 - 2,
                label,
                size=size,
                weight=weight,
                fill=color,
                anchor="middle",
            )
            self.text(
                x + w / 2,
                y + h / 2 + size * 0.95,
                sub,
                size=size * 0.72,
                fill=color if filled else p.muted,
                anchor="middle",
            )
        else:
            self.text(
                x + w / 2,
                y + h / 2 + size * 0.35,
                label,
                size=size,
                weight=weight,
                fill=color,
                anchor="middle",
            )
        self.add("</g>")

    def box(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        *,
        r: float = 14,
        fill: str | None = None,
        dash: bool = False,
    ) -> None:
        d = ' stroke-dasharray="5 5"' if dash else ""
        self.add(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
            f'fill="{fill or "none"}" stroke="{self.p.ink}" stroke-width="1.5"{d}/>'
        )

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        arrow: bool = True,
        dash: bool = False,
        color: str | None = None,
        width: float = 1.5,
        cls: str = "",
    ) -> None:
        m = f' marker-end="url(#{self.name}-arrow)"' if arrow else ""
        d = ' stroke-dasharray="5 5"' if dash else ""
        c = f' class="{cls}"' if cls else ""
        self.add(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color or self.p.ink}" '
            f'stroke-width="{width}"{d}{m}{c}/>'
        )

    def path(
        self,
        d: str,
        *,
        arrow: bool = False,
        dash: bool = False,
        fill: str = "none",
        color: str | None = None,
        width: float = 1.5,
        cls: str = "",
    ) -> None:
        m = f' marker-end="url(#{self.name}-arrow)"' if arrow else ""
        da = ' stroke-dasharray="5 5"' if dash else ""
        c = f' class="{cls}"' if cls else ""
        self.add(
            f'<path d="{d}" fill="{fill}" stroke="{color or self.p.ink}" stroke-width="{width}"{da}{m}{c}/>'
        )

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        *,
        fill: str | None = None,
        stroke: bool = True,
        cls: str = "",
    ) -> None:
        s = f' stroke="{self.p.ink}" stroke-width="1.5"' if stroke else ""
        c = f' class="{cls}"' if cls else ""
        self.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill or "none"}"{s}{c}/>')

    def square_num(self, x: float, y: float, n: str, *, size: float = 30) -> None:
        """The deck's numbered white square (blue on the light variant)."""
        p = self.p
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{size}" height="{size}" fill="{p.ink}"/>')
        self.text(
            x + size / 2,
            y + size * 0.68,
            n,
            size=size * 0.45,
            weight=800,
            fill=p.on_ink,
            anchor="middle",
            display=True,
        )

    def render(self) -> str:
        p = self.p
        defs = (
            f'<defs><marker id="{self.name}-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{p.ink}"/></marker></defs>'
        )
        body = "\n".join(self.parts)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}" role="img">{defs}\n{body}\n</svg>\n'
        )


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------------------- data


def load_summary() -> list[dict]:
    rows = []
    lines = (ROOT / "results" / "summary.md").read_text().splitlines()
    header = None
    for line in lines:
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells[0] == "Backend":
            header = cells
            continue
        if header is None or set(cells[0]) <= {"-"}:
            continue
        rows.append(dict(zip(header, cells, strict=True)))
    return rows


SUMMARY = load_summary()
BACKENDS = [("custom", "Custom"), ("thingsboard", "ThingsBoard"), ("tig", "TIG")]
VARIANTS = [
    ("qos0", "MQTT QoS 0"),
    ("qos1", "MQTT QoS 1"),
    ("keepalive", "HTTP keep-alive"),
    ("new_connection", "HTTP new conn."),
]
PROFILES = [("ideal", "ideal"), ("4g", "4G"), ("degraded", "degraded")]


def value(backend: str, variant: str, profile: str, column: str, stations: int = 1) -> float:
    for r in SUMMARY:
        if (r["Backend"], r["Variant"], r["Profile"], r["Stations"]) == (
            backend,
            variant,
            profile,
            str(stations),
        ):
            return float(r[column])
    raise KeyError((backend, variant, profile, column, stations))


def series_fill(p: Palette, i: int) -> tuple[str, str]:
    """(fill, stroke) of series i: full ink, middle tint, outline only."""
    return [(p.ink, p.ink), (p.mid, p.mid), (p.soft, p.ink)][i]


def nice_max(v: float) -> tuple[float, float]:
    """An axis maximum and step for v."""
    exp = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * exp:
            top = m * exp
            break
    step = top / 4
    return top, step


# ---------------------------------------------------------------------------- figures


def fig_chain(p: Palette) -> Svg:
    s = Svg("chain", 1200, 430, p)
    # Station
    s.circle(110, 170, 78, fill=p.soft)
    for label, dy in (("T", -26), ("pH", 0), ("NTU", 26)):
        s.circle(80, 170 + dy, 9, fill=p.ink, stroke=False)
        s.text(98, 175 + dy, label, size=13, weight=600)
    s.text(110, 280, "Stations", size=20, weight=700, anchor="middle")
    s.text(110, 304, "simulated sensors", size=14, fill=p.muted, anchor="middle")
    # Network
    s.line(195, 170, 300, 170)
    s.path("M310,170 C340,130 370,210 400,170 S460,130 490,170", width=2, cls="wave")
    s.pill(320, 104, 160, 40, "MQTT · HTTP", size=15)
    s.text(405, 222, "tc netem", size=14, weight=600, anchor="middle")
    s.text(405, 280, "Network", size=20, weight=700, anchor="middle")
    s.text(405, 304, "ideal · 4G · degraded", size=14, fill=p.muted, anchor="middle")
    s.line(500, 170, 590, 170)
    # Backends
    s.box(600, 60, 250, 220, r=22, dash=True)
    s.pill(625, 82, 200, 46, "Custom", filled=True, size=17)
    s.pill(625, 147, 200, 46, "ThingsBoard", size=17)
    s.pill(625, 212, 200, 46, "TIG", size=17)
    s.text(725, 312, "Backend (one at a time)", size=20, weight=700, anchor="middle")
    s.text(725, 336, "store · process · raise Alarms", size=14, fill=p.muted, anchor="middle")
    s.line(860, 170, 950, 170)
    # Application
    s.box(960, 100, 190, 140, r=16, fill=p.soft)
    s.path("M980,205 L1015,180 L1045,192 L1080,150 L1130,160", width=2.5)
    s.add(f'<rect x="1090" y="112" width="48" height="20" rx="10" fill="{p.ink}"/>')
    s.text(1114, 126, "Alarm", size=11, weight=700, fill=p.on_ink, anchor="middle")
    s.text(1055, 280, "Dashboard", size=20, weight=700, anchor="middle")
    s.text(1055, 304, "Readings + Alarms", size=14, fill=p.muted, anchor="middle")
    # bench loop
    s.path("M110,350 L110,395 L1055,395 L1055,350", dash=True, arrow=False, color=p.muted)
    s.add(f'<rect x="430" y="380" width="340" height="30" rx="15" fill="{p.ink}"/>')
    s.text(
        600,
        400,
        "bench: latency · loss · bytes · CPU/RAM",
        size=14,
        weight=600,
        fill=p.on_ink,
        anchor="middle",
    )
    return s


def fig_layers(p: Palette) -> Svg:
    s = Svg("layers", 1100, 470, p)
    rows = [
        ("5", "Business", "Safe water: act on Alarms, compare costs", False),
        ("4", "Application", "3 dashboards · Alarm lists · threshold forms", False),
        ("3", "Processing", "PostgreSQL / InfluxDB · Threshold + Trend rules", True),
        ("2", "Transport", "MQTT QoS 0/1 · HTTP · netem Network Profiles", False),
        ("1", "Perception", "Simulated Stations: temperature · pH · turbidity", False),
    ]
    for i, (n, name, what, strong) in enumerate(rows):
        y = 20 + i * 88
        w = 1060 - i * 0  # same width; offset tint gives the stack
        s.add(
            f'<rect x="20" y="{y}" width="{w}" height="72" rx="36" fill="{p.ink if strong else p.soft}" stroke="{p.ink}" stroke-width="1.5"/>'
        )
        color = p.on_ink if strong else p.text
        s.text(70, y + 46, n, size=24, weight=800, fill=color, anchor="middle", display=True)
        s.text(110, y + 45, name, size=22, weight=700, fill=color)
        s.text(1040, y + 44, what, size=17, fill=color, anchor="end")
    return s


def fig_components(p: Palette) -> Svg:
    s = Svg("components", 1200, 420, p)
    items = [
        ("IoT Objects", "Stations"),
        ("Resources", "Telemetry Message"),
        ("Controller", "broker · ingestion"),
        ("Database", "PostgreSQL · InfluxDB"),
        ("Analysis", "Alarm rules"),
        ("Web Service", "REST · WebSocket"),
        ("Application", "dashboards"),
    ]
    n = len(items)
    gap = (1200 - 120) / (n - 1)
    cy = 170
    s.line(60, cy, 1140, cy, arrow=False, color=p.guide)
    for i, (name, ours) in enumerate(items):
        cx = 60 + i * gap
        strong = name in ("Analysis",)
        s.circle(cx, cy, 56, fill=p.ink if strong else p.soft)
        s.text(
            cx,
            cy + 12,
            f"{i + 1}",
            size=34,
            weight=800,
            fill=p.on_ink if strong else p.ink,
            anchor="middle",
            display=True,
        )
        s.text(cx, cy + 92, name, size=18, weight=700, anchor="middle")
        s.text(cx, cy + 116, ours, size=14, fill=p.muted, anchor="middle")
    s.text(600, 40, "data flow →", size=15, fill=p.muted, anchor="middle")
    s.text(
        600,
        380,
        "← commands take the reverse path (future work: intake valve)",
        size=15,
        fill=p.muted,
        anchor="middle",
    )
    return s


def fig_message(p: Palette) -> Svg:
    s = Svg("message", 760, 300, p)
    s.box(10, 10, 740, 280, r=22, fill=p.soft)
    lines = [
        ("{", None),
        ('  "station_id": "st-01",', "who"),
        ('  "seq": 1234,', "order + loss"),
        ('  "ts": 1765190400000,', "epoch ms, real time"),
        ('  "temperature": 21.4375,', "°C"),
        ('  "ph": 7.42,', "pH"),
        ('  "turbidity": 2.1', "NTU"),
        ("}", None),
    ]
    for i, (code, note) in enumerate(lines):
        y = 50 + i * 31
        s.add(
            f'<text x="40" y="{y}" font-family="\'JetBrains Mono\', Menlo, monospace" font-size="19" fill="{p.text}" xml:space="preserve">{esc(code)}</text>'
        )
        if note:
            s.text(720, y, note, size=15, fill=p.muted, anchor="end")
    return s


def fig_severity(p: Palette) -> Svg:
    s = Svg("severity", 1100, 400, p)
    params = [
        (
            "Temperature",
            "°C",
            0,
            40,
            [(0, 10, 2), (10, 15, 1), (15, 25, 0), (25, 30, 1), (30, 40, 2)],
            [10, 15, 25, 30],
        ),
        (
            "pH",
            "",
            4,
            11,
            [(4, 6, 2), (6, 6.5, 1), (6.5, 8.5, 0), (8.5, 9, 1), (9, 11, 2)],
            [6, 6.5, 8.5, 9],
        ),
        ("Turbidity", "NTU", 0, 80, [(0, 5, 0), (5, 50, 1), (50, 80, 2)], [5, 50]),
    ]
    fills = [p.soft, p.mid, p.ink]
    x0, x1 = 230, 1070
    for i, (name, unit, lo, hi, bands, ticks) in enumerate(params):
        y = 40 + i * 110
        s.text(20, y + 34, name, size=21, weight=700)
        s.text(20, y + 58, unit or "—", size=15, fill=p.muted)

        def sx(v: float, lo: float = lo, hi: float = hi) -> float:
            return x0 + (v - lo) / (hi - lo) * (x1 - x0)

        for a, b, lvl in bands:
            s.add(
                f'<rect x="{sx(a):.1f}" y="{y + 14}" width="{sx(b) - sx(a):.1f}" height="40" fill="{fills[lvl]}" stroke="{p.ink}" stroke-width="1"/>'
            )
        for t in ticks:
            s.text(sx(t), y + 78, f"{t:g}", size=15, weight=600, anchor="middle")
    # legend
    for j, lab in enumerate(("Compliant", "Warning", "Critical")):
        x = 230 + j * 190
        s.add(
            f'<rect x="{x}" y="360" width="26" height="18" fill="{fills[j]}" stroke="{p.ink}" stroke-width="1"/>'
        )
        s.text(x + 36, 375, lab, size=16)
    s.text(1070, 375, "on a threshold → milder Severity", size=15, fill=p.muted, anchor="end")
    return s


def fig_trend(p: Palette) -> Svg:
    s = Svg("trend", 1000, 400, p)
    x0, x1, y0, y1 = 70, 960, 330, 40
    s.line(x0, y0, x1, y0, arrow=True, color=p.muted)
    s.line(x0, y0, x0, y1, arrow=True, color=p.muted)
    s.text(x1, y0 + 28, "ts (real time)", size=15, fill=p.muted, anchor="end")
    s.text(x0 + 10, y1 + 6, "°C", size=15, fill=p.muted)
    import random

    rnd = random.Random(7)
    pts = []
    for i in range(70):
        x = x0 + 20 + i * 12.5
        base = 250 - max(0, i - 25) * 3.1
        pts.append((x, base + rnd.gauss(0, 7)))
    # window
    wx0, wx1 = x0 + 20 + 38 * 12.5, x0 + 20 + 69 * 12.5
    s.add(
        f'<rect x="{wx0:.1f}" y="{y1 + 20}" width="{wx1 - wx0:.1f}" height="{y0 - y1 - 20}" fill="{p.soft}" stroke="none"/>'
    )
    s.path(f"M{wx0:.1f},{y1 + 24} L{wx0:.1f},{y1 + 14} L{wx1:.1f},{y1 + 14} L{wx1:.1f},{y1 + 24}")
    s.text(
        (wx0 + wx1) / 2,
        y1 + 4,
        "sliding window: 15 min (÷ Acceleration Factor)",
        size=15,
        weight=600,
        anchor="middle",
    )
    for x, y in pts:
        s.circle(x, y, 3.6, fill=p.mid if x < wx0 else p.ink, stroke=False)
    # least squares on window points
    w = [(x, y) for x, y in pts if x >= wx0]
    mx = sum(x for x, _ in w) / len(w)
    my = sum(y for _, y in w) / len(w)
    b = sum((x - mx) * (y - my) for x, y in w) / sum((x - mx) ** 2 for x, _ in w)
    a = my - b * mx
    s.line(wx0 - 30, a + b * (wx0 - 30), wx1 + 20, a + b * (wx1 + 20), arrow=False, width=3)
    s.add(f'<rect x="560" y="290" width="380" height="34" rx="17" fill="{p.ink}"/>')
    s.text(
        750,
        312,
        "least-squares slope > 2 °C/h → Trend Alarm",
        size=15,
        weight=700,
        fill=p.on_ink,
        anchor="middle",
    )
    s.text(120, 300, "the window must be at least 80 % full", size=15, fill=p.muted)
    return s


def fig_spike(p: Palette) -> Svg:
    """Turbidity spike Scenario and the Alarms it opens (shape from scenarios/turbidity-spike.yaml)."""
    s = Svg("spike", 1100, 470, p)
    x0, x1, y0, y1 = 80, 1060, 300, 40
    tmin, tmax, vmax = 10, 90, 90
    sx = lambda t: x0 + (t - tmin) / (tmax - tmin) * (x1 - x0)  # noqa: E731
    sy = lambda v: y0 - v / vmax * (y0 - y1)  # noqa: E731

    def turb(t: float) -> float:
        rise = min(max((t - 20) / 5, 0), 1)
        fall = min(max((t - 25) / 45, 0), 1)
        return 2 + 80 * (rise - fall)

    # bands
    s.add(
        f'<rect x="{x0}" y="{sy(vmax):.1f}" width="{x1 - x0}" height="{sy(50) - sy(vmax):.1f}" fill="{p.soft}"/>'
    )
    for v, lab in ((5, "5 NTU"), (50, "50 NTU")):
        s.line(x0, sy(v), x1, sy(v), arrow=False, dash=True, color=p.muted)
        s.text(x0 - 10, sy(v) + 5, lab, size=13, fill=p.muted, anchor="end")
    s.text(x1 - 8, sy(vmax) + 20, "Critical zone", size=14, fill=p.muted, anchor="end")
    d = " ".join(
        f"{'M' if i == 0 else 'L'}{sx(t):.1f},{sy(turb(t)):.1f}"
        for i, t in enumerate(x / 4 for x in range(tmin * 4, tmax * 4 + 1))
    )
    s.path(d, width=3, cls="draw")
    s.text(sx(25), sy(82) - 12, "82 NTU", size=15, weight=700, anchor="middle")
    s.line(x0, y0, x1, y0, arrow=True, color=p.muted)
    s.text(x0 - 10, y0 + 22, "min", size=13, fill=p.muted, anchor="end")
    for t in (20, 40, 60, 80):
        s.text(sx(t), y0 + 22, f"{t}", size=13, fill=p.muted, anchor="middle")
    # alarm lanes
    lane = [
        (20.19, 23.0, "Warning", p.mid),
        (23.0, 43.0, "Critical", p.ink),
        (43.0, 68.3, "Warning", p.mid),
    ]
    yl = 345
    s.text(x0 - 10, yl + 21, "Threshold", size=14, weight=600, anchor="end")
    for a, b, lab, col in lane:
        s.add(
            f'<rect x="{sx(a):.1f}" y="{yl}" width="{sx(b) - sx(a):.1f}" height="30" fill="{col}" stroke="{p.ink}" stroke-width="1"/>'
        )
        if b - a > 8:
            s.text(
                (sx(a) + sx(b)) / 2,
                yl + 20,
                lab,
                size=13,
                weight=700,
                fill=p.on_ink if col == p.ink else p.text,
                anchor="middle",
            )
    s.text(sx(68.3) + 8, yl + 20, "cleared", size=13, fill=p.muted)
    yt = 395
    s.text(x0 - 10, yt + 21, "Trend", size=14, weight=600, anchor="end")
    for a, b, lab in ((20.5, 31, "rise"), (33, 77, "fall")):
        s.add(
            f'<rect x="{sx(a):.1f}" y="{yt}" width="{sx(b) - sx(a):.1f}" height="30" rx="15" fill="{p.soft}" stroke="{p.ink}" stroke-width="1.5"/>'
        )
        s.text(
            (sx(a) + sx(b)) / 2, yt + 20, f"Warning ({lab})", size=13, weight=600, anchor="middle"
        )
    s.text(
        x1,
        455,
        "one Alarm per (Station, Parameter): Severity moves inside it",
        size=13,
        fill=p.muted,
        anchor="end",
    )
    return s


def _backend(
    name: str,
    p: Palette,
    steps: list[tuple[str, str | None, bool]],
    extra: Callable[[Svg], None] | None = None,
) -> Svg:
    s = Svg(name, 1200, 260, p)
    n = len(steps)
    w = 165
    gap = (1200 - 40 - n * w) / (n - 1)
    for i, (label, sub, strong) in enumerate(steps):
        x = 20 + i * (w + gap)
        s.pill(x, 70, w, 76, label, sub=sub, filled=strong, size=18)
        if i < n - 1:
            s.line(x + w + 6, 108, x + w + gap - 6, 108)
    if extra:
        extra(s)
    return s


def fig_custom(p: Palette) -> Svg:
    def extra(s: Svg) -> None:
        x = 20 + 2 * (165 + (1160 - 6 * 165) / 5) + 82.5
        s.line(x, 150, x, 186)
        s.pill(x - 105, 190, 210, 40, "Alarm engine", sub=None, size=15)
        s.text(x + 115, 216, "in memory, on each Reading", size=13, fill=p.muted)

    return _backend(
        "custom",
        p,
        [
            ("Station", "MQTT · HTTP", False),
            ("Mosquitto", "or POST /api/telemetry", False),
            ("FastAPI", "validate · store", True),
            ("PostgreSQL", "telemetry · alarm", False),
            ("WebSocket", "/ws/telemetry", False),
            ("Dashboard", "plain JS", False),
        ],
        extra,
    )


def fig_thingsboard(p: Palette) -> Svg:
    def extra(s: Svg) -> None:
        s.text(
            600,
            40,
            "everything inside one platform: tb-node 4.3",
            size=15,
            fill=p.muted,
            anchor="middle",
        )
        gap = (1160 - 6 * 165) / 5
        s.box(20 + 165 + gap / 2, 52, 1180 - (20 + 165 + gap / 2), 112, r=40, dash=True)

    return _backend(
        "thingsboard",
        p,
        [
            ("Station", "token = st-NN", False),
            ("Transport", "MQTT · HTTP", False),
            ("Rule chain", "Threshold Alarms", True),
            ("Calc. fields", "Trend Alarms", True),
            ("PostgreSQL", "telemetry", False),
            ("Dashboard", "+ threshold form", False),
        ],
        extra,
    )


def fig_tig(p: Palette) -> Svg:
    def extra(s: Svg) -> None:
        s.text(
            20 + 2 * (165 + (1160 - 6 * 165) / 5) + 82.5,
            172,
            "flush every 1 s",
            size=14,
            fill=p.muted,
            anchor="middle",
        )

    return _backend(
        "tig",
        p,
        [
            ("Station", "MQTT · HTTP", False),
            ("Mosquitto", ":1883 / :8080", False),
            ("Telegraf", "parse · batch", True),
            ("InfluxDB", "time series", False),
            ("Flux rules", "Alarms (10 s)", True),
            ("Grafana", "dashboard", False),
        ],
        extra,
    )


def _backend_v(
    name: str,
    p: Palette,
    steps: list[tuple[str, str | None, bool, list[str]]],
    box: tuple[int, int] | None = None,
) -> Svg:
    """A Backend's pipeline top to bottom, each step with up to two lines of notes on its right.

    The talk puts this beside a large dashboard screenshot. `box` draws a dashed frame
    around steps `first`..`last` (inclusive)."""
    pw, ph, gap, top = 210, 58, 24, 14
    x = 14
    s = Svg(name, 520, 2 * top + len(steps) * (ph + gap) - gap, p)
    if box:
        a, b = box
        y0 = top + a * (ph + gap) - 12
        y1 = top + b * (ph + gap) + ph + 12
        s.box(2, y0, 516, y1 - y0, r=22, dash=True)
    for i, (label, sub, strong, notes) in enumerate(steps):
        y = top + i * (ph + gap)
        s.pill(x, y, pw, ph, label, sub=sub, filled=strong, size=18)
        if i < len(steps) - 1:
            s.line(x + pw / 2, y + ph + 3, x + pw / 2, y + ph + gap - 3)
        for j, note in enumerate(notes[:2]):
            first = j == 0
            s.text(
                x + pw + 22,
                y + ph / 2 + (-4 if len(notes) > 1 else 6) + j * 21,
                note,
                size=16 if first else 15,
                weight=600 if first else 400,
                fill=p.text if first else p.muted,
            )
    return s


def fig_custom_v(p: Palette) -> Svg:
    return _backend_v(
        "custom-v",
        p,
        [
            ("Station", "MQTT · HTTP", False, []),
            ("Mosquitto", "or POST /api/telemetry", False, []),
            ("FastAPI", "validate · store", True, ["Shared contract", "Alarm engine in memory"]),
            ("PostgreSQL", "telemetry · alarm", False, ["Every message stored once"]),
            ("WebSocket", "/ws/telemetry", True, ["Pushed live", "to dashboard and bench"]),
            ("Dashboard", "plain JS", False, ["No build step, no CDN"]),
        ],
    )


def fig_thingsboard_v(p: Palette) -> Svg:
    return _backend_v(
        "thingsboard-v",
        p,
        [
            ("Station", "token = st-NN", False, ["50 devices, provisioned"]),
            ("Transport", "MQTT · HTTP", False, ["Inside one platform", "tb-node 4.3"]),
            ("Rule chain", "Threshold Alarms", True, ["Severity up and down", "in one Alarm"]),
            (
                "Calc. fields",
                "Trend Alarms",
                True,
                ["Least-squares slope", "Alarm fields never lower it"],
            ),
            ("PostgreSQL", "telemetry", False, []),
            ("Dashboard", "+ threshold form", False, ["Thresholds edited live"]),
        ],
        box=(1, 5),
    )


def fig_tig_v(p: Palette) -> Svg:
    return _backend_v(
        "tig-v",
        p,
        [
            ("Station", "MQTT · HTTP", False, []),
            ("Mosquitto", ":1883 / :8080", False, []),
            ("Telegraf", "parse · batch", True, ["Batched every second", "flush = 1 s of latency"]),
            ("InfluxDB", "time series", False, ["Time-series database"]),
            ("Flux rules", "Alarms (10 s)", True, ["Generated from", "thresholds.yaml"]),
            ("Grafana", "dashboard", False, ["Dashboards for free"]),
        ],
    )


def fig_cloud(p: Palette) -> Svg:
    """Each part of the local testbed and the AWS service that would take its place."""
    s = Svg("cloud", 1200, 570, p)
    lx, lw, ax, aw, h = 250, 390, 760, 420, 62
    s.text(lx + lw / 2, 30, "Our testbed (local, Docker)", size=17, weight=700, anchor="middle")
    s.text(ax + aw / 2, 30, "On AWS (managed services)", size=17, weight=700, anchor="middle")
    rows = [
        (
            "1 · Perception",
            56,
            "Simulated Stations",
            "simulator container · no TLS",
            "Real Stations",
            "AWS IoT Device SDK · X.509 mutual TLS",
        ),
        (
            "2 · Transport",
            136,
            "Mosquitto · HTTP · tc netem",
            "emulated 4G and degraded uplink",
            "AWS IoT Core",
            "MQTT QoS 0/1 · HTTPS · real cellular link",
        ),
        (
            "Custom",
            246,
            "FastAPI · PostgreSQL",
            "WebSocket broadcast · web dashboard",
            "IoT rule → AWS Lambda",
            "RDS for PostgreSQL · API Gateway WebSocket",
        ),
        (
            "ThingsBoard",
            322,
            "ThingsBoard CE",
            "rule chain · calculated fields",
            "ThingsBoard on Amazon EKS",
            "or ThingsBoard Cloud (SaaS)",
        ),
        (
            "TIG",
            398,
            "Telegraf · InfluxDB · Grafana",
            "1 s batches into InfluxDB 2.7",
            "IoT rule → InfluxDB action",
            "Timestream for InfluxDB · Managed Grafana",
        ),
        (
            "Operational view",
            494,
            "Docker Compose",
            "one laptop · one Backend at a time",
            "Amazon ECS / EKS",
            "CloudWatch · SNS for Alarm notices",
        ),
    ]
    # processing and application: the layers built three times
    s.box(10, 214, 1180, 260, r=20, dash=True)
    s.text(24, 238, "3–4 · Processing + application", size=14, weight=700, fill=p.muted)
    for label, y, local, local_sub, aws, aws_sub in rows:
        backend = 246 <= y <= 398
        s.text(
            40 if backend else 24,
            y + h / 2 + 6,
            label,
            size=17,
            weight=700,
            fill=p.ink if backend else p.text,
        )
        s.pill(lx, y, lw, h, local, sub=local_sub, size=17)
        s.line(lx + lw + 14, y + h / 2, ax - 14, y + h / 2)
        s.pill(ax, y, aw, h, aws, sub=aws_sub, filled=True, size=17)
    return s


def fig_latency(p: Palette) -> Svg:
    s = Svg("latency", 1150, 370, p)
    lanes = [("Station", 60), ("netem", 130), ("Backend", 200), ("bench subscriber", 270)]
    for name, y in lanes:
        s.text(160, y + 5, name, size=16, weight=600, anchor="end")
        s.line(180, y, 1110, y, arrow=False, color=p.guide)
    s.circle(220, 60, 9, fill=p.ink, stroke=False)
    s.text(220, 36, "ts stamped", size=14, weight=700, anchor="middle")
    s.line(226, 66, 380, 126)
    s.add(
        f'<rect x="385" y="118" width="190" height="24" rx="12" fill="{p.soft}" stroke="{p.ink}"/>'
    )
    s.text(480, 135, "delay · jitter · loss", size=13, anchor="middle")
    s.line(580, 136, 690, 196)
    s.add(f'<rect x="695" y="186" width="200" height="28" rx="14" fill="{p.ink}"/>')
    s.text(795, 205, "store → broadcast", size=14, weight=600, fill=p.on_ink, anchor="middle")
    s.line(900, 206, 990, 264)
    s.circle(1000, 270, 9, fill=p.ink, stroke=False)
    s.text(1000, 302, "arrival", size=14, weight=700, anchor="middle")
    s.path("M220,316 L220,326 L1000,326 L1000,316", color=p.ink)
    s.add(f'<rect x="470" y="334" width="290" height="28" rx="14" fill="{p.ink}"/>')
    s.text(
        615,
        353,
        "latency = arrival − ts (same clock)",
        size=14,
        weight=700,
        fill=p.on_ink,
        anchor="middle",
    )
    return s


def fig_matrix(p: Palette) -> Svg:
    """3 Backends x 4 variants x 3 Network Profiles, each cell 3 repetitions: 108 runs."""
    s = Svg("matrix", 1200, 390, p)
    for v, (_, vname) in enumerate(VARIANTS):
        s.text(170, 70 + v * 70 + 33, vname, size=15, weight=600, anchor="end")
    for b, (_, bname) in enumerate(BACKENDS):
        bx = 200 + b * 335
        s.text(bx + 140, 40, bname, size=20, weight=700, anchor="middle")
        for v in range(len(VARIANTS)):
            y = 70 + v * 70
            for pi in range(len(PROFILES)):
                x = bx + 10 + pi * 92
                s.add(
                    f'<rect x="{x}" y="{y}" width="80" height="54" rx="10" fill="{p.soft}" '
                    f'stroke="{p.ink}" stroke-width="1.2" class="cell"/>'
                )
                for r in range(3):
                    s.circle(x + 24 + r * 16, y + 27, 5, fill=p.ink, stroke=False)
        for pi, (_, pname) in enumerate(PROFILES):
            s.text(bx + 10 + pi * 92 + 40, 372, pname, size=13, fill=p.muted, anchor="middle")
    return s


# ---------------------------------------------------------------------------- charts


def bar_chart(
    name: str,
    p: Palette,
    groups: list[str],
    series: list[str],
    data: list[list[float]],
    unit: str,
    *,
    w: int = 1100,
    h: int = 440,
    fmt: str = "{:.0f}",
    top: float | None = None,
) -> Svg:
    """Grouped vertical bars; data[group][series]."""
    s = Svg(name, w, h, p)
    x0, x1, y0, y1 = 80, w - 20, h - 70, 30
    vmax = max(max(r) for r in data)
    top, step = nice_max(top or vmax * 1.08)
    sy = lambda v: y0 - v / top * (y0 - y1)  # noqa: E731
    k = 0.0
    while k <= top + 1e-9:
        s.line(x0, sy(k), x1, sy(k), arrow=False, color=p.guide, width=1)
        s.text(x0 - 10, sy(k) + 5, f"{k:g}", size=13, fill=p.muted, anchor="end")
        k += step
    s.text(x0 - 60, y1 - 14, unit, size=13, fill=p.muted)
    gw = (x1 - x0) / len(groups)
    bw = min(70, gw * 0.75 / len(series))
    for g, gname in enumerate(groups):
        cx = x0 + gw * (g + 0.5)
        s.text(cx, y0 + 28, gname, size=16, weight=600, anchor="middle")
        for i, v in enumerate(data[g]):
            fill, stroke = series_fill(p, i)
            bx = cx - bw * len(series) / 2 + i * bw
            s.add(
                f'<rect x="{bx + 3:.1f}" y="{sy(v):.1f}" width="{bw - 6:.1f}" height="{y0 - sy(v):.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.5" class="bar"/>'
            )
            s.text(bx + bw / 2, sy(v) - 8, fmt.format(v), size=13, weight=600, anchor="middle")
    # legend
    lx = x0
    for i, sname in enumerate(series):
        fill, stroke = series_fill(p, i)
        s.add(
            f'<rect x="{lx}" y="{h - 26}" width="18" height="18" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
        )
        s.text(lx + 26, h - 12, sname, size=15)
        lx += 40 + len(sname) * 9
    return s


def line_chart(
    name: str,
    p: Palette,
    xs: list[int],
    series: list[tuple[str, list[float]]],
    unit: str,
    title: str,
    *,
    w: int = 540,
    h: int = 400,
) -> Svg:
    s = Svg(name, w, h, p)
    x0, x1, y0, y1 = 70, w - 130, h - 80, 64
    vmax = max(max(v) for _, v in series)
    top, step = nice_max(vmax * 1.1)
    sx = lambda i: x0 + i / (len(xs) - 1) * (x1 - x0)  # noqa: E731
    sy = lambda v: y0 - v / top * (y0 - y1)  # noqa: E731
    s.text(x0 - 50, 24, title, size=18, weight=700)
    k = 0.0
    while k <= top + 1e-9:
        s.line(x0, sy(k), x1, sy(k), arrow=False, color=p.guide, width=1)
        s.text(x0 - 10, sy(k) + 5, f"{k:g}", size=12, fill=p.muted, anchor="end")
        k += step
    s.text(x0 - 55, y1 - 14, unit, size=12, fill=p.muted)
    for i, x in enumerate(xs):
        s.text(sx(i), y0 + 24, f"{x}", size=14, weight=600, anchor="middle")
    s.text((x0 + x1) / 2, y0 + 46, "Stations", size=13, fill=p.muted, anchor="middle")
    dashes = ["", ' stroke-dasharray="8 6"', ' stroke-dasharray="2 5"']
    labels = sorted(((sy(v[-1]), j, n) for j, (n, v) in enumerate(series)), reverse=True)
    placed: list[float] = []
    for y, j, n in labels:
        y = min([y] + [q - 22 for q in placed])
        placed.append(y)
        s.add(
            f'<line x1="{x1 + 12}" y1="{y:.1f}" x2="{x1 + 34}" y2="{y:.1f}" stroke="{p.ink}" '
            f'stroke-width="3"{dashes[j]}/>'
        )
        s.text(x1 + 40, y + 5, n, size=14, weight=700)
    for j, (_, vals) in enumerate(series):
        d = " ".join(f"{'M' if i == 0 else 'L'}{sx(i):.1f},{sy(v):.1f}" for i, v in enumerate(vals))
        s.add(f'<path d="{d}" fill="none" stroke="{p.ink}" stroke-width="3"{dashes[j]}/>')
        for i, v in enumerate(vals):
            s.circle(sx(i), sy(v), 5, fill=p.ink if j == 0 else (p.mid if j == 1 else p.soft))
    return s


def chart_latency(p: Palette) -> Svg:
    data = [[value(b, "qos1", pr, "p50 ms") for b, _ in BACKENDS] for pr, _ in PROFILES]
    return bar_chart(
        "chart-latency", p, [n for _, n in PROFILES], [n for _, n in BACKENDS], data, "p50 ms"
    )


def chart_latency_http(p: Palette) -> Svg:
    data = [[value(b, "keepalive", pr, "p50 ms") for b, _ in BACKENDS] for pr, _ in PROFILES]
    return bar_chart(
        "chart-latency-http", p, [n for _, n in PROFILES], [n for _, n in BACKENDS], data, "p50 ms"
    )


def chart_tail(p: Palette) -> Svg:
    """p95 per variant under the degraded profile, Custom Backend: the protocol effect alone."""
    data = [[value(b, v, "degraded", "p95 ms") for b, _ in BACKENDS] for v, _ in VARIANTS]
    return bar_chart(
        "chart-tail",
        p,
        [n for _, n in VARIANTS],
        [n for _, n in BACKENDS],
        data,
        "p95 ms, degraded",
    )


def chart_bytes(p: Palette) -> Svg:
    data = [[value(b, v, "ideal", "B/msg") for b, _ in BACKENDS] for v, _ in VARIANTS]
    return bar_chart(
        "chart-bytes",
        p,
        [n for _, n in VARIANTS],
        [n for _, n in BACKENDS],
        data,
        "bytes / message",
    )


def chart_resources(p: Palette) -> Svg:
    s = Svg("chart-resources", 1100, 380, p)
    items = [
        (n, value(b, "qos1", "ideal", "RAM MiB"), value(b, "qos1", "ideal", "CPU %"))
        for b, n in BACKENDS
    ]
    rmax = 1800
    s.text(20, 30, "RAM (MiB)", size=16, weight=700)
    s.text(620, 30, "CPU (% of one core)", size=16, weight=700)
    for i, (n, ram, cpu) in enumerate(items):
        y = 70 + i * 100
        s.text(20, y + 32, n, size=18, weight=600)
        w = ram / rmax * 380
        s.add(
            f'<rect x="180" y="{y + 8}" width="{w:.1f}" height="38" rx="19" fill="{p.ink}" class="bar"/>'
        )
        s.text(180 + w + 12, y + 33, f"{ram:.0f}", size=16, weight=700)
        w2 = cpu / 40 * 330
        s.add(
            f'<rect x="700" y="{y + 8}" width="{w2:.1f}" height="38" rx="19" fill="{p.mid}" class="bar"/>'
        )
        s.text(700 + w2 + 12, y + 33, f"{cpu:.1f} %", size=16, weight=700)
        s.text(620, y + 32, "", size=1)
    s.text(
        1080,
        368,
        "MQTT QoS 1, ideal, 1 Station, mean of 3 runs",
        size=13,
        fill=p.muted,
        anchor="end",
    )
    return s


def chart_load(p: Palette) -> Svg:
    xs = [1, 10, 50]
    a = line_chart(
        "chart-load-qos1",
        p,
        xs,
        [(n, [value(b, "qos1", "ideal", "p95 ms", k) for k in xs]) for b, n in BACKENDS],
        "p95 ms",
        "MQTT QoS 1",
    )
    return a


def chart_load_http(p: Palette) -> Svg:
    xs = [1, 10, 50]
    return line_chart(
        "chart-load-http",
        p,
        xs,
        [(n, [value(b, "keepalive", "ideal", "p95 ms", k) for k in xs]) for b, n in BACKENDS],
        "p95 ms",
        "HTTP keep-alive",
    )


def chart_load_cpu(p: Palette) -> Svg:
    xs = [1, 10, 50]
    return line_chart(
        "chart-load-cpu",
        p,
        xs,
        [(n, [value(b, "keepalive", "ideal", "CPU %", k) for k in xs]) for b, n in BACKENDS],
        "CPU %",
        "Backend CPU, HTTP keep-alive",
    )


FIGURES: dict[str, Callable[[Palette], Svg]] = {
    "chain": fig_chain,
    "layers": fig_layers,
    "components": fig_components,
    "message": fig_message,
    "severity": fig_severity,
    "trend": fig_trend,
    "spike": fig_spike,
    "custom": fig_custom,
    "thingsboard": fig_thingsboard,
    "tig": fig_tig,
    "custom-v": fig_custom_v,
    "thingsboard-v": fig_thingsboard_v,
    "tig-v": fig_tig_v,
    "cloud": fig_cloud,
    "latency": fig_latency,
    "matrix": fig_matrix,
    "chart-latency": chart_latency,
    "chart-latency-http": chart_latency_http,
    "chart-tail": chart_tail,
    "chart-bytes": chart_bytes,
    "chart-resources": chart_resources,
    "chart-load-qos1": chart_load,
    "chart-load-http": chart_load_http,
    "chart-load-cpu": chart_load_cpu,
}


def main() -> None:
    REPORT_OUT.mkdir(parents=True, exist_ok=True)
    SLIDES_OUT.parent.mkdir(parents=True, exist_ok=True)
    inline: dict[str, str] = {}
    for name, make in FIGURES.items():
        light = make(LIGHT)
        (REPORT_OUT / f"{name}.svg").write_text(light.render())
        inline[name] = light.render()
        dark = make(DARK)
        dark.name = f"{name}-dark"
        inline[f"{name}-dark"] = dark.render()
    SLIDES_OUT.write_text(
        "// Generated by docs/figures/render.py; do not edit.\nwindow.FIGURES = "
        + json.dumps(inline)
        + ";\n"
    )
    print(
        f"{len(FIGURES)} figures → {REPORT_OUT.relative_to(ROOT)}/ and {SLIDES_OUT.relative_to(ROOT)}"
    )


if __name__ == "__main__":
    main()
