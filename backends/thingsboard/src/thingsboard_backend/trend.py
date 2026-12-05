"""The calculated fields that raise Trend Alarms, two per Parameter, on the Station device profile.

The first computes the slope of ADR 0006 and stores it as telemetry, `<parameter>_trend`, in
physical units per hour, signed, so the dashboard can show it. It stores nothing when the window
is less than 80 % full, so an active Trend Alarm keeps its state. The second keeps one Trend Alarm
per Station and Parameter: Warning while the slope's size exceeds the Customer's
`<parameter>_trend_per_hour`, cleared when a slope no longer does.

Threshold Alarms are not calculated fields: ThingsBoard's alarm rules never lower an active
Alarm's Severity, so the Station rule chain keeps them (`rule-chains/station.json`).
"""

from contracts import Parameter

# The most values a rolling argument holds, which the default tenant profile allows (ADR 0006).
MAX_READINGS = 1000

# Least squares over the Readings of one Parameter whose ts lies in the window, which ends at the
# newest Reading (ADR 0006). TBEL: read the rolling argument with foreach, not .values or .size().
SLOPE_SCRIPT = """\
var windowMs = trend_window_minutes * 60000.0 / acceleration_factor;
// A Long, as ts is: TBEL fixes a variable's type when it is first assigned.
var newest = 0L;
foreach (reading : readings) {
    if (reading.ts > newest) { newest = reading.ts; }
}
var start = newest - windowMs;
var oldest = newest;
foreach (reading : readings) {
    if (reading.ts >= start && reading.ts < oldest) { oldest = reading.ts; }
}
// Less than 80 % of the window covered: no slope, and an active Trend Alarm keeps its state.
if (newest - oldest < 0.8 * windowMs) { return {}; }
var n = 0;
var sx = 0.0;
var sy = 0.0;
var sxx = 0.0;
var sxy = 0.0;
foreach (reading : readings) {
    if (reading.ts >= start) {
        var x = (reading.ts - oldest) / 1000.0;
        var y = reading.value * 1.0;
        n = n + 1;
        sx = sx + x;
        sy = sy + y;
        sxx = sxx + x * x;
        sxy = sxy + x * y;
    }
}
var denominator = n * sxx - sx * sx;
if (denominator == 0) { return {}; }
var perSecond = (n * sxy - sx * sy) / denominator;
return {"OUTPUT": perSecond * 3600.0 / acceleration_factor};
"""


def trend_key(parameter: Parameter) -> str:
    """The telemetry key of a Parameter's slope, in physical units per hour."""
    return f"{parameter}_trend"


def alarm_type(parameter: Parameter) -> str:
    return f"{parameter} trend"


def _customer_attribute(key: str) -> dict:
    return {
        "refDynamicSourceConfiguration": {"type": "CURRENT_OWNER"},
        "refEntityKey": {"key": key, "type": "ATTRIBUTE", "scope": "SERVER_SCOPE"},
    }


def _tbel_rule(expression: str) -> dict:
    return {
        "condition": {"type": "SIMPLE", "expression": {"type": "TBEL", "expression": expression}}
    }


def slope_field(parameter: Parameter, *, window_minutes: float) -> dict:
    """The calculated field that stores a Parameter's slope.

    Its rolling argument covers the window at an Acceleration Factor of 1, the longest it can be;
    the script narrows it to the current factor, so a change of factor needs no new field.
    """
    return {
        "type": "SCRIPT",
        "name": f"{parameter} slope",
        "configuration": {
            "type": "SCRIPT",
            "arguments": {
                "readings": {
                    "refEntityKey": {"key": str(parameter), "type": "TS_ROLLING"},
                    "limit": MAX_READINGS,
                    "timeWindow": round(window_minutes * 60_000),
                },
                "trend_window_minutes": _customer_attribute("trend_window_minutes"),
                "acceleration_factor": _customer_attribute("acceleration_factor"),
            },
            "expression": SLOPE_SCRIPT.replace("OUTPUT", trend_key(parameter)),
            "output": {
                "type": "TIME_SERIES",
                "decimalsByDefault": None,
                "strategy": {
                    "type": "IMMEDIATE",
                    # ThingsBoard's defaults, stated so that provisioning sees an unchanged
                    # field as unchanged and keeps its window.
                    "ttl": 0,
                    "saveTimeSeries": True,
                    "saveLatest": True,
                    "sendWsUpdate": True,
                    # So that the Trend Alarm field sees each new slope.
                    "processCfs": True,
                },
            },
        },
    }


def alarm_field(parameter: Parameter) -> dict:
    """The calculated field that opens and clears a Parameter's Trend Alarm, always a Warning."""
    return {
        "type": "ALARM",
        "name": alarm_type(parameter),
        "configuration": {
            "type": "ALARM",
            "arguments": {
                "trend": {"refEntityKey": {"key": trend_key(parameter), "type": "TS_LATEST"}},
                "rate": _customer_attribute(f"{parameter}_trend_per_hour"),
            },
            # Rising or falling, compared with > (ADR 0003).
            "createRules": {"WARNING": _tbel_rule("return Math.abs(trend) > rate;")},
            "clearRule": _tbel_rule("return Math.abs(trend) <= rate;"),
            # ThingsBoard's defaults, stated for the same reason as the slope's ttl.
            "propagate": False,
            "propagateToOwner": False,
            "propagateToTenant": False,
        },
    }


def trend_fields(*, window_minutes: float) -> list[dict]:
    """Every Trend Alarm calculated field, without the profile they belong to."""
    fields = []
    for parameter in Parameter:
        fields += [slope_field(parameter, window_minutes=window_minutes), alarm_field(parameter)]
    return fields
