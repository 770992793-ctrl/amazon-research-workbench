"""Local Department index. A search label is not a vendor node ID."""
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from functools import lru_cache

LOCK=threading.RLock()
CACHE="category_tree_cache.json"
GAP="本站仅有通用 Department 搜索标签，节点待核实。请同步或在线搜类目。"


@lru_cache(maxsize=1)
def departments():
    return json.loads(Path(__file__).with_name("amazon_categories.json").read_text(encoding="utf-8"))


def _read(base):
    path=base/CACHE
    if not path.exists():
        return {}
    if path.is_symlink() or path.stat().st_size>16<<20:
        raise ValueError("类目缓存不可用")
    data=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data,dict):
        raise ValueError("类目缓存格式错误")
    return data


def save(base,site,payload):
    if isinstance(payload,dict):
        payload=payload.get("data",payload.get("categories"))
    rows=[]
    def collect(nodes,parent="",prefix=""):
        if not isinstance(nodes,list):
            raise ValueError("未取得有效类目树")
        for node in nodes:
            if not isinstance(node,dict):
                raise ValueError("类目格式有误")
            name=node.get("category_name")
            ident=str(node.get("node_id") or "")
            if (not isinstance(name,str) or not 0<len(name.strip())<=300 or
                    not re.fullmatch("[a-zA-Z0-9_-]{1,100}",ident)):
                raise ValueError("类目节点有误")
            rows.append(dict(id=ident,name=name,parent_id=parent,path=prefix+name,
                             confirmed=True,level=2 if parent else 1))
            if not parent:
                collect(node.get("children") or [],ident,name+" > ")
    collect(payload)
    if not rows:
        raise ValueError("类目为空，已保留旧缓存")
    with LOCK:
        data=_read(base)
        data[site]=rows
        raw=json.dumps(data,ensure_ascii=False).encode()
        if len(raw)>16<<20:
            raise ValueError("类目缓存过大")
        with tempfile.NamedTemporaryFile(dir=base,delete=False) as tmp:
            tmp.write(raw)
        try:
            os.replace(tmp.name,base/CACHE)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return len(rows)


def index(base,site):
    spec=departments()
    labels=spec["departments"]
    confirmed=site in spec["confirmed"]
    by_name={name.casefold():zh for name,zh in labels.values()}
    with LOCK:
        synced=_read(base).get(site,[])
    nodes={}
    names={n["name"].casefold() for n in synced if not n["parent_id"]}
    for ident in spec["sites"][site]:
        name,zh=labels[ident]
        if name.casefold() not in names:
            nodes[ident]=dict(name=name,id=ident,zh=zh,level=1,parent_id="",path=name,confirmed=confirmed)
    for n in synced:
        nodes[n["id"]]=dict(n,zh=by_name.get(n["name"].casefold(),""))
    parents={n["parent_id"] for n in nodes.values()}
    for n in nodes.values():
        n["has_children"]=n["id"] in parents
    return nodes, bool(synced)


def query(base,params):
    site=params.get("site","US").upper()
    term=params.get("q","")
    parent=params.get("parent_id","")
    result=dict(site=site,options=[],actual_cost=0)
    if len(term)>100 or site not in departments()["sites"]:
        return dict(result,warning="站点无效或检索超过 100 字符")
    try:
        nodes,synced=index(base,site)
        term=term.strip().casefold()
        options=[n for n in nodes.values() if ((not parent and term) or n["parent_id"]==parent)
                 and term in (n["path"]+" "+n["zh"]+" "+n["id"]).casefold()]
        return dict(result,options=options,synced=synced,
                    warning="" if site in departments()["confirmed"] or synced else GAP)
    except (KeyError,ValueError,TypeError,OSError):
        return dict(result,warning="本地类目缓存不可用，请检查备份")


def resolve_selection(base,conn,data,source):
    site=data["site"]
    ident=str(data["category_id"])
    origin=data.get("category_origin")
    node=index(base,site)[0].get(ident)
    if not origin and not node:
        return  # legacy provider-specific ID
    if origin=="xydc" and source=="xydc":
        return
    if origin=="xydc":
        raise ValueError("请切换西柚或重新在线搜类目")
    if source=="sorftime":
        if origin!="sorftime" and (not node or not node["confirmed"]):
            raise ValueError(GAP)
        return
    name=node["name"] if node else data.get("category_name","")
    ids=set()
    for row in conn.execute("SELECT options_json FROM category_cache WHERE site=?",(site,)):
        for option in json.loads(row[0]):
            if name and option["name"].strip().casefold()==name.strip().casefold():
                ids.add(option["id"])
    if len(ids)!=1:
        raise ValueError("未找到唯一西柚编号，请先在线搜类目或切换 Sorftime。本次未扣费。")
    data["category_id"]=ids.pop()
