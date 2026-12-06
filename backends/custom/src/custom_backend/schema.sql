-- The Custom Backend's tables. Applied at every start, so each statement must be safe to repeat.

-- One row per Telemetry Message: the Readings of one Station at one instant.
CREATE TABLE IF NOT EXISTS telemetry_message (
    station_id  text             NOT NULL,
    seq         bigint           NOT NULL,
    -- When the Station stamped it (wall-clock time, ADR 0003).
    ts          timestamptz      NOT NULL,
    temperature double precision NOT NULL,  -- °C
    ph          double precision NOT NULL,
    turbidity   double precision NOT NULL,  -- NTU
    -- When this Backend stored it. Not part of the Telemetry Message.
    stored_at   timestamptz      NOT NULL DEFAULT clock_timestamp(),
    -- A resent QoS 1 publish has the same key and is not stored twice. Each run starts again at
    -- seq 0, so seq alone does not identify a message. The order serves a Station's history.
    PRIMARY KEY (station_id, ts, seq)
);

-- One row per Alarm, kept in its current state: a Threshold Alarm's Severity changes in place.
-- At most one active Alarm of each kind per (Station, Parameter): the Alarm rules keep to it.
-- Times are Reading ts, like the Telemetry Message's.
CREATE TABLE IF NOT EXISTS alarm (
    id          uuid        PRIMARY KEY,
    station_id  text        NOT NULL,
    parameter   text        NOT NULL,  -- temperature, ph or turbidity
    kind        text        NOT NULL,  -- threshold or trend
    severity    text        NOT NULL,  -- warning or critical; its last one once cleared
    opened_at   timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL,  -- when the Severity last changed, or the Alarm opened
    cleared_at  timestamptz            -- NULL while active
);
CREATE INDEX IF NOT EXISTS alarm_by_opening ON alarm (opened_at DESC);

-- The current thresholds, as the JSON of contracts.Thresholds: one row, written the first time
-- the Backend starts (from config/thresholds.yaml) and on each change at runtime.
CREATE TABLE IF NOT EXISTS thresholds (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    document jsonb   NOT NULL
);
