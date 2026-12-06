"""Grafana's provisioned Alarm rules and dashboard, written from the starting thresholds.

Grafana cannot read `config/thresholds.yaml`, so this module renders the files it provisions
(`backends/tig/grafana/provisioning/`) and a test fails when they are stale. Regenerate them with
`uv run python -m tig_backend.grafana`.

Threshold Alarms: one alert rule per Parameter. Its Flux query gives each Station's newest Reading
a level (0 Compliant, 1 Warning, 2 Critical), so one Station has one alert instance whatever its
Severity, which moves up and down within it (ADR 0003). Trend Alarms: one rule per Parameter, whose
Flux query is the least-squares slope of ADR 0006.

Grafana reads no environment variables in Alarm rules or dashboards, so these hold the tokens
`@ACCELERATION_FACTOR@` and `@INFLUXDB_BUCKET@`, which the Grafana container's start-up command
replaces with the values of `.env` in a copy of the provisioning directory.
"""

import json
from pathlib import Path

import yaml

from contracts import Parameter, Thresholds, load_thresholds
from contracts.thresholds import Band

DATASOURCE_UID = "influxdb"
FOLDER = "Water quality"
EVALUATION_INTERVAL = "10s"  # The shortest Grafana accepts (ADR 0006)
# Tokens, filled in from the environment when the Grafana container starts (see docker-compose.yml):
# Grafana expands variables in datasource files, but not in Alarm rules or dashboards.
BUCKET = "@INFLUXDB_BUCKET@"
UNITS = {Parameter.TEMPERATURE: "°C", Parameter.PH: "pH", Parameter.TURBIDITY: "NTU"}

# How far back to look for a Station's newest Reading. A Station silent for longer keeps its Alarm's
# state, it does not clear it.
LATEST_LOOKBACK_SECONDS = 300

GRAFANA_UNITS = {
    Parameter.TEMPERATURE: "celsius",
    Parameter.PH: "none",
    Parameter.TURBIDITY: "suffix: NTU",
}
LEVELS = {"compliant": 0.0, "warning": 1.0, "critical": 2.0}


def _crossed(band: Band) -> str:
    """Flux condition for a value that has gone past the Band: strict, so a value exactly on a
    threshold has not crossed it."""
    conditions = []
    if band.below is not None:
        conditions.append(f"r._value < {band.below!r}")
    if band.above is not None:
        conditions.append(f"r._value > {band.above!r}")
    return " or ".join(conditions)


def severity_query(parameter: Parameter, thresholds: Thresholds) -> str:
    """Flux: the level of each Station's newest Reading of one Parameter."""
    t = thresholds.of(parameter)
    return f"""from(bucket: "{BUCKET}")
  |> range(start: -{LATEST_LOOKBACK_SECONDS}s)
  |> filter(fn: (r) => r._measurement == "reading" and r._field == "{parameter}")
  |> group(columns: ["station_id"])
  |> last()
  |> map(fn: (r) => ({{
      station_id: r.station_id,
      _time: r._time,
      _value: if {_crossed(t.critical)} then {LEVELS["critical"]!r}
        else if {_crossed(t.warning)} then {LEVELS["warning"]!r}
        else {LEVELS["compliant"]!r},
    }}))"""


def trend_query(parameter: Parameter, thresholds: Thresholds) -> str:
    """Flux: the size of the least-squares slope of each Station's Readings in the window, in
    physical units per hour (ADR 0006). A Station whose Readings span less than 80 % of the window
    gives no row, so its Trend Alarm keeps its state."""
    window_ns = thresholds.trend_window_minutes * 60 * 1e9
    return f"""acceleration = float(v: "@ACCELERATION_FACTOR@")
windowNs = int(v: {window_ns!r} / acceleration)
windowStart = time(v: int(v: now()) - windowNs)
windowSeconds = float(v: windowNs) / 1000000000.0

from(bucket: "{BUCKET}")
  |> range(start: windowStart)
  |> filter(fn: (r) => r._measurement == "reading" and r._field == "{parameter}")
  |> map(fn: (r) => ({{r with x: float(v: int(v: r._time) - int(v: windowStart)) / 1000000000.0}}))
  |> group(columns: ["station_id"])
  |> reduce(
      identity: {{n: 0.0, sx: 0.0, sy: 0.0, sxx: 0.0, sxy: 0.0,
          first: 1000000000000.0, last: -1000000000000.0}},
      fn: (r, accumulator) => ({{
          n: accumulator.n + 1.0,
          sx: accumulator.sx + r.x,
          sy: accumulator.sy + r._value,
          sxx: accumulator.sxx + r.x * r.x,
          sxy: accumulator.sxy + r.x * r._value,
          first: if r.x < accumulator.first then r.x else accumulator.first,
          last: if r.x > accumulator.last then r.x else accumulator.last,
      }}),
  )
  |> filter(fn: (r) => r.last - r.first >= 0.8 * windowSeconds)
  |> map(fn: (r) => {{
      perSecond = (r.n * r.sxy - r.sx * r.sy) / (r.n * r.sxx - r.sx * r.sx)
      slope = perSecond * 3600.0 / acceleration
      return {{
          station_id: r.station_id,
          _time: now(),
          _value: if slope < 0.0 then -slope else slope,
      }}
  }})"""


