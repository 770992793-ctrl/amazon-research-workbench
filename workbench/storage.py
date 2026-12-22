# -*- coding: utf-8 -*-
"""SQLite storage core: migrations, payloads, FTS5 search, backup, paging.

Stdlib only, Python 3.9+.  Connections use manual transaction control
(``isolation_level=None``); write paths here wrap work in BEGIN IMMEDIATE.
Payloads are stored whole (gzip-compressed when large) -- never truncated,
so a stored JSON document always parses back.
"""
from __future__ import annotations

import base64
from contextlib import closing
import gzip
import hashlib
import json
import os
import re
import sqlite3
import time
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

PathLike = Union[str, "os.PathLike[str]"]
SCHEMA_VERSION = 5
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class StorageError(Exception):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: PathLike, readonly: bool = False, wal: bool = False,
            busy_timeout_ms: int = 5000) -> sqlite3.Connection:
    """Open a connection with FK on, FULL synchronous, manual transactions.

    WAL is opt-in: only enable it after confirming the deployed SQLite build
    contains the WAL-reset fix (see spec appendix 1, section 4.1).
    """
    if readonly:
        uri = Path(db_path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, isolation_level=None,
                               check_same_thread=False)
    else:
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), isolation_level=None,
                               check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=%d" % int(busy_timeout_ms))
    conn.execute("PRAGMA synchronous=FULL")
    if wal and not readonly:
        conn.execute("PRAGMA journal_mode=WAL")
    return conn


# --------------------------------------------------------------------- schema
def _table_columns(conn: sqlite3.Connection, table: str) -> List[str]:
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def _ensure_core_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS product_facts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, site TEXT NOT NULL,
        asin TEXT NOT NULL, field TEXT NOT NULL, value_json TEXT NOT NULL,
        unit TEXT NOT NULL DEFAULT '', scope TEXT NOT NULL DEFAULT '', period TEXT NOT NULL DEFAULT '',
        source_tool TEXT NOT NULL DEFAULT '', observed_at TEXT NOT NULL, cost_ref TEXT NOT NULL DEFAULT '')""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_product_facts_lookup "
                 "ON product_facts(site, asin, field, observed_at DESC)")
    conn.execute("""CREATE TABLE IF NOT EXISTS usage_metrics(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, site TEXT NOT NULL DEFAULT '',
        credits_cost REAL NOT NULL DEFAULT 0, points_cost REAL NOT NULL DEFAULT 0,
        clicks INTEGER NOT NULL DEFAULT 0, elapsed_ms INTEGER NOT NULL DEFAULT 0,
        candidate_count INTEGER NOT NULL DEFAULT 0, meta_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_metrics_time ON usage_metrics(created_at DESC)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS payloads(
               id TEXT PRIMARY KEY,
               sha256 TEXT NOT NULL UNIQUE,
               content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
               encoding TEXT NOT NULL DEFAULT 'identity',
               byte_len INTEGER NOT NULL,
               stored_len INTEGER NOT NULL,
               data BLOB NOT NULL,
               created_at TEXT NOT NULL)"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS search_docs(
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               kind TEXT NOT NULL,
               ref_id TEXT NOT NULL,
               title TEXT NOT NULL DEFAULT '',
               body TEXT NOT NULL DEFAULT '',
               updated_at TEXT NOT NULL,
               UNIQUE(kind, ref_id))"""
    )


