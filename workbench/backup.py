"""Closed-schema, two-phase JSON backup/restore. Only trusted local backups belong here."""
import base64
import re
import gzip
import hashlib
import io
import json
import math
import secrets
import time
from datetime import datetime
from contextlib import closing
import sqlite3

from . import storage, validation as valid, voc

TABLES = ("candidates","history","evidence","sourcing","checklist","skills",
          "detail_cache","category_cache","paid_tasks","search_cache","candidate_snapshots",
          "skill_releases","import_batches","imported_rows","voc_reviews","compliance_checks",
          "keyword_obs","payloads","search_docs","product_facts","usage_metrics")
V5_DEFAULTS = dict(owner_hash="",reconciled_balance=None,cost_source="")
UNIQUE_KEYS = {"voc_reviews":("fingerprint",),"search_docs":("kind","ref_id"),"payloads":("sha256",)}
V3_FIELDS = {"sourcing":{"site"},"candidate_snapshots":{"mode"},
             "voc_reviews":{"source","fingerprint","review_date"},"keyword_obs":{"batch_id"}}
V4_DEFAULTS = dict(provider="xydc",billing_unit="credits",price_version="",audit_balance_delta=None)
JSON_COLUMNS = {"raw_json","payload_json","options_json","result_json","data_json","gate_json","meta_json"}
MAX_FILE = 95 * 1024 * 1024


def digest(payload):
    data = json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def export(conn, stamp):
    """All app data in a single consistent snapshot; no token tables, no FTS shadow tables."""
    conn.execute("BEGIN")
    tables = {}
    for name in TABLES:
        rows = []
        for record in conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid'):
            row = dict(record)
            if name=="payloads":
                row["data"] = {"__bytes_b64__":base64.b64encode(row["data"]).decode("ascii")}
            rows.append(row)
        tables[name] = rows
    payload = {"exported_at":stamp,"schema_version":storage.SCHEMA_VERSION,
               "manifest":{k:len(v) for k,v in tables.items()},"data":tables}
    payload["sha256"] = digest(payload)
    return payload


def _blob(row):
    value = row["data"]
    if not isinstance(value,dict) or set(value)!={"__bytes_b64__"} or not isinstance(value["__bytes_b64__"],str):
        raise ValueError("二进制数据格式不正确")
    try:
        raw = base64.b64decode(value["__bytes_b64__"],validate=True)
        if len(raw)!=row["stored_len"] or row["encoding"] not in ("identity","gzip"):
            raise ValueError("二进制记录元数据不匹配")
        if row["encoding"]=="gzip":
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as fh:
                data = fh.read(32*2**20+1)
        else:
            data = raw
        if (len(data)>32*2**20 or len(data)!=row["byte_len"] or
                row["id"]!=row["sha256"] or hashlib.sha256(data).hexdigest()!=row["sha256"]):
            raise ValueError("二进制记录校验失败")
        return raw
    except (OSError,EOFError,ValueError,TypeError) as exc:
        raise ValueError("无法校验备份中的二进制数据") from exc


