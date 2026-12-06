"""SVG charts from the runs' `result.json`, for the report and the slides.

Plain SVG written by hand, with no plotting library: the files are small, they scale, and the
report (Typst) and the slides (reveal.js) both take them as they are. One chart per metric and
Network Profile, with a group of bars per protocol variant and one bar per Backend; the load
test gets a line chart per metric and variant, over the number of Stations. Each value is the
mean of the repetitions, with a whisker from the smallest to the largest.
"""

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from bench.experiment import RESULT, Result

# Distinguishable in colour-blind vision and on white; the same Backend has the same colour in
# every chart.
BACKEND_COLORS = {"thingsboard": "#1f6fb4", "custom": "#d9822b", "tig": "#4a9d6b"}
BACKEND_NAMES = {"thingsboard": "ThingsBoard", "custom": "Custom", "tig": "TIG"}
VARIANT_NAMES = {
    "qos1": "MQTT QoS 1",
    "qos0": "MQTT QoS 0",
    "keepalive": "HTTP keep-alive",
    "new_connection": "HTTP new connection",
}
VARIANT_ORDER = list(VARIANT_NAMES)
PROFILE_ORDER = ["ideal", "4g", "degraded"]
INK, GRID = "#222222", "#dddddd"
FONT = "font-family='DejaVu Sans, Helvetica, Arial, sans-serif'"


@dataclass(frozen=True)
class Metric:
    slug: str
    title: str
    unit: str
    value: Callable[[Result], float | None]


METRICS = [
    Metric("latency-p50", "End-to-end Latency, median", "ms", lambda r: r.report.latency.p50),
    Metric(
        "latency-p95", "End-to-end Latency, 95th percentile", "ms", lambda r: r.report.latency.p95
    ),
    Metric(
        "latency-p99", "End-to-end Latency, 99th percentile", "ms", lambda r: r.report.latency.p99
    ),
    Metric("loss", "Loss", "%", lambda r: r.report.loss_percent),
    Metric(
        "bytes", "Bytes on the wire per message", "bytes", lambda r: r.bytes_on_wire_per_message
    ),
    Metric("cpu", "Backend CPU", "% of a core", lambda r: r.resources.cpu_percent_mean),
    Metric("memory", "Backend RAM", "MiB", lambda r: r.resources.memory_mib_mean),
]


def load_results(runs_dir: Path) -> list[Result]:
    return [
        Result.model_validate_json(path.read_text(encoding="utf-8"))
        for path in sorted(runs_dir.glob(f"*/{RESULT}"))
    ]


@dataclass(frozen=True)
class Stat:
    mean: float
    low: float
    high: float


def stat_of(values: list[float]) -> Stat | None:
    if not values:
        return None
    return Stat(sum(values) / len(values), min(values), max(values))


def nice_ceiling(value: float) -> tuple[float, float]:
    """A round axis top at or above `value`, and the tick step (4 to 5 ticks)."""
    if value <= 0:
        return 1.0, 0.25
    exponent = math.floor(math.log10(value))
    for mantissa, step in (
        (1, 0.2),
        (1.5, 0.5),
        (2, 0.5),
        (2.5, 0.5),
        (3, 1),
        (4, 1),
        (5, 1),
        (8, 2),
        (10, 2),
    ):
        top = mantissa * 10**exponent
        if top >= value:
            return top, step * 10**exponent
    return 10 ** (exponent + 1), 2 * 10**exponent


def _number(value: float) -> str:
    if value >= 100:
        return f"{value:.0f}"
    if value >= 10:
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _frame(width: int, height: int, title: str, body: list[str]) -> str:
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {width} {height}' "
        f"width='{width}' height='{height}' role='img' aria-label='{escape(title)}' "
        f"{FONT} font-size='12' fill='{INK}'>\n"
        f"<rect width='{width}' height='{height}' fill='white'/>\n" + "\n".join(body) + "\n</svg>\n"
    )


