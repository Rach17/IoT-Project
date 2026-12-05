import statistics

from simulator.sensors import Sensor, SensorTraits


def noiseless(resolution: float) -> Sensor:
    traits = SensorTraits(minimum=0.0, maximum=100.0, resolution=resolution, noise_stddev=0.0)
    return Sensor(traits, seed="s")


def test_reading_is_rounded_to_the_resolution():
    assert noiseless(0.1).read(7.1449) == 7.1
    assert noiseless(0.01).read(7.1461) == 7.15
    assert noiseless(0.0625).read(20.1) == 20.125


def test_reading_is_clamped_to_the_range():
    assert noiseless(0.1).read(-3.0) == 0.0
    assert noiseless(0.1).read(250.0) == 100.0


def noisy(seed: str) -> Sensor:
    traits = SensorTraits(minimum=-100.0, maximum=100.0, resolution=0.01, noise_stddev=0.5)
    return Sensor(traits, seed=seed)


def test_same_seed_gives_the_same_readings_and_another_seed_does_not():
    sensor, twin, other = noisy("a"), noisy("a"), noisy("b")
    readings = [sensor.read(20.0) for _ in range(50)]

    assert [twin.read(20.0) for _ in range(50)] == readings
    assert [other.read(20.0) for _ in range(50)] != readings


def test_noise_is_gaussian_around_the_true_value():
    sensor = noisy("a")
    readings = [sensor.read(20.0) for _ in range(5000)]

    assert abs(statistics.fmean(readings) - 20.0) < 0.05
    assert abs(statistics.stdev(readings) - 0.5) < 0.05
    # About 68 % of a normal distribution lies within one standard deviation.
    within_one_stddev = sum(abs(value - 20.0) <= 0.5 for value in readings) / len(readings)
    assert 0.65 < within_one_stddev < 0.72
