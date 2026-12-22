# -*- coding: utf-8 -*-
"""Token storage: Windows DPAPI when available, labelled obfuscation otherwise.

Stdlib only, Python 3.9+.

On Windows secrets are protected with CryptProtectData (current-user scope,
UI forbidden) via ctypes.  A Windows DPAPI error blocks the save. On every other
platform secrets are merely *obfuscated* (XOR keystream, scheme name
``obfuscated-v1-NOT-ENCRYPTION``).  That fallback is reversible by anyone who
can read this file; it only keeps tokens out of plain sight in the JSON.
The scheme actually used is recorded in the store file so callers/UI can warn.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

SCHEME_DPAPI = "dpapi-current-user"
SCHEME_OBFUSCATED = "obfuscated-v1-NOT-ENCRYPTION"
_ENTROPY = b"amazon-research-workbench/token-store/v1"
PathLike = Union[str, "os.PathLike[str]"]


class SecurityError(Exception):
    """Raised when a secret cannot be protected/unprotected or a store is bad."""


# --------------------------------------------------------------------- atomic IO
def atomic_write_bytes(path: PathLike, data: bytes) -> Path:
    """Write *data* to *path* atomically (same-dir temp, fsync, os.replace)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".tmp", dir=str(target.parent)
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass  # Windows ACLs govern there; DPAPI is the real protection.
        os.replace(str(tmp), str(target))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target


def atomic_write_text(path: PathLike, text: str, encoding: str = "utf-8") -> Path:
    return atomic_write_bytes(path, text.encode(encoding))


def atomic_write_json(path: PathLike, obj: Any) -> Path:
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)
    return atomic_write_text(path, text + "\n", encoding="utf-8")


def mask_secret(secret: str) -> str:
    """Masked display value. Short secrets reveal nothing at all."""
    secret = str(secret or "")
    if len(secret) <= 8:
        return "\u2022\u2022\u2022\u2022"
    return "\u2022\u2022\u2022\u2022" + secret[-4:]


# --------------------------------------------------------------------- DPAPI
def _dpapi_available() -> bool:
    return sys.platform.startswith("win")