# (index name, table, required columns, DDL) -- created only when the legacy
# table/columns exist, so migrate() is safe before or after app.init_db().
_INDEXES: List[Tuple[str, str, Tuple[str, ...], str]] = [
    ("idx_candidates_site_status_id", "candidates", ("site", "status", "id"),
     "CREATE INDEX IF NOT EXISTS idx_candidates_site_status_id "
     "ON candidates(site, status, id DESC)"),
    ("idx_candidates_watch", "candidates", ("watch", "id"),
     "CREATE INDEX IF NOT EXISTS idx_candidates_watch "
     "ON candidates(id DESC) WHERE watch=1"),
    ("idx_candidates_site_asin", "candidates", ("site", "asin"),
     "CREATE INDEX IF NOT EXISTS idx_candidates_site_asin ON candidates(site, asin)"),
    ("idx_history_kind_id", "history", ("kind", "id"),
     "CREATE INDEX IF NOT EXISTS idx_history_kind_id ON history(kind, id DESC)"),
    ("idx_evidence_asin_id", "evidence", ("asin", "id"),
     "CREATE INDEX IF NOT EXISTS idx_evidence_asin_id ON evidence(asin, id DESC)"),
    ("idx_checklist_asin_id", "checklist", ("asin", "id"),
     "CREATE INDEX IF NOT EXISTS idx_checklist_asin_id ON checklist(asin, id)"),
    ("idx_snap_site_asin_id", "candidate_snapshots", ("site", "asin", "id"),
     "CREATE INDEX IF NOT EXISTS idx_snap_site_asin_id "
     "ON candidate_snapshots(site, asin, id DESC)"),
    ("idx_search_docs_kind", "search_docs", ("kind", "id"),
     "CREATE INDEX IF NOT EXISTS idx_search_docs_kind ON search_docs(kind, id DESC)"),
]


def ensure_indexes(conn: sqlite3.Connection) -> List[str]:
    """Create performance indexes for whichever tables currently exist."""
    created = []
    for name, table, cols, ddl in _INDEXES:
        have = _table_columns(conn, table)
        if have and all(c in have for c in cols):
            conn.execute(ddl)
            created.append(name)
    return created


def probe_fts5(conn: sqlite3.Connection) -> Dict[str, bool]:
    """Probe FTS5 and the trigram tokenizer with throwaway temp tables."""
    result = {"fts5": False, "trigram": False}
    for key, tokenize in (("fts5", ""), ("trigram", ", tokenize='trigram'")):
        try:
            conn.execute("CREATE VIRTUAL TABLE temp._wb_probe USING fts5(x%s)" % tokenize)
            conn.execute("DROP TABLE temp._wb_probe")
            result[key] = True
        except sqlite3.Error:
            try:
                conn.execute("DROP TABLE IF EXISTS temp._wb_probe")
            except sqlite3.Error:
                pass
    return result


def _ensure_fts(conn: sqlite3.Connection) -> Dict[str, bool]:
    probe = probe_fts5(conn)
    if probe["fts5"]:
        tokenize = ", tokenize='trigram'" if probe["trigram"] else ""
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5("
            "kind UNINDEXED, ref_id UNINDEXED, title, body%s)" % tokenize)
    return probe


