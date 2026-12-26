"""Headless tests for core.browser_integration -- no display required.

    python tests/test_browser.py
"""

import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import browser_integration as bi

ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"


def _request(path, payload=None, token=None, origin=ORIGIN, port=None, timeout=5):
    url = f"http://{bi.HOST}:{port or bi.PORT}{path}"
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=body, method="POST" if body is not None else "GET"
    )
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-IDM-Token", token)
    if origin:
        req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read()), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {}
        return exc.code, parsed, dict(exc.headers)


def _free_port():
    """Run a server on an alternate port so tests never fight a real app."""
    import socket
    s = socket.socket()
    s.bind((bi.HOST, 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _with_server(fn):
    port = _free_port()
    received = []
    server = bi.BrowserIntegrationServer(
        lambda *a: received.append(a), token="unit-test-token"
    )
    server.port = port
    bi.PORT = port
    try:
        server.start()
        return fn(server, received, port)
    finally:
        server.stop()
        bi.PORT = 27121


def test_requires_token():
    def body(server, received, port):
        code, _, _ = _request("/api/add", {"url": "https://e.com/a"}, port=port)
        assert code == 401, code
        code, data, headers = _request(
            "/api/add", {"url": "https://e.com/a"}, token="nope", port=port
        )
        assert code == 401
        # The extension must be able to read the 401 instead of seeing an
        # opaque CORS failure.
        assert "Access-Control-Allow-Origin" in headers
        code, _, _ = _request(
            "/api/add", {"url": "https://e.com/a"},
            token="unit-test-token", port=port,
        )
        assert code == 200
    _with_server(body)


def test_rejects_non_extension_origins():
    def body(server, received, port):
        code, _, _ = _request(
            "/api/add", {"url": "https://e.com/a"}, token="unit-test-token",
            origin="https://evil.example.com", port=port,
        )
        assert code == 403, code
        assert not received
    _with_server(body)


def test_requires_url():
    def body(server, received, port):
        code, _, _ = _request(
            "/api/add", {}, token="unit-test-token", port=port
        )
        assert code == 400, code
    _with_server(body)


def test_ping_reports_auth_state():
    def body(server, received, port):
        code, data, _ = _request("/api/ping", port=port)
        assert code == 200
        assert data["authenticated"] is False
        code, data, _ = _request("/api/ping", token="unit-test-token", port=port)
        assert data["authenticated"] is True
    _with_server(body)


def test_accepted_url_reaches_callback():
    def body(server, received, port):
        _request("/api/add", {"url": "https://e.com/a.zip", "filename": "a.zip"},
                 token="unit-test-token", port=port)
        assert received, "callback never fired"
        assert received[0][0] == "https://e.com/a.zip"
    _with_server(body)


def test_stop_returns_promptly_and_frees_port():
    def body(server, received, port):
        pass
    # Measured outside _with_server so the server is still up.
    port = _free_port()
    server = bi.BrowserIntegrationServer(lambda *a: None, token="t")
    server.port = port
    server.start()
    t0 = time.time()
    server.stop()
    elapsed = time.time() - t0
    assert elapsed < 2.0, f"stop() hung for {elapsed:.1f}s"
    assert not server.is_running()

    # The listening socket must be released, not merely un-served.
    again = bi.BrowserIntegrationServer(lambda *a: None, token="t")
    again.port = port
    again.start()
    assert again.is_running()
    again.stop()


def test_repeated_start_stop_cycles():
    port = _free_port()
    for _ in range(10):
        server = bi.BrowserIntegrationServer(lambda *a: None, token="t")
        server.port = port
        server.start()
        server.stop()


def test_token_is_persisted_and_stable():
    with tempfile.TemporaryDirectory() as tmp:
        # TOKEN_FILE is resolved at import time, so point it at the temp home.
        real = bi.TOKEN_FILE
        bi.TOKEN_FILE = os.path.join(tmp, ".idm_clone", "browser_token")
        try:
            first = bi._load_or_create_token()
            assert os.path.isfile(bi.TOKEN_FILE)
            second = bi._load_or_create_token()
            assert first == second, "token changed between calls"
            assert len(first) >= 32
        finally:
            bi.TOKEN_FILE = real


def test_callback_from_request_thread_does_not_break_server():
    """The handler runs off-thread; the server must survive a raising callback."""
    def boom(*a):
        raise RuntimeError("callback exploded")

    port = _free_port()
    server = bi.BrowserIntegrationServer(boom, token="t")
    server.port = port
    try:
        server.start()
        code, data, _ = _request(
            "/api/add", {"url": "https://e.com/a"}, token="t", port=port
        )
        # A clean error beats dropping the connection: the extension would
        # otherwise hang with no explanation.
        assert code == 500, code
        assert "handler failed" in data.get("error", "")
        # still alive and serving
        code, _, _ = _request("/api/ping", token="t", port=port)
        assert code == 200
    finally:
        server.stop()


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
    print("all browser tests passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
