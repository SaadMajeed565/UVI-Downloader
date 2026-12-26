"""Tests for the native-messaging transport.

These drive the host the way Chrome does: a 4-byte native-endian length
followed by UTF-8 JSON, over real pipes.

    python tests/test_nmh.py
"""

import io
import json
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import native_bridge as nb
from core.browser_integration import Bridge

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def frame(payload):
    data = json.dumps(payload).encode("utf-8")
    return struct.pack("=I", len(data)) + data


def unframe(raw):
    assert len(raw) >= 4, f"short reply: {raw!r}"
    (length,) = struct.unpack("=I", raw[:4])
    assert len(raw) == 4 + length, f"framing mismatch: {len(raw)} vs {4 + length}"
    return json.loads(raw[4:].decode("utf-8"))


def exchange(messages, on_url=None, token="nmh-token"):
    """Feed messages to a one-shot host loop and return the parsed replies."""
    stdin = io.BytesIO(b"".join(frame(m) for m in messages))
    stdout = io.BytesIO()
    nb.run(bridge=Bridge(on_url, token), stdin=stdin, stdout=stdout)
    return unframe(stdout.getvalue())


def test_ping_succeeds_without_a_token():
    # The point of native messaging: no shared secret on the wire.
    reply = exchange([{"action": "ping"}])
    assert reply["ok"] is True, reply
    assert reply["status"] == "ok", reply


def test_add_reaches_the_callback():
    received = []
    reply = exchange(
        [{"action": "add", "url": "https://e.com/a.zip", "filename": "a.zip"}],
        on_url=lambda *a: received.append(a),
    )
    assert reply["ok"] is True, reply
    assert reply["status"] == "accepted", reply
    assert received == [("https://e.com/a.zip", "a.zip")], received


def test_add_requires_a_url():
    reply = exchange([{"action": "add"}], on_url=lambda *a: None)
    assert reply["ok"] is False
    assert reply["code"] == 400, reply


def test_unknown_action_is_reported_not_ignored():
    reply = exchange([{"action": "explode"}])
    assert reply["ok"] is False
    assert "explode" in reply["error"], reply


def test_non_object_message_is_rejected():
    reply = exchange([["not", "an", "object"]])
    assert reply["ok"] is False, reply


def test_raising_callback_returns_an_error_not_a_crash():
    def boom(*a):
        raise RuntimeError("callback exploded")

    reply = exchange([{"action": "add", "url": "https://e.com/a"}], on_url=boom)
    assert reply["ok"] is False, reply
    assert "handler failed" in reply["error"], reply


def test_multiple_messages_on_one_connection():
    received = []
    stdin = io.BytesIO(
        frame({"action": "ping"})
        + frame({"action": "add", "url": "https://e.com/1"})
        + frame({"action": "add", "url": "https://e.com/2"})
        + frame({"action": "ping"})
    )
    stdout = io.BytesIO()
    nb.run(bridge=Bridge(lambda *a: received.append(a), "t"), stdin=stdin, stdout=stdout)

    raw = stdout.getvalue()
    # Walk the reply stream the way Chrome does.
    replies = []
    offset = 0
    while offset < len(raw):
        (length,) = struct.unpack("=I", raw[offset:offset + 4])
        replies.append(json.loads(raw[offset + 4:offset + 4 + length].decode()))
        offset += 4 + length
    assert len(replies) == 4, replies
    assert replies[0]["ok"] and replies[3]["ok"]
    assert [r[0] for r in received] == ["https://e.com/1", "https://e.com/2"]


def test_host_stops_cleanly_when_the_browser_closes_the_pipe():
    stdin = io.BytesIO(b"")
    stdout = io.BytesIO()
    code = nb.run(bridge=Bridge(None, "t"), stdin=stdin, stdout=stdout)
    assert code == 0, code
    assert stdout.getvalue() == b"", "wrote a reply with no request"


def test_short_reads_are_reassembled():
    """A pipe can deliver the header and body in separate reads."""

    class Dribble(io.RawIOBase):
        def __init__(self, data):
            self.data = data
            self.pos = 0

        def read(self, size=-1):
            if size is None or size < 0:
                size = len(self.data) - self.pos
            size = min(size, 1)  # one byte at a time, the worst case
            chunk = self.data[self.pos:self.pos + size]
            self.pos += len(chunk)
            return chunk

    stdin = Dribble(frame({"action": "ping"}))
    stdout = io.BytesIO()
    nb.run(bridge=Bridge(None, "t"), stdin=stdin, stdout=stdout)
    assert unframe(stdout.getvalue())["ok"] is True


