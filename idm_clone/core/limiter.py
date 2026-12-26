import time
import threading


class SpeedLimiter:
    def __init__(self, max_bytes_per_sec=0, burst_multiplier=2):
        self.max_rate = max_bytes_per_sec
        self._burst = max_bytes_per_sec * burst_multiplier if max_bytes_per_sec > 0 else 0
        self._tokens = 0.0
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def set_speed(self, bytes_per_sec):
        with self._lock:
            self.max_rate = bytes_per_sec
            self._burst = bytes_per_sec * 2 if bytes_per_sec > 0 else 0

    def wait(self, bytes_count):
        if self.max_rate <= 0:
            return

        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_refill
            self._tokens = min(self._tokens + elapsed * self.max_rate, self._burst)
            self._last_refill = now

            if bytes_count <= self._tokens:
                self._tokens -= bytes_count
                return

            deficit = bytes_count - self._tokens
            self._tokens = 0.0
            wait_time = deficit / self.max_rate

        if wait_time > 0:
            time.sleep(wait_time)
