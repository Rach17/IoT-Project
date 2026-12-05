"""Canonical Telemetry Message, thresholds and conventions shared by every component."""

from contracts import routes
from contracts.sent_log import SentRecord, sent_log_path
from contracts.telemetry import TelemetryMessage
from contracts.thresholds import (
    Parameter,
    Severity,
    Thresholds,
    check_acceleration_factor,
    classify,
    exceeds_trend_rate,
    load_thresholds,
    trend_window_seconds,
)

__all__ = [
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
    "trend_window_seconds",
]
