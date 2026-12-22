"""Serialized HTTPS transport. A connection is reused only after a complete response."""
import base64
import http.client
import select
import socket
import ssl
import threading
import time
import urllib.request
from contextlib import contextmanager
from urllib.parse import unquote, urlsplit
from .ledger import PrecheckError, MCPError

IDLE_TTL = 25.0


def _socket_stale(sock):
    if sock is None:
        return True
    if not isinstance(sock, socket.socket):
        return False
    try:
        readable, _, errored = select.select([sock], [], [sock], 0)
        return bool(readable or errored)
    except (OSError, ValueError):
        return True


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("MCP 请求总时限已到")
    return left


class Reader:
    def __init__(self, response, sock, deadline):
        self.response, self.sock, self.deadline = response, sock, deadline
        self.headers = response.headers

    def _read(self, method, size):
        self.sock.settimeout(remaining(self.deadline))
        data = method(size)
        remaining(self.deadline)
        return data

    def readline(self, size):
        return self._read(self.response.readline, size)

    def read(self, size):
        result = bytearray()
        while len(result) < size:
            block = self._read(self.response.read1, min(65536, size-len(result)))
            if not block:
                if self.response.length:
                    raise http.client.IncompleteRead(b"")
                break
            result.extend(block)
        return bytes(result)


def _proxy_target(host):
    if urllib.request.proxy_bypass(host):
        return None
    raw = (urllib.request.getproxies() or {}).get("https")
    if not raw:
        return None
    parsed = urlsplit(raw if "://" in raw else "http://" + raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PrecheckError("HTTPS 代理地址无效，尚未发送请求")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise PrecheckError("HTTPS 代理端口无效，尚未发送请求") from None
    headers = {}
    if parsed.username is not None:
        creds = f"{unquote(parsed.username)}:{unquote(parsed.password or '')}".encode("utf-8")
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(creds).decode("ascii")
    return parsed.hostname, port, headers


def connect(host, deadline, proxy=None):
    # getaddrinfo and the TLS handshake can outlive a socket timeout. This worker
    # has no request bytes. A late connection is closed, never handed to a sender.
    if proxy is None:
        proxy = _proxy_target(host)
    ready = threading.Event()
    state = []
    lock = threading.Lock()
    def open_tls():
        try:
            ctx = ssl.create_default_context()
            if proxy:
                phost, pport, pheaders = proxy
                conn = http.client.HTTPSConnection(phost, pport, timeout=remaining(deadline),
                                                   context=ctx)
                conn.set_tunnel(host, 443, headers=pheaders or None)
            else:
                conn = http.client.HTTPSConnection(host, timeout=remaining(deadline),
                                                   context=ctx)
            conn.connect()
        except Exception:
            ready.set()
            return
        with lock:
            if ready.is_set():
                conn.close()
            else:
                state.append(conn)
                ready.set()
    threading.Thread(target=open_tls, daemon=True).start()
    ready.wait(max(0, deadline-time.monotonic()))
    with lock:
        ready.set()
        if not state:
            raise PrecheckError("HTTPS 连接预检失败，尚未发送请求")
        return state[0]


class Transport:
    def __init__(self, endpoint):
        url = urlsplit(endpoint)
        if url.scheme != "https" or not url.hostname or url.username or url.port or url.fragment:
            raise ValueError("需要固定的 HTTPS 上游地址")
        self.host = url.hostname
        self.path = (url.path or "/") + ("?"+url.query if url.query else "")
        self.lock = threading.Lock()
        self.connection = None
        self._conn_proxy = None
        self._conn_at = 0.0

    @contextmanager
    def post(self, body, headers, timeout=60):
        deadline = time.monotonic() + timeout
        if not self.lock.acquire(timeout=timeout):
            raise PrecheckError("等待连接超时，未派发")
        timer = response = conn = None
        try:
            proxy = _proxy_target(self.host)
            proxy_key = (proxy[0], proxy[1], tuple(sorted(proxy[2].items()))) if proxy else None
            conn, self.connection = self.connection, None
            stale = (conn is not None and (
                self._conn_proxy != proxy_key
                or (time.monotonic() - self._conn_at) > IDLE_TTL
                or _socket_stale(conn.sock)
            ))
            if stale:
                try:
                    conn.close()
                except OSError:
                    pass
                conn = None
            if conn is None or conn.sock is None:
                conn = connect(self.host, deadline, proxy=proxy)
            sock = conn.sock
            # Interrupt slow status lines, headers and partial SSE lines, even when
            # individual recv calls keep succeeding just before their timeout.
            def interrupt():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            try:
                sock.settimeout(remaining(deadline))
                timer = threading.Timer(remaining(deadline), interrupt)
                timer.daemon = True
                timer.start()
            except OSError:
                raise PrecheckError("连接预检超时，未派发") from None
            conn.request("POST", self.path, body, headers)
            sock.settimeout(remaining(deadline))
            response = conn.getresponse()
            remaining(deadline)
            if not 200 <= response.status < 300:
                raise MCPError(f"MCP HTTP {response.status}，未跟随重定向或重试")
            yield Reader(response, sock, deadline)
            remaining(deadline)
            if response.isclosed() and not response.will_close and conn.sock is sock:
                self.connection = conn
                self._conn_proxy = proxy_key
                self._conn_at = time.monotonic()
        finally:
            try:
                if timer:
                    timer.cancel()
                if response:
                    response.close()
                if conn and self.connection is not conn:
                    conn.close()
            finally:
                self.lock.release()