def validate(conn,payload,warnings=None):
    warnings = [] if warnings is None else warnings
    if not isinstance(payload,dict) or type(payload.get("schema_version")) is not int or payload.get("schema_version") not in (2,3,4,5):
        raise ValueError("只支持 v2 至 v5 完整备份")
    version = payload["schema_version"]
    if version>storage.SCHEMA_VERSION or version>conn.execute("PRAGMA user_version").fetchone()[0]:
        raise ValueError("备份版本较新，拒绝恢复到旧版")
    required=set(TABLES if version>=5 else TABLES[:-2])
    data,manifest = payload.get("data"),payload.get("manifest")
    if not isinstance(data,dict) or not isinstance(manifest,dict) or set(data)!=required or set(manifest)!=required:
        raise ValueError("不是完整备份，存在未知或缺失的数据表")
    checksum = digest({k:v for k,v in payload.items() if k!="sha256"})
    if version>=3 and checksum!=payload.get("sha256"):
        raise ValueError("备份校验码不匹配，文件可能损坏或被修改")
    decoded = {}
    for name in TABLES:
        if name not in required:
            decoded[name]=[]
            continue
        rows = data[name]
        if type(manifest[name]) is not int or not isinstance(rows,list) or len(rows)!=manifest[name]:
            raise ValueError(f"{name} 行数与清单不符")
        info = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        schema = {r[1]:r[2].upper() for r in info}
        if version==2:
            for key in V3_FIELDS.get(name,()):
                schema.pop(key,None)
        not_null = {r[1] for r in info if r[3]}
        pks = [r[1] for r in info if r[5]]
        seen = set()
        unique = set()
        items = []
        for index,row in enumerate(rows,1):
            key = "row"
            try:
                if not isinstance(row,dict):
                    raise ValueError("记录必须为对象")
                if version<4 and name=="paid_tasks":
                    row = {**V4_DEFAULTS,**row}
                    if any(row[k]!=v for k,v in V4_DEFAULTS.items()):
                        key = "provider/billing_unit"
                        raise ValueError("旧版不能携带双源账本")
                if version<5 and name=="paid_tasks":
                    if set(row)&set(V5_DEFAULTS):
                        raise ValueError("旧版不能携带新版审计字段")
                    row={**row,**V5_DEFAULTS}
                if set(row)!=set(schema):
                    key = ",".join(sorted(set(row)^set(schema)))
                    raise ValueError(f"{name} 列与版本不匹配，未覆盖本地数据")
                item = dict(row)
                for key,value in row.items():
                    if value is None:
                        if key in not_null:
                            raise ValueError("必填字段为空")
                        continue
                    field_type = schema[key]
                    if field_type=="BLOB":
                        item[key]=_blob(row)
                    elif field_type=="TEXT" and not isinstance(value,str):
                        raise ValueError(f"{name}.{key} 不是文本")
                    elif field_type=="INTEGER" and (type(value) is not int or not -2**63<=value<2**63):
                        raise ValueError(f"{name}.{key} 不是有效整数")
                    elif field_type=="REAL" and (type(value) not in (int,float) or not math.isfinite(value)):
                        raise ValueError(f"{name}.{key} 数值无效")
                    if key in JSON_COLUMNS:
                        obj = valid.strict_loads(value)
                        expected = list if key=="options_json" else dict
                        if not isinstance(obj,expected):
                            raise ValueError(f"{name}.{key} JSON 格式无效")
                    if key=="value_json":
                        valid.strict_loads(value)
                    if key=="site" and not (name=="usage_metrics" and value==""):
                        if name in ("detail_cache","category_cache"):
                            value = value.removeprefix("sorftime:")
                        if value!=valid.site(value):
                            raise ValueError("站点无效")
                    if key=="asin" and value:
                        valid.asin(value)
                if name in ("candidates","candidate_snapshots","evidence","detail_cache","checklist"):
                    key="asin"
                    valid.asin(row["asin"])
                if name=="sourcing" and row.get("product_link"):
                    key = "product_link"
                    link = row[key]
                    # Legacy text remains inert through subsequent v4 round trips.
                    if version in (2,3,4,5) and re.fullmatch(r"(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}(?:/[^\s<>]*)?",link):
                        warnings.append(f"{name} 第 {index} 行 {key} 无协议，仅保留纯文本")
                    else:
                        valid.link(link)
                if name=="paid_tasks":
                    key="provider/billing_unit/price_version"
                    if ((item["provider"],item["billing_unit"]) not in (("xydc","credits"),("sorftime","points"))
                            or not isinstance(item["price_version"],str)
                            or (item["provider"]=="sorftime" and not item["price_version"])):
                        raise ValueError("计费来源、单位或价格版本无效")
                if name=="paid_tasks" and item["status"]=="running":
                    item["status"]="unknown"
                if name=="voc_reviews":
                    key="rating/asin/body"
                    norm = voc.normalize_reviews([row])
                    if not norm:
                        raise ValueError("评论缺少正文")
                    if version==2:
                        item["fingerprint"]=norm[0]["fingerprint"]
                if name in UNIQUE_KEYS and not (name=="voc_reviews" and version==2):
                    key=",".join(UNIQUE_KEYS[name])
                    values=tuple(item[k] for k in UNIQUE_KEYS[name])
                    if None not in values and values in unique:
                        raise ValueError("唯一键重复")
                    unique.add(values)
                key = ",".join(pks)
                pk = tuple(row[k] for k in pks)
                if any(v is None for v in pk) or pk in seen:
                    raise ValueError(f"{name} 主键缺失或重复")
                if pks==["id"] and schema["id"]=="INTEGER":
                    valid.rowid(row["id"])
                seen.add(pk)
                items.append(item)
            except (ValueError,TypeError,KeyError,OverflowError) as exc:
                raise ValueError(f"{name} 第 {index} 行 {key}：{exc}") from exc
        decoded[name] = items
    batches = {b["id"]:b["site"] for b in decoded["import_batches"]}
    for name in ("imported_rows","keyword_obs"):
        for index,item in enumerate(decoded[name],1):
            bid = item.get("batch_id")
            if (name=="imported_rows" or bid is not None) and (bid not in batches or batches[bid]!=item["site"]):
                raise ValueError(f"{name} 第 {index} 行 batch_id/site 导入记录的批次或站点不一致")
    if version==2:
        seen = set()
        for r in decoded["voc_reviews"]:
            fp = r["fingerprint"]
            if fp in seen:
                r["fingerprint"] = None
            seen.add(fp)
    return checksum,decoded


