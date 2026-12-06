"""Canonical Telemetry Message, thresholds and conventions shared by every component."""

from contracts import routes
from contracts.sent_log import (
    VARIANTS,
    Backend,
    NetworkProfile,
    Protocol,
    SentRecord,
    Variant,
    sent_log_path,
)
from contracts.telemetry import TelemetryMessage, station_ids
from contracts.thresholds import (
    Parameter,
    Severity,
    Thresholds,
    check_acceleration_factor,
    classify,
    exceeds_trend_rate,
    load_thresholds,
    trend_rate_per_hour,
    trend_window_seconds,
)

__all__ = [
    "VARIANTS",
    "Backend",
    "NetworkProfile",
    "Protocol",
    "Variant",
    "Parameter",
    "SentRecord",
    "Severity",
    "TelemetryMessage",
    "Thresholds",
    "check_acceleration_factor",
    "classify",
    "exceeds_trend_rate",
    "load_thresholds",
    "routes",
    "sent_log_path",
    "station_ids",
    "trend_rate_per_hour",
    "trend_window_seconds",
]
