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