def _axis(left: int, top: int, plot_w: int, plot_h: int, ceiling: float, step: float, unit: str):
    parts = []
    tick = 0.0
    while tick <= ceiling + step / 1000:
        y = top + plot_h - plot_h * tick / ceiling
        parts.append(
            f"<line x1='{left}' x2='{left + plot_w}' y1='{y:.1f}' y2='{y:.1f}' stroke='{GRID}'/>"
        )
        parts.append(
            f"<text x='{left - 6}' y='{y + 4:.1f}' text-anchor='end'>{_number(tick)}</text>"
        )
        tick += step
    parts.append(
        f"<text x='14' y='{top + plot_h / 2:.0f}' text-anchor='middle' "
        f"transform='rotate(-90 14 {top + plot_h / 2:.0f})'>{escape(unit)}</text>"
    )
    return parts


def _legend(x: int, y: int, names: dict[str, str], colors: dict[str, str], keys: list[str]):
    parts, cursor = [], x
    for key in keys:
        parts.append(
            f"<rect x='{cursor}' y='{y - 9}' width='12' height='12' fill='{colors[key]}'/>"
        )
        parts.append(f"<text x='{cursor + 17}' y='{y + 1}'>{escape(names[key])}</text>")
        cursor += 17 + 7 * len(names[key]) + 22
    return parts


def bar_chart(metric: Metric, profile: str, results: list[Result]) -> str | None:
    """Groups of bars: variant, then Backend. None if no run matches."""
    cells: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in results:
        value = metric.value(r)
        if r.network_profile == profile and r.stations == 1 and value is not None:
            cells[(r.variant, r.backend)].append(value)
    variants = [v for v in VARIANT_ORDER if any(k[0] == v for k in cells)]
    backends = [b for b in BACKEND_COLORS if any(k[1] == b for k in cells)]
    if not cells:
        return None
    stats = {key: stat_of(values) for key, values in cells.items()}
    ceiling, step = nice_ceiling(max(s.high for s in stats.values() if s))
    width, height, left, top, bottom = 760, 380, 64, 52, 70
    plot_w, plot_h = width - left - 20, height - top - bottom
    group_w = plot_w / len(variants)
    bar_w = min(44.0, group_w * 0.8 / len(backends))
    title = f"{metric.title}, {profile} network"
    body = [f"<text x='{left}' y='24' font-size='15' font-weight='bold'>{escape(title)}</text>"]
    body += _legend(left, 42, BACKEND_NAMES, BACKEND_COLORS, backends)
    body += _axis(left, top, plot_w, plot_h, ceiling, step, metric.unit)
    for g, variant in enumerate(variants):
        origin = left + g * group_w + (group_w - bar_w * len(backends)) / 2
        for b, backend in enumerate(backends):
            stat = stats.get((variant, backend))
            if stat is None:
                continue
            x = origin + b * bar_w
            h = plot_h * stat.mean / ceiling
            body.append(
                f"<rect x='{x + 2:.1f}' y='{top + plot_h - h:.1f}' width='{bar_w - 4:.1f}' "
                f"height='{h:.1f}' fill='{BACKEND_COLORS[backend]}'>"
                f"<title>{BACKEND_NAMES[backend]}, {VARIANT_NAMES[variant]}: {_number(stat.mean)} "
                f"{escape(metric.unit)} (min {_number(stat.low)}, max {_number(stat.high)})"
                "</title></rect>"
            )
            cx = x + bar_w / 2
            lo = top + plot_h - plot_h * stat.low / ceiling
            hi = top + plot_h - plot_h * stat.high / ceiling
            body.append(
                f"<path d='M{cx:.1f} {lo:.1f}V{hi:.1f}M{cx - 4:.1f} {lo:.1f}h8"
                f"M{cx - 4:.1f} {hi:.1f}h8' "
                f"stroke='{INK}' fill='none'/>"
            )
            body.append(
                f"<text x='{cx:.1f}' y='{hi - 4:.1f}' text-anchor='middle' font-size='10'>"
                f"{_number(stat.mean)}</text>"
            )
        body.append(
            f"<text x='{left + (g + 0.5) * group_w:.1f}' y='{top + plot_h + 20}' "
            f"text-anchor='middle'>{escape(VARIANT_NAMES[variant])}</text>"
        )
    body.append(
        f"<text x='{left}' y='{height - 12}' font-size='10' fill='#666666'>"
        "mean of the repetitions, whiskers from smallest to largest</text>"
    )
    return _frame(width, height, title, body)


