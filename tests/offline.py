"""Fail closed even if application exception handling catches the attempted I/O."""
import io
import atexit
import os
import sys
import tempfile
import shutil
import http.client
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
active = False


class ForbiddenIO(BaseException):
    pass


# The audit event may fire on a worker thread or inside a broad catch.
violations = []


def require_clean_exit():
    if violations:
        print("Forbidden offline events:",violations,file=sys.stderr,flush=True)
        os._exit(1)


def guard(event, args):
    if (event.startswith(("socket.", "subprocess.", "http.client.", "urllib.Request", "os.spawn",
                          "os.exec", "os.startfile")) or event in ("os.system", "os.fork", "os.posix_spawn")):
        violations.append(event)
        raise ForbiddenIO("Offline violation: " + event)


def activate():
    """Permanently guard an offline runner, never a consumer importing fixtures."""
    global active
    if active:
        return
    sys.addaudithook(guard)
    atexit.register(require_clean_exit)
    tempfile.tempdir = str(ROOT / "tests")
    for name in ("WORKBENCH_DATA_DIR","WORKBENCH_MAX_XYDC_CREDITS","WORKBENCH_MAX_CREDITS",
                 "WORKBENCH_MAX_SORFTIME_POINTS"):
        os.environ.pop(name,None)
    patch.object(shutil, "which", return_value=None).start()
    active = True


class Wire:
    def __init__(self, data):
        self.data = data
        self.out = io.BytesIO()

    def makefile(self, *args):
        return io.BytesIO(self.data)

    def sendall(self, data):
        self.out.write(data)

    def settimeout(self, value):
        pass


def unbound(server, addr, handler):
    server.server_address = (addr[0], addr[1] or 18766)
    server.server_port = server.server_address[1]


def make_server(app):
    with patch.object(ThreadingHTTPServer, "__init__", unbound):
        return app.WorkbenchServer((app.HOST, 0), app.Handler)


def exchange(app, server, method, path, headers, body):
    fields = {"Host": "127.0.0.1:%d" % server.server_port, "Connection": "close", **headers}
    if body is not None:
        fields.setdefault("Content-Length", str(len(body)))
    data = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
    wire = Wire((data + "\r\n").encode("latin1") + (body or b""))
    app.Handler(wire, ("127.0.0.1", 12000), server)
    response = http.client.HTTPResponse(Wire(wire.out.getvalue()), method=method)
    response.begin()
    return response, response.read()
