"""Fast, transactional candidate operations. The caller owns the connection."""
import re
import json
from . import validation as valid, compliance

COLUMNS = ("id,asin,title,brand,category,price,monthly_sales,rating,reviews,site,"
           "status,note,source,created_at,updated_at,tags,priority,watch")
VALID_ASIN = re.compile(r"[A-Z0-9]{10}")


def add_asins(conn, text, site, timestamp):
    # Don't turn a longer identifier into one or more plausible but wrong ASINs.
    tokens = [x for x in re.split(r"[\s,，;；、]+", text.strip().upper()) if x]
    recognized = list(dict.fromkeys(x for x in tokens if VALID_ASIN.fullmatch(x)))
    invalid = sum(1 for x in tokens if not VALID_ASIN.fullmatch(x))
    site = valid.site(site)
    if not tokens:
        raise ValueError("请至少输入一个 ASIN")
    if len(tokens)>5000:
        raise ValueError("单次最多导入 5000 个 ASIN")
    cursor = conn.executemany("""
        INSERT INTO candidates(asin,site,source,status,created_at,updated_at)
        SELECT ?,?,'import','待验证',?,?
        WHERE NOT EXISTS (SELECT 1 FROM candidates WHERE asin=? AND site=?)
        """, ((asin, site, timestamp, timestamp, asin, site) for asin in recognized))
    return {"ok": True, "added": cursor.rowcount, "asins": recognized, "invalid": invalid,
            "duplicates": len(tokens) - invalid - cursor.rowcount,
            "skipped": len(tokens) - cursor.rowcount}


def query_page(conn, params):
    def value(key):
        return params.get(key, [""])[0].strip()

    limit = max(1, min(int(value("limit") or 500), 500))
    filters, args = [], []
    if value("cursor") and (value("sort") not in ("","id","created") or value("page") not in ("","1")):
        raise ValueError("游标只能用于默认排序，不能同时使用页码")
    if value("cursor"):
        filters.append("id<?")
        args.append(valid.rowid(value("cursor")))
    for key in ("site", "status", "priority"):
        if value(key):
            filters.append(key + "=?")
            args.append(valid.site(value(key)) if key=="site" else value(key))
    if value("watch") == "1":
        filters.append("watch=1")
    if value("q"):
        fields = ("asin", "title", "brand", "category", "tags", "note")
        filters.append("(" + " OR ".join("instr(lower(" + col + "),lower(?))>0" for col in fields) + ")")
        args.extend([value("q")] * len(fields))
    where = (" WHERE " + " AND ".join(filters)) if filters else ""
    total = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]
    matched = conn.execute("SELECT count(*) FROM candidates" + where, args).fetchone()[0] if filters else total
    page = min(max(1, int(value("page") or 1)), max(1, (matched + limit - 1) // limit))
    order = {"sales": "monthly_sales DESC, id DESC", "price": "price DESC, id DESC",
             "priority": "CASE priority WHEN '高' THEN 1 WHEN '中' THEN 2 ELSE 3 END, id DESC",
             "updated": "updated_at DESC, id DESC"}.get(value("sort"), "id DESC")
    rows = [dict(row) for row in conn.execute(
        "SELECT " + COLUMNS + " FROM candidates" + where + " ORDER BY " + order + " LIMIT ? OFFSET ?",
        args + [limit, (page - 1) * limit])]
    # Preserve historical stage; flag a later failed review or a legacy decision
    # instead of silently rolling back a human decision on migration.
    approved = [r for r in rows if r["status"]=="已立项"]
    if approved:
        ids = [r["id"] for r in approved]
        sql = """SELECT c.id,q.gate_json FROM candidates c LEFT JOIN compliance_checks q ON q.id=(
            SELECT id FROM compliance_checks WHERE asin=c.asin AND site=c.site ORDER BY id DESC LIMIT 1)
            WHERE c.id IN ("""+",".join("?"*len(ids))+")"
        latest = {r[0]:r[1] for r in conn.execute(sql,ids)}
        for row in approved:
            try:
                doc=json.loads(latest[row["id"]] or "{}")
                row["needs_review"] = not (isinstance(doc,dict) and doc.get("version")==3 and
                    isinstance(doc.get("gate"),dict) and doc["gate"].get("can_approve") is True and
                    not valid.DEMO.fullmatch(row["asin"]))
            except (TypeError,ValueError):
                row["needs_review"] = True
    return {"candidates": rows, "total": total, "matched": matched, "page": page,
            "limit": limit, "next_cursor": rows[-1]["id"] if rows and page * limit < matched and order == "id DESC" else None,
            "statuses": [x[0] for x in conn.execute("SELECT DISTINCT status FROM candidates WHERE status<>'' ORDER BY status")]}


def approval_gate(conn, asin, site, current, target):
    if target != "已立项" or current == "已立项":
        return
    if valid.DEMO.fullmatch(asin):
        raise ValueError("示例商品不得立项")
    row = conn.execute("SELECT gate_json FROM compliance_checks WHERE asin=? AND site=? ORDER BY id DESC LIMIT 1",
                       (asin,site)).fetchone()
    doc = json.loads(row[0]) if row else {}
    gate = doc.get("gate") if isinstance(doc,dict) and doc.get("version")==3 else None
    if not compliance.transition_allowed(current,target,gate)["allowed"]:
        raise ValueError("请先在合规门禁完成同站点、同 ASIN 的文案和证据核验")


def checked_fields(data):
    fields = {}
    for k in ("status","note","tags","priority"):
        if k in data:
            fields[k] = valid.text(data[k],k,8192 if k=="note" else 512)
    if "status" in fields and fields["status"] not in ("待看","待验证","跟进中","已立项","已放弃"):
        raise ValueError("无法识别候选状态")
    if "priority" in fields and fields["priority"] not in ("高","中","低"):
        raise ValueError("请指定高、中、低优先级")
    if "watch" in data:
        fields["watch"] = int(valid.flag(data["watch"]))
    return fields


def update_fields(conn, data, timestamp):
    rid = valid.rowid(data.get("id"))
    fields = checked_fields(data)
    if not fields:
        raise ValueError("没有可更新的字段")
    current = conn.execute("SELECT asin,site,status,updated_at FROM candidates WHERE id=?",(rid,)).fetchone()
    if not current:
        return 0
    if data.get("expected_updated_at") and data["expected_updated_at"] != current[3]:
        raise ValueError("记录已变化，请刷新后重试")
    approval_gate(conn,*current[:3],fields.get("status"))
    fields["updated_at"] = timestamp
    sql = "UPDATE candidates SET " + ", ".join(key + "=?" for key in fields) + " WHERE id=?"
    return conn.execute(sql, [*fields.values(),rid]).rowcount