def test_oversized_message_is_refused():
    stdin = io.BytesIO(struct.pack("=I", nb.MAX_REQUEST + 1) + b"x" * 16)
    stdout = io.BytesIO()
    code = nb.run(bridge=Bridge(None, "t"), stdin=stdin, stdout=stdout)
    # Refusing must not spin: the bad frame is reported, then the pipe ends.
    assert code == 0, code
    assert b"oversized" in stdout.getvalue() or stdout.getvalue() == b""


def test_stdout_is_not_polluted_by_prints():
    """A frozen build is console-less, but a stray print would corrupt framing."""
    stdin = io.BytesIO(frame({"action": "ping"}))
    stdout = io.BytesIO()
    real = sys.stdout
    try:
        nb.run(bridge=Bridge(None, "t"), stdin=stdin, stdout=stdout)
    finally:
        sys.stdout = real
    raw = stdout.getvalue()
    # Only framed JSON on the protocol stream.
    assert raw.startswith(struct.pack("=I", len(raw) - 4)), raw[:8]


def test_nmh_flag_runs_without_a_display():
    """`main.py --nmh` must serve a request with no QApplication and no DISPLAY."""
    env = dict(os.environ)
    env.pop("DISPLAY", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    request = frame({"action": "ping"})
    proc = subprocess.run(
        [sys.executable, os.path.join(REPO, "main.py"), "--nmh"],
        input=request,
        capture_output=True,
        env=env,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr.decode()[-2000:]
    assert unframe(proc.stdout)["ok"] is True


def test_manifest_matches_the_host_name():
    host = "com.uvi.bridge"
    with open(os.path.join(REPO, "extensions", "chrome", "manifest.json")) as f:
        manifest = json.load(f)
    assert "nativeMessaging" in manifest["permissions"], manifest["permissions"]
    # The extension and the host manifest must agree on the name, or Chrome
    # will never spawn the host.
    background = open(
        os.path.join(REPO, "extensions", "chrome", "background.js")
    ).read()
    assert host in background, "background.js must use the same host name"
    popup = open(os.path.join(REPO, "extensions", "chrome", "popup.js")).read()
    assert host in popup, "popup.js must use the same host name"


def test_install_script_generates_an_executable_bridge():
    """The generated bridge must be directly exec-able, or Chrome cannot start it."""
    with tempfile.TemporaryDirectory() as tmp:
        home = os.path.join(tmp, "home")
        os.makedirs(home)
        env = dict(os.environ, HOME=home, UVI_EXTENSION_ID="a" * 32)
        proc = subprocess.run(
            ["bash", os.path.join(REPO, "scripts", "install_extension.sh")],
            input="y\n",
            capture_output=True,
            text=True,
            env=env,
            cwd=REPO,
            timeout=120,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr

        bridge = os.path.join(home, ".config", "uvi", "nmh", "bridge.sh")
        assert os.path.isfile(bridge), proc.stdout + proc.stderr
        assert os.access(bridge, os.X_OK), "bridge.sh is not executable"
        with open(bridge) as f:
            first = f.readline().strip()
        assert first.startswith("#!"), f"missing shebang: {first!r}"
        assert "--nmh" in open(bridge).read(), "bridge does not pass --nmh"

        host_manifest = os.path.join(home, ".config", "uvi", "nmh", "com.uvi.bridge.json")
        assert os.path.isfile(host_manifest), proc.stdout
        with open(host_manifest) as f:
            data = json.load(f)
        assert data["name"] == "com.uvi.bridge"
        assert data["path"] == bridge
        assert data["allowed_origins"] == ["chrome-extension://" + "a" * 32 + "/"]
        # A wildcard origin is rejected by Chrome, so it must never be emitted.
        assert "*/" not in data["allowed_origins"][0], data["allowed_origins"]

        # The generated bridge must actually serve a ping.
        ping = subprocess.run(
            [bridge], input=frame({"action": "ping"}), capture_output=True, timeout=60
        )
        assert ping.returncode == 0, ping.stderr.decode()[-2000:]
        assert unframe(ping.stdout)["ok"] is True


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
    print("all native-messaging tests passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