def _dpapi_crypt(data: bytes, protect: bool) -> bytes:
    """CryptProtectData / CryptUnprotectData via ctypes (Windows only)."""
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(raw: bytes) -> Any:
        buf = ctypes.create_string_buffer(raw, len(raw)) if raw else None
        return DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    blob_ptr = ctypes.POINTER(DATA_BLOB)
    for fn, desc in ((crypt32.CryptProtectData, wintypes.LPCWSTR),
                     (crypt32.CryptUnprotectData, ctypes.POINTER(wintypes.LPWSTR))):
        fn.argtypes = [blob_ptr, desc, blob_ptr, wintypes.LPVOID, wintypes.LPVOID,
                       wintypes.DWORD, blob_ptr]
        fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    in_blob, _in_buf = _blob(data)
    entropy_blob, _ent_buf = _blob(_ENTROPY)
    out_blob = DATA_BLOB()
    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob), "amazon-research-workbench",
            ctypes.byref(entropy_blob), None, None,
            CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None,
            ctypes.byref(entropy_blob), None, None,
            CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
        )
    if not ok:
        raise SecurityError("DPAPI %s failed (winerror=%s)"
                            % ("protect" if protect else "unprotect",
                               ctypes.get_last_error()))
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _obfuscate(data: bytes, salt: bytes) -> bytes:
    """XOR with a SHA-256 keystream. NOT encryption -- see module docstring."""
    out = bytearray()
    counter = 0
    while len(out) < len(data):
        out.extend(hashlib.sha256(_ENTROPY + salt + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(b ^ k for b, k in zip(data, out))


def protect_secret(plaintext: str) -> Dict[str, str]:
    """Return a JSON-serialisable record {scheme, data(base64), [salt]}."""
    raw = str(plaintext).encode("utf-8")
    if _dpapi_available():
        try:
            blob = _dpapi_crypt(raw, protect=True)
            return {"scheme": SCHEME_DPAPI,
                    "data": base64.b64encode(blob).decode("ascii")}
        except Exception as exc:
            raise SecurityError("Windows DPAPI 保护失败，未写入 Token") from exc
    salt = secrets.token_bytes(16)
    return {"scheme": SCHEME_OBFUSCATED,
            "salt": base64.b64encode(salt).decode("ascii"),
            "data": base64.b64encode(_obfuscate(raw, salt)).decode("ascii")}


def unprotect_secret(record: Dict[str, Any]) -> str:
    scheme = record.get("scheme")
    try:
        blob = base64.b64decode(str(record.get("data", "")), validate=True)
    except Exception as exc:
        raise SecurityError("stored secret is not valid base64") from exc
    if scheme == SCHEME_DPAPI:
        if not _dpapi_available():
            raise SecurityError("secret was DPAPI-protected on Windows; "
                                "it cannot be read on this platform")
        return _dpapi_crypt(blob, protect=False).decode("utf-8")
    if scheme == SCHEME_OBFUSCATED:
        try:
            salt = base64.b64decode(str(record.get("salt", "")), validate=True)
        except Exception as exc:
            raise SecurityError("stored secret salt is not valid base64") from exc
        if len(salt) != 16 or not blob:
            raise SecurityError("stored secret is incomplete")
        return _obfuscate(blob, salt).decode("utf-8")
    raise SecurityError("unknown secret scheme: %r" % (scheme,))


def current_scheme() -> str:
    """Scheme protect_secret() will use on this machine (best effort)."""
    return SCHEME_DPAPI if _dpapi_available() else SCHEME_OBFUSCATED


# --------------------------------------------------------------------- token store
def _normalise_tokens(items: Iterable[Any]) -> List[Dict[str, str]]:
    """[{label, token}] deduped by token value, order preserved."""
    out: List[Dict[str, str]] = []
    seen = set()
    for i, item in enumerate(items or []):
        if isinstance(item, dict):
            token = str(item.get("token", "")).strip()
            label = str(item.get("label", "")).strip() or "Token %d" % (i + 1)
        else:
            token, label = str(item).strip(), "Token %d" % (i + 1)
        if token and token not in seen:
            if not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
                raise SecurityError("Token 格式无效，未覆盖原件")
            base = label
            suffix = 2
            while any(t["label"] == label for t in out):
                label = f"{base} ({suffix})"
                suffix += 1
            if token in label:
                raise SecurityError("请勿将 Token 填入名称")
            seen.add(token)
            out.append({"label": label, "token": token})
    return out


class TokenStore:
    """JSON token store with DPAPI/obfuscated secrets and atomic writes.

    File shape::

        {"version": 1, "scheme": <scheme>, "warning": <only if obfuscated>,
         "tokens": [{"id": ..., "label": ..., "secret": {scheme, data}}]}
    """

    def __init__(self, path: PathLike) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    # -- raw file ------------------------------------------------------
    def _read_raw(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "tokens": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            # Never silently treat a corrupt store as empty: that would let a
            # later save wipe the user's tokens.
            raise SecurityError("token store is unreadable: %s" % self.path) from exc
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("tokens"), list):
            raise SecurityError("token store has unexpected shape: %s" % self.path)
        return data

    def scheme(self) -> str:
        raw = self._read_raw()
        return str(raw.get("scheme") or current_scheme())

    def is_encrypted(self) -> bool:
        return self.scheme() == SCHEME_DPAPI

    # -- public API ----------------------------------------------------
    def load_tokens(self) -> List[Dict[str, str]]:
        """[{id, label, token, source:'secure-store'}] in stored order."""
        out = []
        for entry in self._read_raw()["tokens"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("secret"), dict):
                raise SecurityError("Token 记录损坏，请从可信本地副本恢复")
            try:
                token = unprotect_secret(entry["secret"])
                if not token or not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
                    raise SecurityError("Token 内容损坏")
            except Exception as exc:
                raise SecurityError("无法解密 Token，请使用原 Windows 用户或恢复备份") from exc
            label = str(entry.get("label") or "").strip()
            if not label or token in label or any(t["label"] == label or t["token"] == token for t in out):
                raise SecurityError("Token 记录重复或标签无效，请检查原件")
            out.append({"id": str(entry.get("id") or ""), "label": label,
                        "token": token, "source": "secure-store"})
        return out

    def save_tokens(self, tokens: Iterable[Any]) -> List[Dict[str, str]]:
        """Replace the stored list; returns the normalised [{label, token}]."""
        normalised = _normalise_tokens(tokens)
        with self._lock:
            existing_ids = {e["token"]: e["id"] for e in self.load_tokens()}
            records = []
            scheme = current_scheme()
            for item in normalised:
                secret = protect_secret(item["token"])
                if unprotect_secret(secret) != item["token"]:
                    raise SecurityError("Token 回读校验失败")
                scheme = secret["scheme"]
                records.append({
                    "id": existing_ids.get(item["token"]) or secrets.token_hex(8),
                    "label": item["label"],
                    "secret": secret,
                })
            payload: Dict[str, Any] = {"version": 1, "scheme": scheme, "tokens": records}
            if scheme != SCHEME_DPAPI:
                payload["warning"] = (
                    "Secrets below are OBFUSCATED, not encrypted (no Windows "
                    "DPAPI on this platform). Anyone with this file and the "
                    "source code can recover them."
                )
            atomic_write_json(self.path, payload)
        return normalised

    def add_token(self, label: str, token: str) -> List[Dict[str, str]]:
        tokens = [{"label": t["label"], "token": t["token"]} for t in self.load_tokens()]
        tokens.append({"label": label, "token": token})
        return self.save_tokens(tokens)

    def remove_by_label(self, label: str) -> List[Dict[str, str]]:
        tokens = [{"label": t["label"], "token": t["token"]}
                  for t in self.load_tokens() if t["label"] != label]
        return self.save_tokens(tokens)

    def clear(self) -> None:
        self.save_tokens([])

    def masked(self) -> List[Dict[str, str]]:
        return [{"id": t["id"], "label": t["label"], "source": t["source"],
                 "masked": mask_secret(t["token"])} for t in self.load_tokens()]

    # -- migration -----------------------------------------------------
    def migrate_from_config(self, config_path: PathLike,
                            strip_plaintext: bool = True) -> Dict[str, Any]:
        """Merge tokens from legacy config.local.json into this store.

        Reads ``xydc_mcp_tokens`` ([{label, token}] or [str]) and the legacy
        single ``xydc_mcp_token``.  Existing store tokens keep their order and
        are never dropped; config tokens not already present are appended
        (legacy single token first among the config ones, matching app.py).
        Plaintext keys are removed from the config -- other config keys are
        preserved -- only after the new store is written and re-read verified
        to decrypt back to exactly the merged token set.
        """
        cfg_path = Path(config_path)
        result: Dict[str, Any] = {"migrated": 0, "total": 0, "labels": [],
                                  "scheme": current_scheme(), "verified": False,
                                  "stripped_plaintext": False}
        if not cfg_path.exists():
            result["total"] = len(self.load_tokens())
            return result
        try:
            config = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SecurityError("legacy config is unreadable: %s" % cfg_path) from exc
        if not isinstance(config, dict):
            raise SecurityError("legacy config has unexpected shape: %s" % cfg_path)

        if not set(config).intersection({"xydc_mcp_token","xydc_mcp_tokens"}):
            return result
        if not isinstance(config.get("xydc_mcp_token",""),str) or not isinstance(config.get("xydc_mcp_tokens",[]),list):
            raise SecurityError("旧 Token 配置格式不正确，未覆盖原件")
        for item in config.get("xydc_mcp_tokens",[]):
            if not (isinstance(item,str) or (isinstance(item,dict) and isinstance(item.get("token"),str))):
                raise SecurityError("旧 Token 项格式不正确，未覆盖原件")
        from_config: List[Dict[str, str]] = []
        legacy = str(config.get("xydc_mcp_token", "") or "").strip()
        if legacy:
            from_config.append({"label": "默认 Token", "token": legacy})
        raw_list = config.get("xydc_mcp_tokens")
        if isinstance(raw_list, list):
            from_config.extend(_normalise_tokens(raw_list))
        from_config = _normalise_tokens(from_config)

        existing = [{"label": t["label"], "token": t["token"]} for t in self.load_tokens()]
        existing_values = {t["token"] for t in existing}
        merged = _normalise_tokens(existing + [t for t in from_config if t["token"] not in existing_values])
        result["migrated"] = len(merged) - len(existing)
        result["total"] = len(merged)
        result["labels"] = [t["label"] for t in merged]

        if merged != existing or not self.path.exists():
            self.save_tokens(merged)
        # Verify round-trip before touching the plaintext config.
        reloaded = [t["token"] for t in self.load_tokens()]
        if reloaded != [t["token"] for t in merged]:
            raise SecurityError("token store verification failed; "
                                "plaintext config left untouched")
        result["verified"] = True
        result["scheme"] = self.scheme()

        if strip_plaintext and ("xydc_mcp_token" in config or "xydc_mcp_tokens" in config):
            config.pop("xydc_mcp_token", None)
            config.pop("xydc_mcp_tokens", None)
            atomic_write_json(cfg_path, config)
            result["stripped_plaintext"] = True
        return result


__all__ = [
    "SCHEME_DPAPI", "SCHEME_OBFUSCATED", "SecurityError", "TokenStore",
    "atomic_write_bytes", "atomic_write_text", "atomic_write_json",
    "mask_secret", "protect_secret", "unprotect_secret", "current_scheme",
]
