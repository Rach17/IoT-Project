import pytest

from bench.analysis import Arrival, analyze, percentile
from contracts import SentRecord

T0 = 1_800_000_000_000


def sent(seq: int, *, station="st-01", ok=True) -> SentRecord:
    return SentRecord(
        station_id=station,
        seq=seq,
        ts=T0 + seq * 200,
        backend="custom",
        protocol="mqtt",
        variant="qos1",
        network_profile="ideal",
        bytes=100,
        ok=ok,
        error=None if ok else "timeout",
    )


def arrival(seq: int, delay: float, station="st-01") -> Arrival:
    return Arrival(station, seq, T0 + seq * 200, T0 + seq * 200 + delay)


def test_percentile_is_nearest_rank():
    values = [float(n) for n in range(1, 101)]
    assert [percentile(values, p) for p in (50, 95, 99, 100)] == [50, 95, 99, 100]
    assert percentile([7.0], 99) == 7.0


def test_latency_percentiles_and_no_loss():
    records = [sent(n) for n in range(100)]
    arrivals = [arrival(n, n + 1) for n in range(100)]
    report = analyze(records, arrivals, {a.key for a in arrivals})
    assert (report.sent, report.held, report.loss, report.unseen) == (100, 100, 0, 0)
    assert (report.latency.p50, report.latency.p95, report.latency.max) == (50, 95, 100)
    assert report.bytes_per_message == 100


def test_loss_counts_the_end_of_a_run_which_gaps_in_seq_miss():
    records = [sent(n) for n in range(10)]
    held = {("st-01", n, T0 + n * 200) for n in range(7)}  # 7, 8 and 9 were never stored
    report = analyze(records, [arrival(n, 5) for n in range(7)], held)
    assert (report.loss, report.loss_percent) == (3, 30.0)


def test_loss_ignores_ok_in_the_sent_log():
    # A send logged as failed that arrived is not lost; the one logged ok that did not, is.
    records = [sent(0, ok=False), sent(1)]
    report = analyze(records, [arrival(0, 5)], {("st-01", 0, T0)})
    assert report.loss == 1


def test_another_runs_message_with_the_same_seq_is_not_this_ones():
    stale = Arrival("st-01", 0, T0 - 60_000, T0 - 59_000)
    report = analyze([sent(0)], [stale], {stale.key})
    assert (report.held, report.loss, report.latency.count) == (0, 1, 0)


def test_loss_is_by_station_and_seq_across_stations():
    records = [sent(0, station="st-01"), sent(0, station="st-02")]
    report = analyze(records, [], {("st-01", 0, T0)})
    assert (report.sent, report.loss) == (2, 1)


def test_the_first_arrival_counts():
    arrivals = [arrival(0, 10), arrival(0, 900)]
    report = analyze([sent(0)], arrivals, {arrivals[0].key})
    assert (report.latency.count, report.latency.max) == (1, 10)


def test_held_but_not_seen_live_is_unseen_not_lost():
    report = analyze([sent(0)], [], {("st-01", 0, T0)})
    assert (report.loss, report.unseen, report.latency.p50) == (0, 1, None)


def test_empty_sent_log_is_refused():
    with pytest.raises(ValueError):
        analyze([], [], set())
