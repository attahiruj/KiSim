"""Recording samples while ngspice runs."""

import threading

from kisim.scope.capture import RESOLUTION, Capture


def test_keeps_only_the_recent_past():
    capture = Capture(["A", "B"], keep=1.0, least=0)
    for i in range(20_000):
        t = i * 1e-3
        capture.append(t, [t, -t])
    record = capture.record()
    assert record.end == 19.999
    assert 18.99 <= record.start <= 19.0
    assert list(record.values["B"]) == [-t for t in record.times]


def test_keeps_the_latest_samples_however_old():
    capture = Capture(["A"], keep=1e-3, least=100)
    for i in range(20_000):
        capture.append(i * 1e-3, [0.0])
    assert len(capture.record().times) == 100


def test_skips_samples_closer_than_the_resolution():
    capture = Capture(["A"], keep=1.0)
    for i in range(10_000):
        capture.append(i * 1e-9, [0.0])  # far closer than 1 s / RESOLUTION
    assert len(capture.record().times) < 10
    assert RESOLUTION >= 10_000


def test_record_since_and_clear():
    capture = Capture(["A"], keep=10.0)
    for i in range(100):
        capture.append(i * 0.01, [float(i)])
    record = capture.record(since=0.5)
    assert record.start == 0.5 and record.values["A"][0] == 50.0
    capture.clear()
    assert len(capture.record().times) == 0


def test_appending_from_another_thread_is_safe():
    capture = Capture(["A"], keep=0.5)

    def produce():
        for i in range(50_000):
            capture.append(i * 1e-4, [float(i)])

    thread = threading.Thread(target=produce)
    thread.start()
    while thread.is_alive():
        record = capture.record()
        assert len(record.times) == len(record.values["A"])
    thread.join()
