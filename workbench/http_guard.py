# -*- coding: utf-8 -*-
"""Loopback HTTP guard: Host/Origin/CSRF session, body limits, CSV, gzip.

Stdlib only, Python 3.9+.  Framework-free: app.py passes the request method
and headers (mapping or list of pairs) and turns GuardError into a response.
"""
from __future__ import annotations

import csv
import gzip
import io
import re
from .validation import strict_loads
import secrets
import threading
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple, Union

DEFAULT_BODY_LIMIT = 256 * 1024  # 256 KiB for ordinary JSON (spec P0-4)
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class GuardError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _normalise_headers(
        headers: Union[Mapping[str, str], Iterable[Tuple[str, str]]]
) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    items = headers.items() if isinstance(headers, Mapping) else headers
    for name, value in items:
        out.setdefault(str(name).strip().lower(), []).append(str(value).strip())
    return out


class HttpGuard:
    """Same-origin session + CSRF guard for a 127.0.0.1-only service."""

    def __init__(self, allowed_hosts: Iterable[str] = (
                     "127.0.0.1:8766", "localhost:8766", "[::1]:8766"),
                 cookie_name: str = "awb_share_session",
                 csrf_header: str = "x-csrf-token",
                 session_ttl_seconds: int = 12 * 3600,
                 require_origin_for_mutating: bool = True) -> None:
        self.allowed_hosts = {h.strip().lower() for h in allowed_hosts}
        self.cookie_name = cookie_name
        self.csrf_header = csrf_header.lower()
        self.session_ttl = int(session_ttl_seconds)
        self.require_origin_for_mutating = require_origin_for_mutating
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def set_port(self, port: int) -> None:
        """Rebind allowed Hosts to the actual listen port (loopback only)."""
        port = int(port)
        self.allowed_hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port,
                              "[::1]:%d" % port}

    @classmethod
    def for_port(cls, port: int, **kw) -> "HttpGuard":
        guard = cls(**kw)
        guard.set_port(port)
        return guard

    # -- sessions ------------------------------------------------------
    def issue_session(self, previous=None) -> Dict[str, str]:
        """Create a session; app.py sets the cookie and embeds the CSRF token."""
        session_id = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        with self._lock:
            self._prune_locked()
            if previous in self._sessions:
                session_id, csrf = previous, self._sessions[previous]["csrf"]
            elif len(self._sessions) >= 256:
                del self._sessions[min(self._sessions,key=lambda key:self._sessions[key]["expires_at"])]
            self._sessions[session_id] = {"csrf": csrf,
                                          "expires_at": time.time() + self.session_ttl}
        return {"session_id": session_id, "csrf_token": csrf,
                "set_cookie": self.cookie_header(session_id)}

    def cookie_header(self, session_id: str, secure: bool = False) -> str:
        parts = ["%s=%s" % (self.cookie_name, session_id), "Path=/",
                 "HttpOnly", "SameSite=Strict",
                 "Max-Age=%d" % self.session_ttl]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _prune_locked(self) -> None:
        now = time.time()
        for sid in [s for s, v in self._sessions.items() if v["expires_at"] < now]:
            del self._sessions[sid]

    def _session_from_cookie(self, headers: Dict[str, List[str]]) -> Optional[str]:
        for header in headers.get("cookie", []):
            for pair in header.split(";"):
                name, sep, value = pair.strip().partition("=")
                if sep and name == self.cookie_name:
                    return value
        return None

    # -- main check ----------------------------------------------------
    def check(self, method: str,
              headers: Union[Mapping[str, str], Iterable[Tuple[str, str]]],
              require_session: bool = False,
              require_csrf: Optional[bool] = None) -> Optional[str]:
        """Validate Host/Origin/Fetch-Metadata/session/CSRF.

        Returns the session id (or None for an allowed anonymous safe GET).
        Raises GuardError before any side effect on failure.  Mutating
        methods default to requiring session + CSRF + same Origin.
        """
        method = method.upper()
        mutating = method in MUTATING_METHODS
        if require_csrf is None:
            require_csrf = mutating
        if mutating:
            require_session = True
        h = _normalise_headers(headers)

        for key in ("cookie","sec-fetch-site",self.csrf_header,"content-type","content-length"):
            if len(h.get(key,[])) > 1:
                raise GuardError(400,"duplicate_header","重复请求头")
        hosts = h.get("host", [])
        if len(hosts) != 1 or hosts[0].lower() not in self.allowed_hosts:
            raise GuardError(400, "bad_host", "unrecognised Host header")
        host = hosts[0].lower()

        origins = h.get("origin", [])
        if len(origins) > 1:
            raise GuardError(400, "bad_origin", "multiple Origin headers")
        if origins:
            if origins[0].lower() != "http://" + host:
                raise GuardError(403, "cross_origin", "cross-origin request rejected")
        elif mutating and self.require_origin_for_mutating:
            raise GuardError(403, "missing_origin",
                             "mutating requests must carry a same-origin Origin")

        fetch_site = h.get("sec-fetch-site", [None])[0]
        if fetch_site is not None:
            allowed = {"same-origin"} if mutating else {"same-origin", "none"}
            if fetch_site.lower() not in allowed:
                raise GuardError(403, "cross_site", "cross-site request rejected")

        session_id = self._session_from_cookie(h)
        session = None
        if session_id:
            with self._lock:
                self._prune_locked()
                session = self._sessions.get(session_id)
        if require_session and session is None:
            raise GuardError(401, "no_session", "valid local session required")
        if require_csrf:
            presented = h.get(self.csrf_header, [None])[0]
            if session is None or not presented or not presented.isascii() or \
                    not secrets.compare_digest(presented, session["csrf"]):
                raise GuardError(403, "bad_csrf", "missing or invalid CSRF token")
        return session_id if session else None


