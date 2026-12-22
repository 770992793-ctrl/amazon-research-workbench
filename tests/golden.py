"""Replay deterministic single-Xiyou traffic. Recording requires the untouched v3.0 backend."""
import csv
import hashlib
import json
from datetime import date, datetime
from unittest.mock import patch
import offline

if __name__ == "__main__":
    offline.activate()

import app
from workbench.ledger import Meter

ROOT = offline.ROOT
SNAPSHOT = ROOT / "tests/golden_v3.json"


class Day(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 22)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 22, 18, 0, 0, tzinfo=tz)


def collect():
    from fixtures_local import LocalInstance, FakeProvider, A, B
    import workbench.market as market
    rows = {}
    fake = FakeProvider()
    with patch.multiple(app,date=Day,datetime=Clock), patch.object(market,"datetime",Clock), \
            patch.object(app,"get_pool",return_value=fake), LocalInstance() as local:
        def call(path, body=None, method=None):
            key = (method or ("GET" if body is None else "POST"))+" /api/"+path.split("?")[0]
            raw = path.endswith(".csv")
            value = local.request("/api/"+path,body,method,raw=raw)
            if raw:
                value = value.decode("utf-8-sig")
            if isinstance(value,dict):
                value = dict(value)
                for k in ("confirm_token","restore_token"):
                    if k in value:
                        assert isinstance(value[k],str) and len(value[k])>20
                        value[k]="<random>"
            rows.setdefault(key.replace("jobs/golden-job/cancel","jobs/{id}/cancel"),[]).append(value)
            return value

        call("settings",dict(action="add",label="本地测试",token="fixture-1234"))
        for path in ("health","settings","settings-export","status","tools","skills","search/example","jobs"):
            call(path)
        call("quota",{})
        bak = call("backup")
        call("backup/import",{"backup":bak})
        x = dict(asin=A)
        cid = call("candidates",dict(**x,watch=True))["id"]
        call("candidates/batch",{"products":[dict(asin=B)]})
        call("candidates/import",{"asins":"B012345677"})
        call("candidates",dict(id=cid,note="abc"),"PUT")
        for path in ("candidates","candidates/count","candidates/export.csv","candidates/snapshots?asin="+A):
            call(path)
        for path,body,update in [("sourcing",dict(**x,supplier="A"),dict(supplier="B")),
                                  ("skills",dict(name="Foo",kind="规则",content="Bar"),dict(name="Two")),
                                  ("checklist",x,dict(owner="C"))]:
            obj=call(path,body)
            rid=obj["checklist"][0]["id"] if path=="checklist" else obj["id"]
            call(path,dict(id=rid,**update),"PUT")
            call(path+"?asin="+A)
            if path=="sourcing":
                call(path+"/export.csv")
            call(path+"?id="+str(rid),method="DELETE")
        call("compliance/check",dict(**x,query="box",category="other"))
        call("compliance/latest?asin="+A)
        call("voc/analyze",dict(**x,content="1 star\nBroken"))
        call("voc?asin="+A)
        costs=dict(price=20,purchase=5,fba=3,commission_pct=15,freight=1,ads=2,returns=1)
        for path in ("profit","economics/calculate"):
            call(path,costs)
        call("selection/run",{"products":[x]})
        batch=dict(content="ASIN,标题,月销量\n"+A+",Box,300")
        batch["fingerprint"]=call("import/preview",batch)["fingerprint"]
        bid=call("import/commit",batch)["batch_id"]
        call("import/products?id="+str(bid))
        call("import/batches")
        call("keywords")
        for path,body in [("search",{"limit":2}),("category-search",dict(query="box")),
                          ("category-trend",dict(category_id="700")),("asin/batch",dict(asins=[A,B])),
                          ("detail",x),("candidates/monitor",dict(ids=[cid])),("asin",dict(**x,force_refresh=True))]:
            call(path,body)
            quote=local.request("/api/"+path,body)
            assert "confirm_token" in quote,path
            call(path,dict(**body,confirm=True,confirm_token=quote["confirm_token"],
                           max_credits=quote["estimated_cost_num"],request_id="golden-"+path.replace("/","-")))
        call("evidence")
        call("research",dict(**x,question="销量"))
        call("ai/generate",x)
        history=call("history")["history"]
        call("history/item?id="+str(history[0]["id"]))
        call("history?id="+str(history[0]["id"]),method="DELETE")
        call("candidates?id="+str(cid),method="DELETE")
        local.server.ledger.running["golden-job"]=Meter(fake,1,lambda x:x)
        local.server.ledger.running["golden-job"].session=local.cookie.split("=",1)[1]
        call("jobs/golden-job/cancel",{})
    with (ROOT/"docs/接口验收.csv").open(encoding="utf-8-sig") as fh:
        expected={" ".join(row[:2]) for row in list(csv.reader(fh))[1:]}
    assert len(expected)==59 and set(rows)==expected, expected.symmetric_difference(rows)
    return rows


if __name__=="__main__":
    for entry in json.loads((ROOT/"tests/baseline.json").read_text(encoding="utf-8-sig")):
        p=ROOT/entry["path"].replace(chr(92),"/")
        if p.name=="app.py" or p.parent.name=="workbench":
            assert hashlib.sha256(p.read_bytes()).hexdigest().upper()==entry["sha"]
    assert app.storage.SCHEMA_VERSION==3
    rows=collect()
    with SNAPSHOT.open("x",encoding="utf-8") as out:
        json.dump(rows,out,ensure_ascii=False,sort_keys=True,indent=1)