def load_chart(metric: Metric, variant: str, results: list[Result]) -> str | None:
    """Lines over the number of Stations, one per Backend, on the ideal network."""
    cells: dict[tuple[str, int], list[float]] = defaultdict(list)
    for r in results:
        value = metric.value(r)
        if r.variant == variant and r.network_profile == "ideal" and value is not None:
            cells[(r.backend, r.stations)].append(value)
    stations = sorted({k[1] for k in cells})
    backends = [b for b in BACKEND_COLORS if any(k[0] == b for k in cells)]
    if len(stations) < 2:
        return None
    stats = {key: stat_of(values) for key, values in cells.items()}
    ceiling, step = nice_ceiling(max(s.high for s in stats.values() if s))
    width, height, left, top, bottom = 560, 360, 64, 52, 60
    plot_w, plot_h = width - left - 30, height - top - bottom
    # Evenly spaced: 1, 10 and 50 Stations on a linear axis would crowd the first two.
    xs = {n: left + 20 + (plot_w - 40) * i / (len(stations) - 1) for i, n in enumerate(stations)}
    title = f"{metric.title}, {VARIANT_NAMES[variant]}, by number of Stations"
    body = [f"<text x='{left}' y='24' font-size='15' font-weight='bold'>{escape(title)}</text>"]
    body += _legend(left, 42, BACKEND_NAMES, BACKEND_COLORS, backends)
    body += _axis(left, top, plot_w, plot_h, ceiling, step, metric.unit)
    for n in stations:
        body.append(
            f"<text x='{xs[n]:.1f}' y='{top + plot_h + 20}' text-anchor='middle'>{n}</text>"
        )
    body.append(
        f"<text x='{left + plot_w / 2:.0f}' y='{top + plot_h + 40}' "
        "text-anchor='middle'>Stations</text>"
    )
    for backend in backends:
        points = [(xs[n], stats[(backend, n)]) for n in stations if stats.get((backend, n))]
        y = lambda v: top + plot_h - plot_h * v / ceiling  # noqa: E731
        path = " ".join(
            f"{'M' if i == 0 else 'L'}{x:.1f} {y(s.mean):.1f}" for i, (x, s) in enumerate(points)
        )
        body.append(
            f"<path d='{path}' stroke='{BACKEND_COLORS[backend]}' stroke-width='2.5' fill='none'/>"
        )
        for x, s in points:
            body.append(
                f"<circle cx='{x:.1f}' cy='{y(s.mean):.1f}' r='4' fill='{BACKEND_COLORS[backend]}'>"
                f"<title>{BACKEND_NAMES[backend]}: {_number(s.mean)} "
                f"{escape(metric.unit)}</title></circle>"
            )
    return _frame(width, height, title, body)


def write_charts(runs_dir: Path, out_dir: Path) -> list[Path]:
    results = load_results(runs_dir)
    if not results:
        raise ValueError(f"no {RESULT} under {runs_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def save(name: str, svg: str | None) -> None:
        if svg is not None:
            path = out_dir / f"{name}.svg"
            path.write_text(svg, encoding="utf-8")
            written.append(path)

    for metric in METRICS:
        for profile in PROFILE_ORDER:
            save(f"{metric.slug}-{profile}", bar_chart(metric, profile, results))
        for variant in ("qos1", "keepalive"):
            save(f"load-{metric.slug}-{variant}", load_chart(metric, variant, results))
    return written
