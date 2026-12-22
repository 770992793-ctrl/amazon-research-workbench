"""Append-only acquisition facts and strictly local, aggregate efficiency measures."""
import json
import re
from datetime import datetime, timedelta

from . import validation as valid
from .market import CURRENCY


def save(conn, source, site, tool, data, products, stamp, rid):
    units = {"price":CURRENCY[site],"list_price":CURRENCY[site],"monthly_revenue":CURRENCY[site],
             "monthly_sales":"units","annual_sales":"units","orders_last_30_days":"orders",
             "rating":"stars","reviews":"count","fba_fee":CURRENCY[site],"commission_pct":"%",
             "organic_ratio":"%","ad_ratio":"%","category_node_id":"id","listing_days":"days",
             "bsr_small":"rank","bsr_big":"rank","parent_asin":"asin"}
    periods = {"monthly_sales":"month","monthly_revenue":"month","annual_sales":"year",
               "orders_last_30_days":"last30days"}
    rows = []
    def append(asin, field, value, unit, period=""):
        if value is None or value=="" or not valid.ASIN.fullmatch(asin):
            return
        rows.append((source,site,asin,field,json.dumps(value,ensure_ascii=False,allow_nan=False),unit,
                     "asin",period,tool,stamp,rid))

    for item in products:
        for field,unit in units.items():
            append(item["asin"],field,item.get(field),unit,periods.get(field,""))
    for asin,record in data.items():
        if "asinsTrends" in record and record["asinsTrends"]:
            trend=record["asinsTrends"]
            append(asin,"asinsTrends",trend,"series","monthly")
            for i,r in enumerate(trend.get("trends",[]) if isinstance(trend,dict) else []):
                if isinstance(r,dict):
                    month=r.get("month") or r.get("date") or r.get("period") or r.get("yearMonth")
                    append(asin,"monthly_trend",r,"series",str(month or "index-"+str(i)))
        if "series" in record:
            append(asin,"trend",record["series"],"series","historical")
        if source=="xydc" and tool in ("search_products","get_asin_info"):
            tree=record.get("internalCategoryTree")
            if isinstance(tree,dict):
                cache_nodes(conn,site,tree,stamp)
    if rows:
        conn.executemany("INSERT INTO product_facts(provider,site,asin,field,value_json,unit,scope,period,"
                         "source_tool,observed_at,cost_ref) VALUES(?,?,?,?,?,?,?,?,?,?,?)",rows)


def cache_nodes(conn,site,tree,stamp):
    path=[]
    for node in [*(tree.get("path") or []),tree]:
        if not isinstance(node,dict):
            continue
        ident=str(node.get("categoryId") or "")
        title=node.get("categoryName")
        en=title.get("original") if isinstance(title,dict) else title
        zh=title.get("translated") if isinstance(title,dict) else ""
        if not isinstance(en,str) or not en.strip() or not re.fullmatch("[A-Za-z0-9_-]{1,100}",ident):
            continue
        en=en.strip()
        if not path or path[-1]!=en:
            path.append(en)
        option=dict(id=ident,name=en,name_cn=zh or "",path=" > ".join(path))
        for query in {en.lower(),str(zh or "").strip().lower()}-{""}:
            found=conn.execute("SELECT options_json FROM category_cache WHERE site=? AND query=?",(site,query)).fetchone()
            options=[o for o in json.loads(found[0]) if str(o.get("id"))!=ident] if found else []
            options.append(option)
            conn.execute("INSERT OR REPLACE INTO category_cache VALUES(?,?,?,?)",
                         (site,query,json.dumps(options,ensure_ascii=False),stamp))


def resolve_name(conn,site,name):
    key=" ".join(name.split()).casefold()
    ids={str(item["id"]) for row in conn.execute("SELECT options_json FROM category_cache WHERE site=?",(site,))
         for item in json.loads(row[0]) if " ".join(item["name"].split()).casefold()==key}
    if len(ids)!=1:
        raise ValueError("未找到唯一西柚类目，请先在线搜类目并选择。本次未扣费。")
    return ids.pop()


def event(conn,d,stamp):
    kind=d.get("event_type","round")
    if kind not in ("round","page"):
        raise ValueError("仅记录选品轮次和页面点击")
    page=d.get("page","")
    if not isinstance(page,str) or not re.fullmatch("[a-z0-9_-]{0,40}",page) or (not page and kind=="page"):
        raise ValueError("页面标记无效")
    values=[valid.number(d.get(key,0),key,0,10**10,integer=not key.endswith("_cost"),required=True)
            for key in ("credits_cost","points_cost","clicks","elapsed_ms","candidate_count")]
    meta=dict(page=page,unknown=d.get("unknown") is True,estimated=d.get("estimated") is True)
    conn.execute("INSERT INTO usage_metrics(event_type,site,credits_cost,points_cost,clicks,elapsed_ms,"
                 "candidate_count,meta_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (kind,d.get("site",""),*values,json.dumps(meta),stamp))
    return {"ok":True,"actual_cost":0}


def summary(conn,days):
    n=valid.number(days,"天数",1,365,True,True)
    start=(datetime.now()-timedelta(days=n)).strftime("%Y-%m-%d %H:%M:%S")
    pages={}
    count=candidates=clicks=elapsed=credits=points=unknown=estimates=0
    for row in conn.execute("SELECT * FROM usage_metrics WHERE created_at>=?",(start,)):
        meta=json.loads(row["meta_json"])
        if row["event_type"]=="page":
            page=meta.get("page","")
            pages[page]=pages.get(page,0)+row["clicks"]
            continue
        count+=1
        candidates+=row["candidate_count"]
        elapsed+=row["elapsed_ms"]
        credits+=row["credits_cost"]
        points+=row["points_cost"]
        clicks+=row["clicks"]
        unknown+=int(bool(meta.get("unknown")))
        estimates+=int(bool(meta.get("estimated")))
    def mean(total,denom):
        return round(total/denom,2) if denom else None
    return dict(days=n,rounds=count,candidate_count=candidates,page_clicks=pages,
                credits_per_candidate=mean(credits,candidates),points_per_candidate=mean(points,candidates),
                avg_clicks=mean(clicks,count),avg_elapsed_ms=mean(elapsed,count),
                unknown_rounds=unknown,estimated_rounds=estimates,actual_cost=0)
