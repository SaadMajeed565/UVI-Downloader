import os
import sys
import subprocess
import platform
import threading
import time


class AutoShutdown:
    MODE_OFF = "off"
    MODE_SHUTDOWN = "shutdown"
    MODE_SLEEP = "sleep"
    MODE_HIBERNATE = "hibernate"
    MODE_QUIT_APP = "quit_app"

    def __init__(self, mode=MODE_OFF, delay_seconds=30):
        self.mode = mode
        self.delay = delay_seconds
        self._queue = None
        self._running = False
        self._thread = None

    def set_queue(self, queue):
        self._queue = queue

    def arm(self):
        if self.mode == self.MODE_OFF or not self._queue:
            self._running = False
            return
        self._running = True
        self._thread = threading.Thread(target=self._monitor, daemon=True)
        self._thread.start()

    def disarm(self):
        self._running = False

    def _monitor(self):
        stale_cycles = 0
        last_active = self._count_active()

        while self._running:
            time.sleep(5)
            active = self._count_active()
            if active == 0:
                stale_cycles += 1
            else:
                stale_cycles = 0
                last_active = active

            if stale_cycles >= 4:
                self._execute()
                self._running = False
                return

    def _count_active(self):
        if not self._queue:
            return 0
        return len(self._queue.get_active())

    def _execute(self):
        if self.delay > 0:
            time.sleep(self.delay)

        system = platform.system()
        try:
            if self.mode == self.MODE_SHUTDOWN:
                if system == "Linux":
                    subprocess.run(["shutdown", "-h", "now"], check=False)
                elif system == "Darwin":
                    subprocess.run(["sudo", "shutdown", "-h", "now"], check=False)
                elif system == "Windows":
                    subprocess.run(["shutdown", "/s", "/t", "0"], check=False)
            elif self.mode == self.MODE_SLEEP:
                if system == "Linux":
                    subprocess.run(["systemctl", "suspend"], check=False)
                elif system == "Darwin":
                    subprocess.run(["pmset", "sleepnow"], check=False)
                elif system == "Windows":
                    subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], check=False)
            elif self.mode == self.MODE_HIBERNATE:
                if system == "Linux":
                    subprocess.run(["systemctl", "hibernate"], check=False)
                elif system == "Darwin":
                    subprocess.run(["pmset", "hibernate"], check=False)
                elif system == "Windows":
                    subprocess.run(["shutdown", "/h"], check=False)
            elif self.mode == self.MODE_QUIT_APP:
                os._exit(0)
        except Exception:
            pass

    def to_dict(self):
        return {"mode": self.mode, "delay": self.delay}

    @classmethod
    def from_dict(cls, data):
        return cls(mode=data.get("mode", cls.MODE_OFF), delay_seconds=data.get("delay", 30))