def migrate(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Apply schema migrations keyed on PRAGMA user_version (idempotent).

    Safe to run before app.init_db() creates the legacy tables and again
    afterwards: core tables/indexes are ensured on every call, the version
    stamp only moves forward.  Returns {from_version, to_version, fts5, trigram}.
    """
    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if current > SCHEMA_VERSION:
        raise StorageError("数据库版本较新，拒绝降级")
    conn.execute("BEGIN IMMEDIATE")
    try:
        _ensure_core_tables(conn)
        columns = _table_columns(conn, "paid_tasks")
        if columns:
            for key, ddl in (("provider", "TEXT NOT NULL DEFAULT 'xydc'"),
                             ("billing_unit", "TEXT NOT NULL DEFAULT 'credits'"),
                             ("price_version", "TEXT NOT NULL DEFAULT ''"),
                             ("audit_balance_delta", "REAL"), ("reconciled_balance", "REAL"),
                             ("owner_hash", "TEXT NOT NULL DEFAULT ''"),
                             ("cost_source", "TEXT NOT NULL DEFAULT ''")):
                if key not in columns:
                    conn.execute(f"ALTER TABLE paid_tasks ADD COLUMN {key} {ddl}")
        probe = _ensure_fts(conn)
        ensure_indexes(conn)
        if current < SCHEMA_VERSION:
            conn.execute("PRAGMA user_version=%d" % SCHEMA_VERSION)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return {"from_version": current, "to_version": max(current, SCHEMA_VERSION),
            "fts5": probe["fts5"], "trigram": probe["trigram"]}


# --------------------------------------------------------------------- payloads
def put_payload(conn: sqlite3.Connection, data: Union[bytes, str],
                content_type: str = "application/octet-stream") -> str:
    """Store *data* whole, deduped by sha256; returns the payload id.

    No truncation at any size.  Caller owns the transaction (or autocommit).
    """
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    digest = hashlib.sha256(raw).hexdigest()
    row = conn.execute("SELECT id FROM payloads WHERE sha256=?", (digest,)).fetchone()
    if row:
        return str(row[0])
    if len(raw) > 4096:
        stored, encoding = gzip.compress(raw, compresslevel=6), "gzip"
        if len(stored) >= len(raw):
            stored, encoding = raw, "identity"
    else:
        stored, encoding = raw, "identity"
    conn.execute(
        "INSERT OR IGNORE INTO payloads"
        "(id, sha256, content_type, encoding, byte_len, stored_len, data, created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (digest, digest, content_type, encoding, len(raw), len(stored),
         sqlite3.Binary(stored), utc_now()))
    return digest


def get_payload(conn: sqlite3.Connection, payload_id: str) -> bytes:
    row = conn.execute(
        "SELECT sha256, encoding, byte_len, data FROM payloads WHERE id=?",
        (payload_id,)).fetchone()
    if row is None:
        raise StorageError("payload not found: %s" % payload_id)
    raw = gzip.decompress(bytes(row[3])) if row[1] == "gzip" else bytes(row[3])
    if len(raw) != int(row[2]) or hashlib.sha256(raw).hexdigest() != row[0]:
        raise StorageError("payload integrity check failed: %s" % payload_id)
    return raw


def put_json_payload(conn: sqlite3.Connection, obj: Any) -> str:
    return put_payload(conn, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       content_type="application/json")


def get_json_payload(conn: sqlite3.Connection, payload_id: str) -> Any:
    return json.loads(get_payload(conn, payload_id).decode("utf-8"))


# --------------------------------------------------------------------- search
def index_document(conn: sqlite3.Connection, kind: str, ref_id: Any,
                   title: str, body: str) -> None:
    """Upsert a searchable document (FTS5 when available, LIKE fallback)."""
    ref = str(ref_id)
    conn.execute(
        "INSERT INTO search_docs(kind, ref_id, title, body, updated_at)"
        " VALUES(?,?,?,?,?) ON CONFLICT(kind, ref_id) DO UPDATE SET"
        " title=excluded.title, body=excluded.body, updated_at=excluded.updated_at",
        (kind, ref, title or "", body or "", utc_now()))
    if _has_table(conn, "search_fts"):
        conn.execute("DELETE FROM search_fts WHERE kind=? AND ref_id=?", (kind, ref))
        conn.execute("INSERT INTO search_fts(kind, ref_id, title, body) VALUES(?,?,?,?)",
                     (kind, ref, title or "", body or ""))


def delete_document(conn: sqlite3.Connection, kind: str, ref_id: Any) -> None:
    ref = str(ref_id)
    conn.execute("DELETE FROM search_docs WHERE kind=? AND ref_id=?", (kind, ref))
    if _has_table(conn, "search_fts"):
        conn.execute("DELETE FROM search_fts WHERE kind=? AND ref_id=?", (kind, ref))


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() is not None


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_documents(conn: sqlite3.Connection, query: str, kind: Optional[str] = None,
                     limit: int = 50) -> List[Dict[str, Any]]:
    """Literal substring search. FTS5 for >=3 chars, bounded LIKE otherwise."""
    q = (query or "").strip()[:200]
    limit = max(1, min(int(limit), 200))
    if not q:
        return []
    fts = conn.execute("SELECT sql FROM sqlite_master WHERE name='search_fts'").fetchone()
    if len(q)>=3 and fts and "trigram" in fts[0].lower():
        phrase = '"' + q.replace('"', '""') + '"'
        sql = ("SELECT kind, ref_id, title FROM search_fts WHERE search_fts MATCH ?")
        params: List[Any] = [phrase]
        if kind:
            sql += " AND kind=?"
            params.append(kind)
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        try:
            rows = conn.execute(sql, params).fetchall()
            return [{"kind": r[0], "ref_id": r[1], "title": r[2]} for r in rows]
        except sqlite3.Error:
            pass  # fall through to LIKE; never surface FTS syntax errors
    like = "%" + _like_escape(q) + "%"
    sql = ("SELECT kind, ref_id, title FROM search_docs"
           " WHERE (title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')")
    params = [like, like]
    if kind:
        sql += " AND kind=?"
        params.append(kind)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    return [{"kind": r[0], "ref_id": r[1], "title": r[2]} for r in rows]


# --------------------------------------------------------------------- paging
def encode_cursor(last_id: int) -> str:
    raw = json.dumps({"id": int(last_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: Optional[str]) -> Optional[int]:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(padded.encode("ascii"))
                           .decode("utf-8"))["id"]
        return int(value)
    except Exception as exc:
        raise StorageError("invalid cursor") from exc


def paginate_by_id(conn: sqlite3.Connection, table: str, columns: Sequence[str],
                   cursor: Optional[str] = None, limit: int = 50,
                   where: str = "", params: Sequence[Any] = (),
                   order: str = "DESC") -> Dict[str, Any]:
    """Keyset page over integer ``id``. *where* is trusted caller SQL with ?s."""
    if not _IDENT.match(table) or not columns or \
            not all(_IDENT.match(c) for c in columns):
        raise StorageError("invalid table/column name")
    if order not in ("ASC", "DESC"):
        raise StorageError("invalid order")
    limit = max(1, min(int(limit), 100))
    last_id = decode_cursor(cursor)
    clauses, args = [], list(params)
    if where:
        clauses.append("(%s)" % where)
    if last_id is not None:
        clauses.append("id %s ?" % ("<" if order == "DESC" else ">"))
        args.append(last_id)
    selected = list(columns) if "id" in columns else ["id", *columns]
    sql = "SELECT %s FROM %s" % (", ".join(selected), table)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id %s LIMIT ?" % order
    args.append(limit + 1)
    rows = [dict(r) if isinstance(r, sqlite3.Row) else dict(zip(selected, r))
            for r in conn.execute(sql, args).fetchall()]
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = encode_cursor(items[-1]["id"]) if has_more and items else None
    if "id" not in columns:
        for item in items:
            item.pop("id",None)
    return {"items":items,"has_more":has_more,"next_cursor":next_cursor}


# --------------------------------------------------------------------- backup
def verify_database(path: PathLike) -> Dict[str, Any]:
    """integrity_check + foreign_key_check + table inventory for a DB file."""
    p = Path(path)
    if not p.exists():
        raise StorageError("database not found: %s" % p)
    with closing(connect(p, readonly=True)) as conn:
        integrity = [r[0] for r in conn.execute("PRAGMA integrity_check")]
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    return {"ok": integrity == ["ok"] and not fk, "integrity": integrity,
            "foreign_key_violations": len(fk), "user_version": version,
            "tables": tables, "bytes": p.stat().st_size}


def backup_database(source: Union[PathLike, sqlite3.Connection],
                    dest_path: PathLike) -> Dict[str, Any]:
    """Online-backup *source* to *dest_path* (temp file, verify, replace)."""
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(source,sqlite3.Connection) and Path(source).resolve()==dest.resolve():
        raise StorageError("backup and destination are the same file")
    if any(Path(str(dest)+s).exists() for s in ("-wal","-shm","-journal")):
        raise StorageError("destination is not a closed standalone database")
    tmp = dest.with_name(dest.name+".tmp-"+secrets.token_hex(8))
    own_conn = not isinstance(source,sqlite3.Connection)
    src = connect(source, readonly=True) if own_conn else source
    try:
        with closing(sqlite3.connect(str(tmp))) as dst:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
        report = verify_database(tmp)
        if not report["ok"]:
            raise StorageError("backup verification failed")
        os.replace(str(tmp),str(dest))
        report["path"] = str(dest)
        return report
    finally:
        if own_conn:
            src.close()
        tmp.unlink(missing_ok=True)


def restore_database(backup_path: PathLike, dest_path: PathLike) -> Dict[str, Any]:
    """Offline only. Verify source and copy; caller must close all connections."""
    if not verify_database(backup_path)["ok"]:
        raise StorageError("refusing to restore an unverified backup")
    return backup_database(backup_path,dest_path)


__all__ = [
    "SCHEMA_VERSION", "StorageError", "utc_now", "connect", "migrate",
    "ensure_indexes", "probe_fts5", "put_payload", "get_payload",
    "put_json_payload", "get_json_payload", "index_document",
    "delete_document", "search_documents", "encode_cursor", "decode_cursor",
    "paginate_by_id", "verify_database", "backup_database", "restore_database",
]
