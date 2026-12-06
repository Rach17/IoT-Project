"""Backend CPU and RAM, sampled from `docker stats` while a run lasts.

`docker stats` streams one JSON object per container about every second. CPU is a percentage of
one core (200 % is two busy cores); memory is what Docker reports, page cache excluded.
"""

import asyncio
import contextlib
import json
import re
import time
from dataclasses import dataclass

from pydantic import BaseModel

_JSON = re.compile(r"\{.*\}")
_UNITS = {
    "b": 1,
    "kb": 1000,
    "mb": 1000**2,
    "gb": 1000**3,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
}
_MIB = 1024**2


@dataclass(frozen=True)
class Sample:
    ts_ms: float
    container: str
    cpu_percent: float
    memory_bytes: float


def parse_size(text: str) -> float:
    match = re.fullmatch(r"\s*([\d.]+)\s*([A-Za-z]+)\s*", text)
    if not match or match[2].lower() not in _UNITS:
        raise ValueError(f"not a size: {text!r}")
    return float(match[1]) * _UNITS[match[2].lower()]


def parse_stats_line(line: str, ts_ms: float) -> Sample | None:
    """One line of `docker stats --format '{{json .}}'`, or None for the screen-control noise."""
    found = _JSON.search(line)
    if not found:
        return None
    row = json.loads(found.group())
    return Sample(
        ts_ms,
        row["Name"],
        float(row["CPUPerc"].rstrip("%")),
        parse_size(row["MemUsage"].split("/")[0]),
    )


class ContainerResources(BaseModel):
    cpu_percent_mean: float
    memory_mib_mean: float
    memory_mib_peak: float


class Resources(BaseModel):
    """The Backend's containers added up. `memory_mib_peak` adds each container's own peak, so it
    can exceed the true peak of the sum a little."""

    samples: int
    cpu_percent_mean: float
    memory_mib_mean: float
    memory_mib_peak: float
    containers: dict[str, ContainerResources]


def summarize(samples: list[Sample], start_ms: float, end_ms: float) -> Resources:
    """Only the samples taken from `start_ms` to `end_ms`: the run, not the start-up around it."""
    by_container: dict[str, list[Sample]] = {}
    for sample in samples:
        if start_ms <= sample.ts_ms <= end_ms:
            by_container.setdefault(sample.container, []).append(sample)
    if not by_container:
        raise ValueError("no resource sample falls within the run")
    containers = {
        name: ContainerResources(
            cpu_percent_mean=sum(s.cpu_percent for s in group) / len(group),
            memory_mib_mean=sum(s.memory_bytes for s in group) / len(group) / _MIB,
            memory_mib_peak=max(s.memory_bytes for s in group) / _MIB,
        )
        for name, group in sorted(by_container.items())
    }
    return Resources(
        samples=sum(len(group) for group in by_container.values()),
        cpu_percent_mean=sum(c.cpu_percent_mean for c in containers.values()),
        memory_mib_mean=sum(c.memory_mib_mean for c in containers.values()),
        memory_mib_peak=sum(c.memory_mib_peak for c in containers.values()),
        containers=containers,
    )


async def sample_stats(
    containers: list[str], samples: list[Sample], ready: asyncio.Event | None = None
) -> None:
    """Run until cancelled, appending to `samples`; sets `ready` at the first one."""
    process = await asyncio.create_subprocess_exec(
        "docker",
        "stats",
        "--format",
        "{{json .}}",
        *containers,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert process.stdout is not None
        async for raw in process.stdout:
            sample = parse_stats_line(raw.decode(errors="replace"), time.time() * 1000)
            if sample is not None:
                samples.append(sample)
                if ready is not None:
                    ready.set()
        raise RuntimeError("docker stats ended")
    finally:
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        await process.wait()