def restore(conn,decoded):
    """Caller holds the write gate. No untrusted identifiers enter SQL."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        for name in reversed(TABLES):
            if name!="paid_tasks":
                conn.execute(f'DELETE FROM "{name}"')
        for name in TABLES:
            records = decoded[name]
            if not records:
                continue
            fields = list(records[0])
            columns = ",".join('"'+c+'"' for c in fields)
            marks = ",".join("?" for _ in fields)
            conflict = " OR IGNORE" if name=="paid_tasks" else ""
            conn.executemany(f'INSERT{conflict} INTO "{name}"({columns}) VALUES({marks})',
                             (tuple(row[c] for c in fields) for row in records))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='search_fts'").fetchone():
            conn.execute("DELETE FROM search_fts")
            conn.execute("INSERT INTO search_fts(kind,ref_id,title,body) SELECT kind,ref_id,title,body FROM search_docs")
        if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("恢复后完整性校验失败")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def request(server,session,data,db,path):
    payload = data.get("backup")
    if not isinstance(payload,dict):
        raise ValueError("请提供完整备份")
    with closing(db()) as conn:
        warnings = []
        signature,decoded = validate(conn,payload,warnings)
        extra = {"warnings":warnings} if warnings else {}
        if not data.get("confirm"):
            token = secrets.token_urlsafe(32)
            server.restore_ticket = (session,signature,token,time.monotonic()+300,server.revision)
            return {**extra,"needs_confirmation":True,"restore_token":token,"manifest":payload["manifest"],
                    "version":payload["schema_version"],"exported_at":payload.get("exported_at"),
                    "current":{name:conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in TABLES}}
        ticket = getattr(server,"restore_ticket",None)
        if (data["confirm"] is not True or not ticket or ticket[:3]!=(session,signature,data.get("restore_token"))
                or ticket[3]<time.monotonic() or ticket[4]!=server.revision):
            raise ValueError("恢复确认已过期或本地数据已变化，请重新预览")
        server.restore_ticket = None
        destination = path.parent/"backups"/("pre-restore-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".sqlite3")
        try:
            storage.backup_database(path,destination)
        except (storage.StorageError,sqlite3.Error,OSError) as exc:
            raise ValueError("无法创建并验证恢复前快照，原数据未替换") from exc
        restore(conn,decoded)
        server.ledger.clear_quotes()
        return {**extra,"ok":True,"snapshot":destination.name,
                "restored":{name:conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in TABLES}}

