import json
import os
import platform
import select
import secrets
import threading
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler

from utils.paths import CONFIG_DIR

HOST = "127.0.0.1"
PORT = 27121
TOKEN_FILE = str(CONFIG_DIR / "browser_token")


def _load_or_create_token():
    """Stable per-user secret, so the extension only needs configuring once."""
    try:
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE) as f:
                token = f.read().strip()
            if token:
                return token
        token = secrets.token_urlsafe(32)
        tmp = TOKEN_FILE + ".tmp"
        with open(tmp, "w") as f:
            f.write(token)
        os.replace(tmp, TOKEN_FILE)
        try:
            os.chmod(TOKEN_FILE, 0o600)
        except OSError:
            pass
        return token
    except Exception:
        return secrets.token_urlsafe(32)


class Bridge:
    """Transport-independent request handling.

    Both the loopback HTTP endpoint and the native-messaging host route through
    this, so the two can never disagree about auth or validation.
    """

    def __init__(self, on_url=None, token=None):
        self._on_url = on_url
        self.token = token or _load_or_create_token()

    def check_token(self, sent):
        if not self.token:
            return True
        return secrets.compare_digest(sent or "", self.token)

    def ping(self, authorized):
        return 200, {
            "status": "ok",
            "version": 2,
            "authenticated": True if authorized else False,
        }

    def add(self, data, authorized):
        if not authorized:
            # CORS stays on upstream so the extension can read this and prompt
            # for the token rather than reporting an opaque network failure.
            return 401, {"error": "bad or missing token",
                         "hint": f"set the token from {CONFIG_DIR / 'browser_token'}"}
        if not isinstance(data, dict):
            return 400, {"error": "invalid json"}
        url = data.get("url", "")
        if not url:
            return 400, {"error": "url required"}
        if self._on_url:
            try:
                self._on_url(url, data.get("filename") or None)
            except TypeError:
                try:
                    self._on_url(data)
                except Exception as exc:  # noqa: BLE001
                    return 500, {"error": f"handler failed: {exc}"}
            except Exception as exc:  # noqa: BLE001
                # A failing UI callback must not drop the connection: the caller
                # would otherwise hang instead of seeing an error.
                return 500, {"error": f"handler failed: {exc}"}
        return 200, {"status": "accepted", "url": url}


def _disable_app_nap():
    if platform.system() != "Darwin":
        return
    try:
        import ctypes
        import ctypes.util
        libobjc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        sel_registerName = libobjc.sel_registerName
        sel_registerName.restype = ctypes.c_void_p
        sel_registerName.argtypes = [ctypes.c_char_p]
        objc_getClass = libobjc.objc_getClass
        objc_getClass.restype = ctypes.c_void_p
        objc_getClass.argtypes = [ctypes.c_char_p]
        objc_msgSend = libobjc.objc_msgSend
        objc_msgSend.restype = ctypes.c_void_p
        objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        NSProcessInfo = objc_getClass(b"NSProcessInfo")
        info = objc_msgSend(NSProcessInfo, sel_registerName(b"processInfo"))
        objc_msgSend(  # return value intentionally unused
            info,
            sel_registerName(b"beginActivityWithOptions:reason:"),
            0x00FFFFFF,
            ctypes.c_void_p(id(b"UVI background server")),
        )
    except Exception:
        pass


class _AppNapAwareHTTPServer(HTTPServer):
    allow_reuse_address = True

    def serve_forever(self, poll_interval=0.5):
        self.timeout = poll_interval
        while not self._shutdown_requested:
            try:
                self.handle_request()
            except OSError:
                pass
            except Exception:
                pass
        # BaseServer.shutdown() blocks on this event, so it must be set even
        # though this loop does not use the stock implementation.
        self._shutdown_complete.set()

    def request_shutdown(self):
        self._shutdown_requested = True

    def wait_for_shutdown(self, timeout=None):
        return self._shutdown_complete.wait(timeout)

    def __init__(self, *args, **kwargs):
        self._shutdown_requested = False
        self._shutdown_complete = threading.Event()
        super().__init__(*args, **kwargs)

    def handle_request(self):
        try:
            fd_sets = select.select([self], [], [], self.timeout)
            if fd_sets[0]:
                self._handle_request_noblock()
        except OSError:
            pass
        except Exception:
            pass


class _Handler(BaseHTTPRequestHandler):
    server_instance = None

    def log_message(self, format, *args):
        pass

    # -- helpers -------------------------------------------------------

    def _origin_allowed(self):
        """Only extension origins may talk to this API from a browser."""
        origin = self.headers.get("Origin", "")
        if not origin:
            return True  # local process, e.g. the extension's native host
        return origin.startswith(
            ("chrome-extension://", "moz-extension://", "safari-web-extension://")
        )

    def _authorized(self):
        sent = self.headers.get("X-IDM-Token", "")
        if not sent:
            parsed = urllib.parse.urlparse(self.path)
            sent = urllib.parse.parse_qs(parsed.query).get("token", [""])[0]
        return self.server_instance.bridge.check_token(sent)

    def _cors(self):
        origin = self.headers.get("Origin", "")
        if origin and self._origin_allowed():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _send(self, status, data, cors=True):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        if cors:
            self._cors()
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_OPTIONS(self):
        self.send_response(204)
        if self._origin_allowed():
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-IDM-Token")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/ping":
            code, body = self.server_instance.bridge.ping(self._authorized())
            self._send(code, body)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/add":
            self._send(404, {"error": "not found"})
            return

        if not self._origin_allowed():
            self._send(403, {"error": "origin not allowed"}, cors=False)
            return

        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid json"})
            return

        code, response = self.server_instance.bridge.add(data, self._authorized())
        self._send(code, response)


class BrowserIntegrationServer:
    def __init__(self, on_url=None, token=None):
        self.bridge = Bridge(on_url, token)
        self._server = None
        self._thread = None
        self._running = False
        self.port = PORT

    @property
    def token(self):
        return self.bridge.token

    def is_running(self):
        return self._running

    @property
    def url(self):
        return f"http://{HOST}:{self.port}"

    def start(self):
        if self._running:
            return
        _disable_app_nap()
        _Handler.server_instance = self
        self._server = _AppNapAwareHTTPServer((HOST, self.port), _Handler)
        self._server.socket.settimeout(1.0)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self._running = True

    def stop(self):
        self._running = False
        server, thread = self._server, self._thread
        self._server = self._thread = None
        if server is None:
            return
        # The stock shutdown() waits on an event this subclass never sets, so
        # drive the loop's own flags. server_close() is what actually releases
        # the listening socket; skipping it makes the next launch fail with
        # "Address already in use".
        server.request_shutdown()
        if thread is not None:
            thread.join(timeout=2.0)
        server.server_close()