def _rule(
    *, uid: str, title: str, query: str, limit: float, annotations: dict, labels: dict
) -> dict:
    return {
        "uid": uid,
        "title": title,
        "condition": "C",
        "data": [
            {
                "refId": "A",
                "relativeTimeRange": {"from": LATEST_LOOKBACK_SECONDS, "to": 0},
                "datasourceUid": DATASOURCE_UID,
                "model": {"refId": "A", "query": query, "intervalMs": 1000, "maxDataPoints": 43200},
            },
            {
                "refId": "B",
                "datasourceUid": "__expr__",
                "model": {
                    "refId": "B",
                    "type": "reduce",
                    "expression": "A",
                    "reducer": "last",
                    "datasource": {"type": "__expr__", "uid": "__expr__"},
                },
            },
            {
                "refId": "C",
                "datasourceUid": "__expr__",
                "model": {
                    "refId": "C",
                    "type": "threshold",
                    "expression": "B",
                    "conditions": [{"evaluator": {"type": "gt", "params": [limit]}}],
                    "datasource": {"type": "__expr__", "uid": "__expr__"},
                },
            },
        ],
        # A Station that sends nothing keeps its Alarm as it was: the minimum-fill rule of ADR 0006
        # needs it, and so does a Backend that is told nothing (ADR 0003).
        "noDataState": "KeepLast",
        "execErrState": "KeepLast",
        "missingSeriesEvalsToResolve": 100000,
        "for": "0s",
        "annotations": annotations,
        "labels": labels,
    }


def threshold_rule(parameter: Parameter, thresholds: Thresholds) -> dict:
    return _rule(
        uid=f"{parameter}-threshold",
        title=f"{parameter} threshold",
        query=severity_query(parameter, thresholds),
        limit=0.0,  # Any level above Compliant
        annotations={
            "summary": f"{parameter} of {{{{ $labels.station_id }}}} is off its range",
            # The reduced level of the Station's newest Reading: 1 Warning, 2 Critical.
            "severity": "{{ if gt $values.B.Value 1.5 }}critical{{ else }}warning{{ end }}",
        },
        labels={"kind": "threshold", "parameter": str(parameter)},
    )


def trend_rule(parameter: Parameter, thresholds: Thresholds) -> dict:
    return _rule(
        uid=f"{parameter}-trend",
        title=f"{parameter} trend",
        query=trend_query(parameter, thresholds),
        limit=thresholds.of(parameter).trend_per_hour,
        annotations={
            "summary": f"{parameter} of {{{{ $labels.station_id }}}} is changing too fast",
            "severity": "warning",
            "slope_per_hour": "{{ $values.B.Value }}",
        },
        labels={"kind": "trend", "parameter": str(parameter)},
    )


def rules_file(thresholds: Thresholds) -> dict:
    def group(name: str, rules: list[dict]) -> dict:
        return {
            "orgId": 1,
            "name": name,
            "folder": FOLDER,
            "interval": EVALUATION_INTERVAL,
            "rules": rules,
        }

    return {
        "apiVersion": 1,
        "groups": [
            group("Threshold Alarms", [threshold_rule(p, thresholds) for p in Parameter]),
            group("Trend Alarms", [trend_rule(p, thresholds) for p in Parameter]),
        ],
    }


def _steps(parameter: Parameter, thresholds: Thresholds) -> list[dict]:
    """Colour steps of a panel, so that the thresholds are visible on the graph."""
    t = thresholds.of(parameter)
    green, yellow, red = "green", "yellow", "red"
    steps: list[tuple[float | None, str]] = []
    if t.critical.below is not None:
        steps.append((None, red))
        steps.append((t.critical.below, yellow))
        steps.append((t.warning.below, green))
    else:
        steps.append((None, green))
    if t.warning.above is not None:
        steps.append((t.warning.above, yellow))
        steps.append((t.critical.above, red))
    return [{"value": value, "color": color} for value, color in steps]


def _stations_filter() -> str:
    return "contains(value: r.station_id, set: ${station:json})"


