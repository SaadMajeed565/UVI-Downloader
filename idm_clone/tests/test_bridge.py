"""Headless tests for ui.bridge -- no display required.

    python -m pytest tests/test_bridge.py
    python tests/test_bridge.py
"""

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.bridge import Bridge


class FakeTask:
    def __init__(self, i):
        self.i = i
        self.status = "downloading"


def test_coalesces_repeated_publishes():
    b = Bridge()
    t = FakeTask(1)
    for _ in range(500):
        b.publish_progress(t)
    frame = b.drain()
    assert len(frame.progress) == 1
    assert b.drain().empty


def test_progress_and_status_are_separate_buckets():
    b = Bridge()
    a, c = FakeTask(1), FakeTask(2)
    b.publish_progress(a)
    b.publish_status(c)
    frame = b.drain()
    assert list(frame.progress) == [id(a)]
    assert list(frame.status) == [id(c)]
    assert frame.touched() == {id(a), id(c)}


def test_completion_is_queued_not_coalesced():
    b = Bridge()
    t = FakeTask(1)
    b.publish_complete(t)
    b.publish_complete(t)
    frame = b.drain()
    assert len(frame.completed) == 2
    assert b.drain().empty


def test_structure_flag_survives_until_drained():
    b = Bridge()
    b.mark_structure_dirty()
    assert b.drain().structure_dirty is True
    assert b.drain().structure_dirty is False


def test_empty_drain_is_cheap_and_empty():
    b = Bridge()
    f = b.drain()
    assert f.empty
    assert f.progress == {} and f.status == {} and f.completed == []
    assert f.structure_dirty is False


def test_no_events_lost_under_concurrency():
    """Hammer from several threads while draining; every event must appear once."""
    b = Bridge()
    n_threads, per_thread = 6, 400
    stop = threading.Event()
    seen = []
    lock = threading.Lock()

    def drainer():
        while not stop.is_set():
            f = b.drain()
            if f.completed:
                with lock:
                    seen.extend(f.completed)

    d = threading.Thread(target=drainer, daemon=True)
    d.start()

    def worker(n):
        for i in range(per_thread):
            b.publish_complete(FakeTask(n * 1000 + i))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    time.sleep(0.05)
    f = b.drain()
    with lock:
        seen.extend(f.completed)
    stop.set()
    d.join(timeout=1)

    assert len(seen) == n_threads * per_thread, (
        f"lost events: got {len(seen)}, expected {n_threads * per_thread}"
    )


def test_coalescing_ratio_under_load():
    """Many ticks per frame must collapse to one unit of work."""
    b = Bridge()
    tasks = [FakeTask(i) for i in range(20)]
    for _ in range(100):
        for t in tasks:
            b.publish_progress(t)
    frame = b.drain()
    assert len(frame.progress) == 20
    assert b.stats()["coalesced"] >= 20 * 99 - 20


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failures += 1
            print(f"  FAIL  {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"  ERROR {name}: {type(exc).__name__}: {exc}")
    print("all bridge tests passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
