import struct
import xml.dom.minidom
from pathlib import Path

import pytest

from bench import cli
from bench.analysis import Latency, Report
from bench.charts import METRICS, bar_chart, load_chart, nice_ceiling, write_charts
from bench.experiment import RESULT, Result, simulator_command
from bench.matrix import Condition, conditions
from bench.pcap import Wire, read_wire
from bench.resources import Sample, parse_size, parse_stats_line, summarize


def tcp_frame(src_port: int, dst_port: int, payload: int = 0, ethertype: int = 0x0800) -> bytes:
    tcp = struct.pack(">HH", src_port, dst_port) + bytes(16 + payload)
    if ethertype == 0x0800:
        ip = bytes([0x45]) + bytes(8) + bytes([6]) + bytes(10)  # IHL 5, protocol 6
    else:
        ip = bytes(6) + bytes([6]) + bytes(33)
    return bytes(12) + struct.pack(">H", ethertype) + ip + tcp


def pcap(frames: list[bytes], order: str = "<") -> bytes:
    head = struct.pack(order + "IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    return head + b"".join(struct.pack(order + "IIII", 0, 0, len(f), len(f)) + f for f in frames)


def test_wire_splits_uplink_and_downlink_by_the_server_port(tmp_path):
    arp = bytes(12) + struct.pack(">H", 0x0806) + bytes(28)
    frames = [
        tcp_frame(40000, 1883, 30),
        tcp_frame(40000, 1883),
        tcp_frame(1883, 40000),
        tcp_frame(40000, 5432, 99),  # not the server's port
        arp,
    ]
    path = tmp_path / "wire.pcap"
    path.write_bytes(pcap(frames))
    wire = read_wire(path, 1883)
    assert wire == Wire(
        uplink_bytes=len(frames[0]) + len(frames[1]),
        downlink_bytes=len(frames[2]),
        uplink_packets=2,
        downlink_packets=1,
    )
    assert wire.total_bytes == wire.uplink_bytes + wire.downlink_bytes


def test_wire_reads_big_endian_files_and_ipv6(tmp_path):
    frames = [tcp_frame(40000, 8000, 5, ethertype=0x86DD)]
    path = tmp_path / "wire.pcap"
    path.write_bytes(pcap(frames, ">"))
    assert read_wire(path, 8000).uplink_packets == 1


def test_wire_refuses_what_is_not_a_pcap(tmp_path):
    path = tmp_path / "wire.pcap"
    path.write_bytes(b"\x0a\x0d\x0d\x0a" + bytes(40))  # pcapng
    with pytest.raises(ValueError, match="pcap"):
        read_wire(path, 1883)


def test_sizes_use_docker_units():
    assert parse_size("46.57MiB") == pytest.approx(46.57 * 1024**2)
    assert parse_size("614kB") == 614_000
    with pytest.raises(ValueError):
        parse_size("lots")


def test_a_docker_stats_line_is_read_through_the_screen_codes():
    line = (
        '\x1b[H{"CPUPerc":"0.24%","MemUsage":"46.5MiB / 15.34GiB","Name":"water-quality-custom-1"}'
        "\x1b[K"
    )
    assert parse_stats_line(line, 5.0) == Sample(
        5.0, "water-quality-custom-1", 0.24, 46.5 * 1024**2
    )
    assert parse_stats_line("\x1b[K", 5.0) is None


def test_resources_add_the_containers_up_inside_the_run_only():
    mib = 1024**2
    samples = [
        Sample(0, "a", 90.0, 900 * mib),  # before the run
        Sample(10, "a", 10.0, 100 * mib),
        Sample(20, "a", 30.0, 200 * mib),
        Sample(10, "b", 5.0, 50 * mib),
        Sample(20, "b", 15.0, 50 * mib),
        Sample(99, "a", 90.0, 900 * mib),  # after
    ]
    resources = summarize(samples, 5, 25)
    assert resources.samples == 4
    assert resources.cpu_percent_mean == pytest.approx(20 + 10)
    assert resources.memory_mib_mean == pytest.approx(150 + 50)
    assert resources.memory_mib_peak == pytest.approx(200 + 50)
    assert resources.containers["a"].cpu_percent_mean == 20
    with pytest.raises(ValueError):
        summarize(samples, 1000, 2000)


def test_the_full_matrix_has_every_backend_variant_profile_and_repetition():
    runs = conditions()
    assert len(runs) == 3 * 4 * 3 * 3
    assert len({c.run_id for c in runs}) == len(runs)
    # A Backend's runs are together, so it is brought up once.
    backends = [c.backend for c in runs]
    assert sum(x != y for x, y in zip(backends, backends[1:], strict=False)) == 2


def test_the_load_test_is_ideal_with_two_variants_and_three_station_counts():
    runs = conditions(("custom",), reps=1, load=True)
    assert {(c.variant, c.stations) for c in runs} == {
        (v, n) for v in ("qos1", "keepalive") for n in (1, 10, 50)
    }
    assert {c.profile for c in runs} == {"ideal"}


@pytest.mark.parametrize(
    ("backend", "protocol", "variant", "service", "port"),
    [
        ("custom", "mqtt", "qos1", "mosquitto", 1883),
        ("custom", "http", "keepalive", "custom", 8000),
        ("tig", "http", "new_connection", "telegraf", 8080),
        ("tig", "mqtt", "qos0", "mosquitto", 1883),
        ("thingsboard", "http", "keepalive", "thingsboard", 8080),
        ("thingsboard", "mqtt", "qos1", "thingsboard", 1883),
    ],
)
def test_a_condition_knows_where_its_traffic_goes(backend, protocol, variant, service, port):
    condition = Condition(backend, protocol, variant, "4g", 1, 2)
    assert (condition.service, condition.server_port) == (service, port)


def test_the_simulator_runs_in_its_container_under_the_profile():
    condition = Condition("custom", "mqtt", "qos1", "degraded", 10, 1)
    command = simulator_command(condition, "sim-x")
    assert command[:5] == ["docker", "compose", "run", "--rm", "--name"]
    assert "NETWORK_PROFILE=degraded" in command
    assert command[command.index("--host") + 1] == "mosquitto"
    assert command[command.index("--run-id") + 1] == condition.run_id
    assert command[command.index("--count") + 1] == "300"


def test_the_simulator_writes_its_sent_log_into_the_runs_dir_through_the_container_mount():
    condition = Condition("custom", "mqtt", "qos1", "4g", 1, 1)

    command = simulator_command(condition, "sim-x", Path("runs/freeze"))

    # ./runs is mounted on /app/runs, the container's working directory being /app.
    assert command[command.index("--runs-dir") + 1] == "runs/freeze"


def test_a_runs_dir_the_simulator_container_cannot_reach_is_refused(tmp_path):
    condition = Condition("custom", "mqtt", "qos1", "4g", 1, 1)

    with pytest.raises(ValueError, match="runs"):
        simulator_command(condition, "sim-x", tmp_path)


def result(backend: str, variant: str, profile: str, rep: int, p95: float, stations: int = 1):
    latency = Latency(count=300, mean=p95 / 2, p50=p95 / 2, p95=p95, p99=p95 * 1.2, max=p95 * 2)
    report = Report(
        backend=backend, protocol="mqtt", variant=variant, network_profile=profile,
        sent=300, held=300, loss=0, loss_percent=0.0, unseen=0, bytes_per_message=90.0,
        latency=latency,
    )  # fmt: skip
    return Result.model_validate(
        {
            "backend": backend, "protocol": "mqtt", "variant": variant,
            "network_profile": profile, "stations": stations, "rep": rep, "rate": 5.0,
            "report": report.model_dump(),
            "wire": {"uplink_bytes": 1, "downlink_bytes": 1, "uplink_packets": 1,
                     "downlink_packets": 1},
            "bytes_on_wire_per_message": 150.0,
            "resources": {"samples": 3, "cpu_percent_mean": 12.0, "memory_mib_mean": 200.0,
                          "memory_mib_peak": 220.0, "containers": {}},
        }
    )  # fmt: skip


def test_nice_ceilings_are_round_and_not_below_the_value():
    for value in (0.3, 7, 12, 180, 4200):
        top, step = nice_ceiling(value)
        assert top >= value
        assert top / step <= 10


def test_bar_chart_is_valid_svg_with_a_bar_per_backend_and_variant():
    results = [
        result(b, v, "ideal", rep, 10 + rep)
        for b in ("custom", "tig")
        for v in ("qos1", "qos0")
        for rep in (1, 2, 3)
    ]
    svg = bar_chart(METRICS[1], "ideal", results)
    xml.dom.minidom.parseString(svg)
    assert svg.count("<title>") == 4
    assert "Custom" in svg and "MQTT QoS 0" in svg
    assert bar_chart(METRICS[1], "degraded", results) is None


def test_load_chart_needs_two_station_counts():
    results = [result("custom", "qos1", "ideal", 1, 10, stations=n) for n in (1, 10)]
    svg = load_chart(METRICS[1], "qos1", results)
    xml.dom.minidom.parseString(svg)
    assert load_chart(METRICS[1], "qos1", results[:1]) is None


def test_charts_are_written_from_the_result_files(tmp_path):
    for backend in ("custom", "tig"):
        run = result(backend, "qos1", "ideal", 1, 20)
        directory = tmp_path / "runs" / f"{backend}-qos1-ideal-s1-r1"
        directory.mkdir(parents=True)
        (directory / RESULT).write_text(run.model_dump_json())
    written = write_charts(tmp_path / "runs", tmp_path / "out")
    assert {p.name for p in written} >= {"latency-p95-ideal.svg", "loss-ideal.svg"}
    assert all(p.read_text().startswith("<svg") for p in written)
    with pytest.raises(ValueError):
        write_charts(tmp_path / "empty", tmp_path / "out")


def test_cli_parses_the_new_commands():
    parser = cli._parser()
    args = parser.parse_args(["run", "--backend", "tig", "--variant", "qos0", "--profile", "4g"])
    assert (args.backend, args.variant, args.profile, args.stations) == ("tig", "qos0", "4g", 1)
    args = parser.parse_args(["matrix", "--backend", "custom", "--load", "--keep-backend"])
    assert args.backend == ["custom"] and args.load and args.keep_backend
