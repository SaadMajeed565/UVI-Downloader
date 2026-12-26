"""Native-messaging host for the browser extension.

The app process speaks the Chrome native-messaging protocol directly on
stdin/stdout. Running the host inside the already-running app (rather than
spawning a helper script per message) means no interpreter is needed at
runtime, the browser integration works for installs where the app is already
open, and the shared secret never crosses the wire.

Wire format: a 4-byte native-endian length followed by that many bytes of
UTF-8 JSON, repeated until stdin closes.
"""

import json
import struct
import sys

from core.browser_integration import Bridge

# Chrome refuses host->browser messages over 1 MB and allows at most 4 GB the
# other way; refuse absurd host->browser replies long before that.
MAX_REPLY = 1024 * 1024
MAX_REQUEST = 4 * 1024 * 1024


def _read_exactly(stream, count):
    """Pipes can return short reads, so loop until we have every byte."""
    chunks = []
    remaining = count
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_message(stream):
    """Return the next message, or None once the browser closes the pipe."""
    header = _read_exactly(stream, 4)
    if header is None:
        return None
    (length,) = struct.unpack("=I", header)
    if length > MAX_REQUEST:
        raise ValueError(f"refusing oversized message of {length} bytes")
    raw = _read_exactly(stream, length)
    if raw is None:
        return None
    return json.loads(raw.decode("utf-8"))


def write_message(stream, payload):
    data = json.dumps(payload).encode("utf-8")
    if len(data) > MAX_REPLY:
        data = json.dumps(
            {"ok": False, "error": "reply too large"}
        ).encode("utf-8")
    stream.write(struct.pack("=I", len(data)))
    stream.write(data)
    stream.flush()


def handle(bridge, message):
    """Map one extension message onto a reply.

    There is no HTTP status on this transport, so the code is folded into the
    body for callers that care.
    """
    if not isinstance(message, dict):
        return {"ok": False, "error": "invalid message"}

    action = message.get("action")
    if action == "ping":
        _, body = bridge.ping(authorized=True)
        return {"ok": True, **body}
    if action == "add":
        # Chrome only spawns the host for origins listed in the host manifest,
        # and the message arrives on a pipe the browser owns, so the token that
        # guards the loopback HTTP port is not needed here.
        code, body = bridge.add(message, authorized=True)
        return {"ok": code == 200, "code": code, **body}
    return {"ok": False, "error": f"unknown action: {action!r}"}


def run(bridge=None, stdin=None, stdout=None):
    """Serve native messages until the browser disconnects.

    Returns the process exit code.
    """
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer
    bridge = bridge if bridge is not None else Bridge()

    # Chrome treats any non-protocol byte on stdout as corruption, so send
    # stray prints (warnings, tracebacks from libraries) to stderr instead.
    sys.stdout = sys.stderr

    while True:
        try:
            message = read_message(stdin)
        except (ValueError, json.JSONDecodeError) as exc:
            write_message(stdout, {"ok": False, "error": f"bad message: {exc}"})
            continue
        except Exception:  # noqa: BLE001
            return 1

        if message is None:
            return 0

        try:
            reply = handle(bridge, message)
        except Exception as exc:  # noqa: BLE001
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        try:
            write_message(stdout, reply)
        except (BrokenPipeError, ValueError):
            # The browser closed the port mid-reply; nothing left to serve.
            return 0