def dashboard(thresholds: Thresholds) -> dict:
    datasource = {"type": "influxdb", "uid": DATASOURCE_UID}
    panels: list[dict] = []
    y = 0
    for index, parameter in enumerate(Parameter):
        unit = UNITS[parameter]
        panels.append(
            {
                "id": index + 1,
                "type": "timeseries",
                "title": f"{parameter.value.capitalize()} ({unit})",
                "datasource": datasource,
                "gridPos": {"x": 0, "y": y, "w": 16, "h": 8},
                "targets": [
                    {
                        "refId": "A",
                        "datasource": datasource,
                        "query": f"""from(bucket: "{BUCKET}")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "reading" and r._field == "{parameter}")
  |> filter(fn: (r) => {_stations_filter()})
  |> group(columns: ["station_id"])
  |> aggregateWindow(every: v.windowInterval, fn: last, createEmpty: false)
  |> keep(columns: ["_time", "_value", "station_id"])""",
                    }
                ],
                "fieldConfig": {
                    "defaults": {
                        "unit": "none",
                        "custom": {"thresholdsStyle": {"mode": "line+area"}, "lineWidth": 1},
                        "thresholds": {"mode": "absolute", "steps": _steps(parameter, thresholds)},
                    },
                    "overrides": [],
                },
                "options": {"legend": {"displayMode": "list", "placement": "bottom"}},
            }
        )
        panels.append(
            {
                "id": index + 11,
                "type": "stat",
                "title": f"{parameter.value.capitalize()}, newest Reading",
                "datasource": datasource,
                "gridPos": {"x": 16, "y": y, "w": 8, "h": 8},
                "targets": [
                    {
                        "refId": "A",
                        "datasource": datasource,
                        "query": f"""from(bucket: "{BUCKET}")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r._measurement == "reading" and r._field == "{parameter}")
  |> filter(fn: (r) => {_stations_filter()})
  |> group(columns: ["station_id"])
  |> last()
  |> keep(columns: ["_time", "_value", "station_id"])""",
                    }
                ],
                "fieldConfig": {
                    "defaults": {
                        "unit": GRAFANA_UNITS[parameter],
                        "decimals": 2,
                        "color": {"mode": "thresholds"},
                        "thresholds": {"mode": "absolute", "steps": _steps(parameter, thresholds)},
                    },
                    "overrides": [],
                },
                "options": {"colorMode": "background", "reduceOptions": {"calcs": ["lastNotNull"]}},
            }
        )
        y += 8
    panels.append(
        {
            "id": 20,
            "type": "alertlist",
            "title": "Alarms",
            "gridPos": {"x": 0, "y": y, "w": 24, "h": 10},
            "options": {
                "viewMode": "list",
                "groupMode": "default",
                "maxItems": 50,
                "sortOrder": 1,
                "showInstances": True,
                "stateFilter": {"firing": True, "pending": True, "noData": False, "normal": False},
                "alertInstanceLabelFilter": "",
                "folder": {"title": FOLDER},
            },
        }
    )
    return {
        "uid": "water-quality",
        "title": "Water quality",
        "tags": ["water-quality"],
        "timezone": "browser",
        "schemaVersion": 41,
        "refresh": "5s",
        "time": {"from": "now-15m", "to": "now"},
        "templating": {
            "list": [
                {
                    "name": "station",
                    "type": "query",
                    "label": "Station",
                    "datasource": datasource,
                    "query": f"""import "influxdata/influxdb/schema"
schema.tagValues(bucket: "{BUCKET}", tag: "station_id")""",
                    "refresh": 2,
                    "includeAll": True,
                    "multi": True,
                    "current": {"selected": True, "text": ["All"], "value": ["$__all"]},
                }
            ]
        },
        "panels": panels,
    }


class _Dumper(yaml.SafeDumper):
    pass


def _multiline_as_block(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    # Flux reads better as a block than as one line full of \n.
    style = "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


_Dumper.add_representer(str, _multiline_as_block)


def _yaml(document: dict) -> str:
    return yaml.dump(document, Dumper=_Dumper, sort_keys=False, width=100, allow_unicode=True)


def render(thresholds: Thresholds) -> dict[str, str]:
    """Every generated file, by path under `backends/tig/grafana/provisioning/`."""
    return {
        "alerting/alarms.yaml": _yaml(rules_file(thresholds)),
        "dashboards/water-quality.json": json.dumps(dashboard(thresholds), indent=2) + "\n",
    }


def main() -> None:
    root = Path(__file__).resolve().parents[2] / "grafana" / "provisioning"
    thresholds = load_thresholds(Path(__file__).resolve().parents[4] / "config" / "thresholds.yaml")
    for name, content in render(thresholds).items():
        (root / name).write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