# --------------------------------------------------------------------- bodies
def parse_content_length(headers: Union[Mapping[str, str],
                                        Iterable[Tuple[str, str]]],
                         limit: int = DEFAULT_BODY_LIMIT) -> int:
    h = _normalise_headers(headers)
    if h.get("transfer-encoding"):
        raise GuardError(400, "chunked_unsupported",
                         "chunked request bodies are not accepted")
    values = h.get("content-length", [])
    if len(values) != 1:
        raise GuardError(411, "bad_content_length",
                         "exactly one Content-Length header is required")
    try:
        if not re.fullmatch("[0-9]{1,10}", values[0]):
            raise ValueError
        length = int(values[0])
    except ValueError:
        raise GuardError(400, "bad_content_length", "invalid Content-Length")
    if length < 0:
        raise GuardError(400, "bad_content_length", "negative Content-Length")
    if length > limit:
        raise GuardError(413, "body_too_large",
                         "request body exceeds %d bytes" % limit)
    return length


def read_body_limited(rfile: Any, headers: Any,
                      limit: int = DEFAULT_BODY_LIMIT) -> bytes:
    length = parse_content_length(headers, limit=limit)
    body = rfile.read(length) if length else b""
    if len(body) != length:
        raise GuardError(400, "truncated_body", "request body ended early")
    return body


def read_json_body(rfile: Any, headers: Any,
                   limit: int = DEFAULT_BODY_LIMIT,
                   expect_dict: bool = True) -> Any:
    h = _normalise_headers(headers)
    content_type = (h.get("content-type", [""])[0] or "").lower()
    media, _, params = content_type.partition(";")
    if media.strip() != "application/json":
        raise GuardError(415, "bad_content_type", "Content-Type must be application/json")
    if params.strip() and params.strip() not in ("charset=utf-8", "charset=\"utf-8\""):
        raise GuardError(415, "bad_charset", "only charset=utf-8 is accepted")
    body = read_body_limited(rfile, headers, limit=limit)
    try:
        value = strict_loads(body.decode("utf-8"))
    except Exception:
        raise GuardError(400, "bad_json", "request body is not valid UTF-8 JSON")
    if expect_dict and not isinstance(value, dict):
        raise GuardError(400, "bad_json", "request body must be a JSON object")
    return value


# --------------------------------------------------------------------- CSV
_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r", "\n", "|", "%",
                    "＝", "＋", "－", "＠")


def csv_safe_cell(value: Any) -> Any:
    """Neutralise spreadsheet formula injection in a text cell.

    Numbers/bools/None pass through typed; strings whose first non-space
    character could start a formula get a leading apostrophe (Excel/Sheets
    plain-text marker).  The stored/JSON value is never altered -- this is
    an export-boundary transform only.
    """
    if value is None or isinstance(value, (int, float, bool)):
        return value
    text = str(value)
    stripped = re.sub(r"^[\s\ufeff\u200b-\u200f\x00-\x1f]+", "", text)
    if (stripped and stripped[0] in _FORMULA_LEADERS) or text.startswith(("\t","\r","\n")):
        return "'" + text
    return text


def csv_safe_row(row: Iterable[Any]) -> List[Any]:
    return [csv_safe_cell(v) for v in row]


def write_csv_safe(fileobj: Any, rows: Iterable[Iterable[Any]]) -> None:
    writer = csv.writer(fileobj)
    for row in rows:
        writer.writerow(csv_safe_row(row))


# --------------------------------------------------------------------- gzip
def accepts_gzip(accept_encoding: Optional[str]) -> bool:
    if not accept_encoding:
        return False
    best = None
    star = None
    for part in accept_encoding.split(","):
        token, _, params = part.strip().partition(";")
        token = token.strip().lower()
        q = 1.0
        for param in params.split(";"):
            param = param.strip()
            if param.lower().startswith("q="):
                try:
                    q = float(param[2:])
                except ValueError:
                    q = 0.0
        if token == "gzip":
            best = q
        elif token == "*":
            star = q
    effective = best if best is not None else star
    return bool(effective and 0 < effective <= 1)


def gzip_bytes(body: bytes, level: int = 3) -> bytes:
    return gzip.compress(body, compresslevel=level, mtime=0)


def maybe_gzip(body: bytes, accept_encoding: Optional[str],
               min_size: int = 2048, level: int = 3
               ) -> Tuple[bytes, Dict[str, str]]:
    """Return (body, headers). Never compress small bodies or non-gzip clients.

    Caller must not use this for SSE or secret-bearing responses.
    """
    headers = {"Content-Length": str(len(body)), "Vary": "Accept-Encoding"}
    if len(body) < min_size or not accepts_gzip(accept_encoding):
        return body, headers
    compressed = gzip_bytes(body, level=level)
    if len(compressed) >= len(body):
        return body, headers
    headers.update({"Content-Encoding": "gzip",
                    "Content-Length": str(len(compressed))})
    return compressed, headers


def security_headers(no_store: bool = True) -> Dict[str, str]:
    headers = {"X-Content-Type-Options": "nosniff",
               "Referrer-Policy": "no-referrer",
               "X-Frame-Options": "DENY"}
    if no_store:
        headers["Cache-Control"] = "no-store"
    return headers


__all__ = [
    "DEFAULT_BODY_LIMIT", "MUTATING_METHODS", "GuardError", "HttpGuard",
    "parse_content_length", "read_body_limited", "read_json_body",
    "csv_safe_cell", "csv_safe_row", "write_csv_safe",
    "accepts_gzip", "gzip_bytes", "maybe_gzip", "security_headers",
]
