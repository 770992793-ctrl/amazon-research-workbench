"""Local-only integration tests. No real secrets and no external provider requests."""
import copy
import json
import sqlite3
import tempfile
import threading
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import offline

if __name__ == "__main__":
    offline.activate()

def setUpModule():
    offline.activate()

import app

from fixtures_local import A, B, FakeProvider, LocalInstance


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.local = LocalInstance().__enter__()
        self.addCleanup(self.local.__exit__)
        self.r = self.local.request
        self.fake = FakeProvider()
        self.no_remote = patch.object(app.MCPClient,"_post",side_effect=AssertionError("network forbidden"))
        self.no_remote.start()
        self.addCleanup(self.no_remote.stop)

    def mock(self):
        provider = patch.object(app,"get_pool",return_value=self.fake)
        provider.start()
        self.addCleanup(provider.stop)

    def confirm(self,path,body):
        quote = self.r(path,body)
        self.assertTrue(quote["needs_confirmation"])
        return {**body,"confirm":True,"request_id":str(uuid.uuid4()),
                "confirm_token":quote["confirm_token"],"max_credits":quote["estimated_cost_num"]}

    def test_guard_headers(self):
        self.assertEqual(200,self.local.http("GET","/api/health",{})[0].status)
        self.assertEqual(401,self.local.http("GET","/api/backup",{})[0].status)
        self.r("/api/status",headers={"Origin":"https://invalid.local"},status=403)
        self.r("/api/search",{},headers={"Cookie":"expired=1"},status=401)
        self.r("/api/search",{},headers={"X-CSRF-Token":"expired"},status=403)
        self.r("/api/search",{},headers={"Content-Type":"text/plain"},status=415)
        self.r("/api/search",[],status=400)
        self.r("/api/search",{"limit":1.5},status=400)
        self.r("/api/search",{"limit":False},status=400)
        self.r("/api/unknown",status=404)
        self.r("/api/unknown",{},status=404)
        self.r("/api/unknown",{},"PUT",404)
        self.r("/api/unknown",None,"DELETE",404)
        response, _ = self.local.http("GET","/",{"Cookie":self.local.cookie})
        self.assertTrue(response.getheader("Set-Cookie").startswith(self.local.cookie+";"))

    def test_static_cache(self):
        for path in ("app.js","widgets.js","barriers.js","discovery.js","style.css"):
            route = "/static/"+path
            response, data = self.local.http("GET",route,{"Accept-Encoding":"gzip"})
            self.assertEqual(response.getheader("Content-Encoding"),"gzip")
            response, data = self.local.http("GET",route,{"Accept-Encoding":"gzip","If-None-Match":response.getheader("ETag")})
            self.assertEqual(304,response.status)
            self.assertEqual(data,b"")

    def test_settings_do_not_clear_implicitly(self):
        token = "mock-long-not-a-secret"
        self.r("/api/settings",{"action":"add","label":"沙箱","token":token})
        self.r("/api/settings",{},status=400)
        self.r("/api/settings",{"action":"add","label":"沙箱","token":"another-mock"},status=400)
        self.assertEqual(len(self.r("/api/settings")["tokens"]),1)
        for route in ("/api/status","/api/settings","/api/backup","/api/settings-export"):
            self.assertNotIn(token,self.r(route,raw=True).decode())
        self.r("/api/settings",{"action":"delete","label":"沙箱"})
        self.assertEqual(self.r("/api/status")["mode"],"demo")
        self.r("/api/settings",{"action":"clear"})
        self.assertFalse(self.r("/api/tools")["configured"])
        self.assertIsNone(self.r("/api/quota",{})["quota"])

    def test_demo_search_constraints(self):
        self.assertEqual(12,len(self.r("/api/search/example")["products"]))
        result = self.r("/api/search",{"site":"JP","size_tier":"custom","size_max_cm":25,"size_max_kg":.25})
        self.assertEqual(len(result["products"]),1)
        self.assertEqual(result["products"][0]["site"],"JP")
        for data in ({"site":"XY"},{"price_min":50,"price_max":40},{"size_tier":"custom"},
                     {"rating_min":6},{"traffic":"unknown"},{"exclude_asins":"BAD"}):
            self.r("/api/search",data,status=400)
        self.r("/api/category-search",{"query":"Art"})
        self.r("/api/category-trend",{"category_id":"demo_1"})
        self.r("/api/detail",{"asin":A})
        self.r("/api/asin/batch",{"asins":[A,B]})
        self.r("/api/asin/batch",{"asins":[A,"oops"]},status=400)

    def test_evidence_research_and_history(self):
        report = self.r("/api/asin",{"asin":A,"site":"DE"})
        eid = report["evidence_id"]
        self.assertEqual(len(self.r("/api/evidence")["evidence"]),1)
        self.assertEqual(self.r("/api/evidence?id="+str(eid))["site"],"DE")
        self.assertEqual(self.r("/api/evidence?site=DE&asin="+A)["id"],eid)
        self.r("/api/research",{"asin":A,"site":"US","evidence_id":eid},status=400)
        r = self.r("/api/research",{"asin":A,"site":"DE","question":"销量","evidence_id":eid})
        self.assertTrue(r["citations"])
        self.r("/api/ai/generate",{"asin":A,"site":"DE"})
        h = self.r("/api/history?kind=research")["history"][0]
        self.assertEqual(self.r("/api/history/item?id="+str(h["id"]))["payload"]["answer"],r["answer"])
        self.r("/api/history?id="+str(h["id"]),method="DELETE")
        self.r("/api/history/item?id="+str(h["id"]),status=404)

    def test_candidates_batch_rollback_and_workflow(self):
        self.r("/api/candidates/batch",{"products":[{"asin":A},{"asin":"bad"}]},status=400)
        self.assertEqual(self.r("/api/candidates/count")["total"],0)
        self.r("/api/candidates/batch",{"products":[{"asin":A,"note":"=Note","watch":"0"},{"asin":A,"site":"DE"}]})
        self.assertTrue(self.r("/api/candidates",{"asin":A,"price":29})["duplicate"])
        row = self.r("/api/candidates?site=US")["candidates"][0]
        self.assertEqual((row["watch"],row["note"],row["price"]),(0,"=Note",29))
        self.r("/api/candidates",{"id":row["id"],"watch":True},"PUT")
        self.r("/api/candidates",{"id":row["id"],"status":"已立项"},"PUT",400)
        self.r("/api/candidates",{"asin":A,"source":"演示数据"},status=400)
        self.r("/api/candidates/import",{"asins":B+" "+B+" invalid"})
        self.assertIn("'=Note", self.r("/api/candidates/export.csv",raw=True).decode())
        self.assertEqual(self.r("/api/candidates/monitor",{})["mode"],"demo")
        self.assertEqual(len(self.r("/api/candidates/snapshots?site=US&asin="+A)["snapshots"]),1)
        self.r("/api/candidates?id="+str(row["id"]),method="DELETE")
        self.r("/api/candidates?id="+str(row["id"]),method="DELETE",status=404)

    def test_compliance_requires_specific_evidence(self):
        cid = self.r("/api/candidates",{"asin":A})["id"]
        body = {"asin":A,"category":"toy","query":"duck","copy":"Collectible duck",
                "attributes":{"has_magnet":True}}
        initial = self.r("/api/compliance/check",body)
        self.assertEqual(initial["gate"]["status"],"Hold")
        self.assertEqual(len(initial["certifications"]),4)
        body.update(ip_checks=[{"id":r["id"],"conclusion":"no_conflict","evidence_path":"fixture"} for r in initial["links"][:4]],
                    certifications=[{"item":r["item"],"status":"done","evidence":"fixture"} for r in initial["certifications"]])
        self.assertEqual(self.r("/api/compliance/check",{**body,"copy":""})["gate"]["status"],"Hold")
        self.assertEqual(self.r("/api/compliance/check",{**body,"copy":"100% safe"})["gate"]["status"],"Hold")
        self.assertEqual(self.r("/api/compliance/check",body)["gate"]["status"],"Pass")
        self.assertEqual(self.r("/api/compliance/latest?asin="+A)["record"]["gate"]["status"],"Pass")
        self.r("/api/candidates",{"id":cid,"status":"已立项"},"PUT")
        self.assertFalse(self.r("/api/candidates")["candidates"][0]["needs_review"])
        body["ip_checks"][0]["conclusion"]="infringing"
        self.assertEqual(self.r("/api/compliance/check",body)["gate"]["status"],"Kill")
        latest = self.r("/api/candidates")["candidates"][0]
        self.assertEqual(latest["status"],"已立项")
        self.assertTrue(latest["needs_review"])

    def test_sourcing_skills_checklist(self):
        for table,body,patchdata,key in (("skills",{"name":"Sample","kind":"规则","content":"Note"},{"name":"Sample 2"},"content"),
                ("sourcing",{"asin":A,"site":"UK","supplier":"Vendor","product_link":"https://example.org/"},{"sample_status":"已验样"},"supplier")):
            route = "/api/"+table
            rid = self.r(route,body)["id"]
            self.r(route,{"id":rid,**patchdata},"PUT")
            record = next(r for r in self.r(route)[table] if r["id"]==rid)
            self.assertEqual(record[key],body[key])
            self.r(route+"?id="+str(rid),method="DELETE")
        self.r("/api/sourcing/export.csv",raw=True)
        self.r("/api/sourcing",{"product_link":"not a URL"},status=400)
        self.r("/api/skills",{},status=400)
        items = self.r("/api/checklist",{"asin":A})["checklist"]
        self.assertEqual(len(items),8)
        rid = items[0]["id"]
        self.r("/api/checklist",{"id":rid,"owner":"A"},"PUT")
        self.r("/api/checklist",{"id":rid,"status":"进行中"},"PUT")
        self.assertEqual(self.r("/api/checklist?asin="+A)["checklist"][0]["owner"],"A")
        self.r("/api/checklist?id="+str(rid),method="DELETE")

    def test_import_and_keywords(self):
        body = {"content":"ASIN,标题,月销量,评分,自然流量占比\n"+A+",收纳,550,4.6,55%\n"+A+",收纳,550,4.6,55%\nBAD,无效,5,3,0"}
        preview = self.r("/api/import/preview",body)
        self.assertEqual((preview["valid_rows"],preview["duplicate_rows"],preview["rejected_rows"]),(1,1,1))
        self.r("/api/import/commit",body,status=400)
        body["fingerprint"] = preview["fingerprint"]
        self.r("/api/import/commit",{**body,"site":"UK"},status=400)
        batch = self.r("/api/import/commit",body)
        self.assertTrue(self.r("/api/import/commit",body)["duplicate"])
        product = self.r("/api/import/products?id="+str(batch["batch_id"]))["products"][0]
        self.assertEqual(product["organic_ratio"],55)
        self.assertEqual(len(self.r("/api/import/batches")["batches"]),1)
        body = {"provider":"aba","content":"Search Term,#1 ASIN,Search Volume,CPC,CVR,Product Count\nbox,"+A+",1000,1,10%,20"}
        preview = self.r("/api/import/preview",body)
        bid = self.r("/api/import/commit",{**body,"fingerprint":preview["fingerprint"]})["batch_id"]
        row = self.r("/api/keywords?asin="+A+"&batch="+str(bid))["keywords"][0]
        self.assertEqual((row["cpa"],row["demand_supply_ratio"],row["asin_1"]),(10,50,A))

    def test_voc_repeat_and_site(self):
        body = {"asins":[A],"content":"2 stars\r\n坏了\r\n\r\n5 stars\r\n很好"}
        result = self.r("/api/voc/analyze",body)
        self.assertEqual((result["inserted"],result["low_star_count"]),(2,1))
        self.assertEqual(self.r("/api/voc/analyze",body)["existing"],2)
        self.assertEqual(self.r("/api/voc?asin="+A)["total_reviews"],2)
        self.assertEqual(self.r("/api/voc?site=UK&asin="+A)["total_reviews"],0)
        self.r("/api/voc/analyze",{"reviews":[{"body":"Oops","rating":6}]},status=400)

    def test_profit_and_selection(self):
        body = {"price":20,"purchase":5,"fba":3,"commission_pct":15,"freight":1,"ads":2,"returns":1}
        self.assertEqual(self.r("/api/profit",body)["contribution"],5)
        self.assertFalse(self.r("/api/profit",{**body,"target_margin_pct":90})["feasible"])
        self.r("/api/profit",{**body,"price":0},status=400)
        self.r("/api/selection/run",{"products":[{"asin":A}]})
        self.r("/api/economics/calculate",body)

    def test_backup_roundtrip_and_preview_invalidation(self):
        self.r("/api/candidates",{"asin":A})
        payload = self.r("/api/backup")
        body = {"backup":payload}
        ticket = self.r("/api/backup/import",body)
        self.r("/api/candidates",{"asin":B})
        self.r("/api/backup/import",{**body,"confirm":True,"restore_token":ticket["restore_token"]},status=400)
        self.assertEqual(self.r("/api/candidates/count")["total"],2)
        invalid = copy.deepcopy(payload)
        invalid["data"]["candidates"][0]["note"]="modified"
        self.r("/api/backup/import",{"backup":invalid},status=400)
        ticket = self.r("/api/backup/import",body)
        result = self.r("/api/backup/import",{**body,"confirm":True,"restore_token":ticket["restore_token"]})
        self.assertEqual(self.r("/api/candidates/count")["total"],1)
        self.assertTrue(app.storage.verify_database(app.BASE/"backups"/result["snapshot"])["ok"])

    def test_v2_compatibility(self):
        self.r("/api/candidates",{"asin":A,"price":8})
        self.r("/api/sourcing",{"asin":A,"supplier":"supplier"})
        self.r("/api/voc/analyze",{"asins":[A],"content":"1 star\nBroken"})
        old = self.r("/api/backup")
        for name in ("product_facts","usage_metrics"):
            self.assertEqual(old["data"].pop(name),[])
            self.assertEqual(old["manifest"].pop(name),0)
        old["schema_version"]=2
        old.pop("sha256")
        for name,columns in app.backup.V3_FIELDS.items():
            for row in old["data"][name]:
                for col in columns:
                    row.pop(col)
        token = self.r("/api/backup/import",{"backup":old})["restore_token"]
        self.r("/api/backup/import",{"backup":old,"confirm":True,"restore_token":token})
        self.assertEqual(self.r("/api/sourcing")["sourcing"][0]["site"],"US")
        self.assertEqual(self.r("/api/voc?asin="+A)["total_reviews"],1)

    def test_paid_quotes_replay_and_scope(self):
        self.mock()
        body = {"asin":A,"site":"US"}
        confirm = self.confirm("/api/asin",body)
        self.assertEqual(self.fake.calls,[])
        self.r("/api/asin",{**confirm,"site":"UK"},status=409)
        self.r("/api/asin",{**confirm,"max_credits":1},status=400)
        self.assertFalse(self.fake.calls)
        report = self.r("/api/asin",confirm)
        self.assertEqual(report["actual_cost"],11)
        replay = self.r("/api/asin",confirm)
        self.assertEqual(replay["actual_cost"],0)
        self.assertTrue(replay["replayed"])
        self.r("/api/detail",confirm,status=409)
        self.r("/api/asin",{**confirm,"request_id":str(uuid.uuid4())},status=409)
        self.assertEqual(self.r("/api/asin",body)["actual_cost"],0)
        self.assertEqual(len(self.fake.calls),6)
        self.assertEqual(self.r("/api/jobs")["jobs"][0]["estimated_cost"],11)
        self.r("/api/asin",{"asin":"B0DEMO0001"},status=400)
        self.r("/api/asin/batch",{"asins":[A,"B0DEMO0001"]},status=400)

    def test_paid_endpoints_and_mode_isolation(self):
        with patch.object(app,"get_pool",return_value=self.fake):
            self.r("/api/tools")
            self.r("/api/quota",{})
            cid = self.r("/api/candidates",{"asin":A,"watch":True})["id"]
            for route,body in (("/api/search",{"limit":2,"size_tier":"30"}),("/api/category-search",{"query":"box"}),
                               ("/api/detail",{"asin":A}),("/api/asin/batch",{"asins":[A,B]}),
                               ("/api/candidates/monitor",{"ids":[cid]}),("/api/category-trend",{"category_id":"700"})):
                result = self.r(route,self.confirm(route,body))
                self.assertEqual(result["job_status"],"done",result)
            self.assertEqual(self.r("/api/asin/batch",{"asins":[A,B]})["actual_cost"],0)
            self.assertEqual(self.r("/api/search",{"limit":2,"size_tier":"30"})["actual_cost"],0)
            self.assertTrue(self.r("/api/detail",{"asin":A})["cached"])
            self.assertTrue(self.r("/api/category-search",{"query":"box"})["cached"])
        self.assertEqual(self.r("/api/detail",{"asin":A})["mode"],"demo")
        self.assertEqual(self.r("/api/category-search",{"query":"box"})["mode"],"demo")

    def test_unknown_cost_partial_and_overage(self):
        self.mock()
        self.fake.unknown = True
        result = self.r("/api/asin",self.confirm("/api/asin",{"asin":A}))
        self.assertIsNone(result["actual_cost"])
        self.assertEqual(result["job_status"],"unknown")
        self.assertEqual(len(result["sections"]),1)
        self.fake.unknown=False
        self.fake.over=True
        result = self.r("/api/asin",self.confirm("/api/asin",{"asin":B}))
        self.assertEqual(result["job_status"],"partial")
        self.assertEqual(len(result["sections"]),1)
        self.assertEqual(self.r("/api/asin/batch",{"asins":[A,B]})["estimated_cost_num"],18)
        self.fake.over=False
        self.fake.fail="get_asin_bsr"
        result = self.r("/api/detail",self.confirm("/api/detail",{"asin":A}))
        self.assertEqual(result["job_status"],"unknown")
        self.assertIsNone(result["actual_cost"])
        self.assertTrue(self.r("/api/detail",{"asin":A})["needs_confirmation"])

    def test_concurrent_cancel(self):
        self.mock()
        self.fake.gate=threading.Event()
        body=self.confirm("/api/asin",{"asin":A})
        result={}
        worker = threading.Thread(target=lambda:result.update(self.r("/api/asin",body)))
        worker.start()
        try:
            self.assertTrue(self.fake.started.wait(2))
            self.r("/api/asin",body,status=409)
            self.r("/api/jobs/"+body["request_id"]+"/cancel",{})
        finally:
            self.fake.gate.set()
            worker.join(3)
        self.assertEqual(len(self.fake.calls),1)
        self.assertTrue(result["cancelled"])


    def test_stale_candidate_and_source_edits(self):
        cid=self.r("/api/candidates",{"asin":A})["id"]
        row=self.r("/api/candidates")["candidates"][0]
        body={"id":cid,"note":"first","expected_updated_at":row["updated_at"]}
        first=self.r("/api/candidates",body,"PUT")
        self.r("/api/candidates",{**body,"note":"stale"},"PUT",400)
        self.r("/api/candidates",{**body,"expected_updated_at":first["updated_at"],"tags":"new"},"PUT")
        self.assertEqual(self.r("/api/candidates")["candidates"][0]["note"],"first")
        src=self.r("/api/sourcing",{"supplier":"a"})
        args={"id":src["id"],"supplier":"b","expected_updated_at":src["updated_at"]}
        self.r("/api/sourcing",args,"PUT")
        self.r("/api/sourcing",args,"PUT",400)

    def test_import_pagination_and_poemetrics(self):
        records="关键词,点击份额1,点击份额2,点击份额3\n"+"\n".join(
            f"item{i},10%,5%,1%" for i in range(501))
        body={"content":records,"provider":"aba"}
        body["fingerprint"]=self.r("/api/import/preview",body)["fingerprint"]
        self.r("/api/import/commit",body)
        first=self.r("/api/keywords")
        self.assertEqual(len(first["keywords"]),500)
        last=self.r("/api/keywords?before="+str(first["next_before"]))
        self.assertEqual(len(last["keywords"]),1)
        self.assertEqual(last["keywords"][0]["click_cr3"],.16)
        self.assertEqual(last["keywords"][0]["keyword"],"item0")
        body={"provider":"poe","content":"细分市场,90天搜索量,商品数,退货率\nStorage,1000,25,4%"}
        preview=self.r("/api/import/preview",body)
        batch=self.r("/api/import/commit",{**body,"fingerprint":preview["fingerprint"]})
        result=self.r("/api/keywords?batch="+str(batch["batch_id"]))["keywords"][0]
        self.assertEqual((result["keyword"],result["return_rate"],result["demand_supply_ratio"]),("Storage",.04,40))
        with closing(app.db()) as conn,conn:
            conn.executemany("INSERT INTO import_batches(provider,site) VALUES(?,?)",[("local","US")]*50)
        first=self.r("/api/import/batches")
        self.assertEqual(len(first["batches"]),50)
        self.assertEqual(len(self.r("/api/import/batches?before="+str(first["next_before"]))["batches"]),2)

    def test_history_cursor_and_literal_percent(self):
        with closing(app.db()) as conn,conn:
            conn.executemany("INSERT INTO history(summary,mode,kind) VALUES(?,'demo','search')",
                    [(f"search {i}",) for i in range(110)]+[("50% sale",)])
        first=self.r("/api/history")
        self.assertEqual(len(first["history"]),100)
        self.assertEqual(len(self.r("/api/history?before="+str(first["next_before"]))["history"]),11)
        self.assertEqual(len(self.r("/api/history?q=%25")["history"]),1)

    def test_expired_quote_and_cross_session(self):
        self.mock()
        quote=self.confirm("/api/asin",{"asin":A})
        old=self.local.cookie,self.local.csrf
        self.local.login()
        self.r("/api/asin",quote,status=409)
        self.local.cookie,self.local.csrf=old
        clock=app.time.monotonic()
        with patch.object(app.time,"monotonic",return_value=clock+301):
            self.r("/api/asin",quote,status=409)
        self.assertFalse(self.fake.calls)

    def test_restore_snapshot_required(self):
        self.r("/api/candidates",{"asin":A})
        backup=self.r("/api/backup")
        self.r("/api/candidates",{"asin":B})
        t=self.r("/api/backup/import",{"backup":backup})["restore_token"]
        with patch.object(app.storage,"backup_database",side_effect=OSError("fixture")):
            self.r("/api/backup/import",{"backup":backup,"confirm":True,"restore_token":t},status=400)
        self.assertEqual(self.r("/api/candidates/count")["total"],2)

    def test_previews_never_approve(self):
        cid=self.r("/api/candidates",{"asin":A})["id"]
        self.r("/api/compliance/check",{"site":"US","asin":A,"category":"other","preview":True})
        self.assertIsNone(self.r("/api/compliance/latest?asin="+A)["record"])
        self.r("/api/candidates",{"id":cid,"status":"已立项"},"PUT",400)

    def test_profit_batch_agrees_with_individual_results(self):
        item={"price":"19.99","commission_pct":15,"freight":1,"returns":.8,"ads":2,
              "target_margin_pct":30,"fba":3,"include_extras":True}
        baseline=self.r("/api/profit",item)
        self.assertEqual(self.r("/api/profit",{"items":[item,item]})["results"],[baseline,baseline])
        self.r("/api/profit",{"items":[item]*51},status=400)


class GoldenTests(unittest.TestCase):
    def test_v30_single_xydc(self):
        import golden
        expected=json.loads(golden.SNAPSHOT.read_text(encoding="utf-8"))
        actual=golden.collect()
        self.assertEqual(59,len(expected))
        self.assertEqual(expected.keys(),actual.keys())
        # Verify both checksums before adjusting only the mandatory version bump.
        for group,v in ((actual,5),(expected,3)):
            bak=group["GET /api/backup"][0]
            self.assertEqual(bak.pop("sha256"),app.backup.digest(bak))
            self.assertEqual(v,bak.pop("schema_version"))
            self.assertEqual(v,group["POST /api/backup/import"][0].pop("version"))
        bak=actual["GET /api/backup"][0]
        preview=actual["POST /api/backup/import"][0]
        for name in ("product_facts","usage_metrics"):
            self.assertEqual(bak["data"].pop(name),[])
            for counts in (bak["manifest"],preview["current"],preview["manifest"]):
                self.assertEqual(counts.pop(name),0)
        status=actual["GET /api/status"][0]
        if os.name!="nt":
            self.assertIs(status["token_encrypted"],False)
            status["token_encrypted"]=True
        for result in actual["POST /api/asin/batch"][1]["results"]:
            self.assertEqual(result.pop("section_status"),dict.fromkeys(app.ASIN_COST,"ok"))
            product=result.pop("product")
            self.assertEqual((product["asin"],product["price"],product["organic_ratio"],product["monthly_sales"]),
                             (result["asin"],25.5,70,580))
        for route in expected:
            with self.subTest(route=route):
                self.assertEqual(json.dumps(expected[route],sort_keys=True),
                                 json.dumps(actual[route],sort_keys=True))



from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
from workbench import ai_cli, ledger, sorftime as sf, market, import_hub, security
import io
import os
import sys
import subprocess
import zipfile


class FakeSorftime:
    label="Sorftime fixture"

    def __init__(self):
        self.calls=[]
        self.balance=Mock(return_value=5000)
        self.trusted=0
        self.fail=False

    def call_tool(self,name,arguments,estimated_cost):
        self.calls.append((name,arguments,estimated_cost))
        assert sf.PRICES[name]==estimated_cost
        assert set(arguments)<=set(sf.SCHEMAS[name]["properties"])
        if self.fail:
            raise sf.ServiceError("模拟超时")
        product={"asin":A,"title":"Box","month_sale_volume":80,"price":10.5,"star":4.1}
        replies={"product_search":[product],"category_name_search":[{"node_id":"88","name":"Boxes"}],
                 "category_products":[product],"product_detail":product,"product_variations":[product],
                 "product_reviews":{"reviews":[{"star":2,"content":"broken"},{"star":2,"content":"broken"}]},
                 "product_customers_say":{"quality":"mixed"}}
        return replies.get(name,{"sample":1,"trusted_delta":10000}),{"label":self.label,"trusted_delta":self.trusted or None}


class ContractTests(unittest.TestCase):
    def test_sites_and_sentinels(self):
        self.assertEqual(len(sf.SCHEMAS),41)
        self.assertEqual(sf.build_args("potential_product","UK",{"price_min":"","price_max":None}),
                         {"amz_site":"GB"})
        self.assertEqual(sf.build_args("product_search","UK",{"price_range_min":10.01}),
                         {"amz_site":"GB","price_range_min":10.01})
        self.assertEqual(sf.build_args("product_customers_say","UK",{"asin":A}),{"site":"GB","asin":A})
        self.assertEqual(sf.build_args("keyword_detail","UK",{"keyword":"a"})["keyword_support_site"],"GB")
        # No seller tool in the supplied 41. Inject an isolated schema to verify the fourth dispatch key.
        fixture={"properties":{"amz_seller_site":{"type":"string","enum":["GB"]}},"required":[]}
        with patch.dict(sf.SCHEMAS,{"fixture":fixture}):
            self.assertEqual(sf.build_args("fixture","UK",{}),{"amz_seller_site":"GB"})
        self.assertEqual(sf.build_args("search_categories_broadly","US",{"price_min":" "}),{"amz_site":"US"})
        for tool,site in (("potential_product","FR"),("product_search","Unknow"),("category_low_price_search","UK"),
                          ("consumer_demand_market_search","CA")):
            with self.assertRaises(ValueError):
                sf.build_args(tool,site,{})
        for site in ("JP","AU","IN","AE","BR","SA"):
            self.assertEqual(sf.build_args("product_search",site,{})["amz_site"],site)
            if site=="BR":
                self.assertEqual(app.build_search_args({"site":site},2)["country"],"BR")
            else:
                with self.assertRaises(ValueError):
                    app.build_search_args({"site":site},2)

    def test_required_descriptions_dates_and_endpoint(self):
        for tool,args in (("category_trend",{}),("unmet_demand_review_insights",{"demand_id":"x"}),
                          ("product_reviews",dict(asin=A,page=1,query_startdt="2026-02-30")),
                          ("product_trend",dict(asin=A,query_start="2026-02-03",query_end="2026-01-01")),
                          ("consumer_demand_market_search",dict(product_count_ratio_min=102))):
            with self.assertRaises(ValueError):
                sf.build_args(tool,"US",args)
        with self.assertRaises(ValueError):
            sf.plan("/api/search",dict(site="US",endpoint="http://invalid.local"))
        self.assertEqual(sf.build_args("product_reviews","US",dict(asin=A,page=1,
                         query_startdt="2026-02-02"))["query_startdt"],"2026-02-02")

    def test_units_and_ranges(self):
        args={"average_price_min":"9.99","average_weight_max":.44,"average_star_min":4.6,
              "average_volume_max":33.39,"category_monthly_sale_amount_max":10.01,
              "low_price_category_monthly_sale_amount_min":"0.29","amazon_owned_product_ratio_min":40}
        converted=sf.build_args("category_low_price_search","US",args)
        for k,v in zip(args,[999,44,46,3339,1001,29,40]):
            self.assertEqual(v,converted[k])
            self.assertIs(type(converted[k]),int)
        for key,value in (("average_price_min","1.234"),("average_weight_max",False),
                          ("amazon_owned_product_ratio_min",.4),("amazon_owned_product_ratio_min",101)):
            with self.assertRaises(ValueError):
                sf.build_args("category_low_price_search","US",{key:value})
        with self.assertRaises(ValueError):
            sf.build_args("potential_product","US",{"delivery_type":"bad"})

    def test_stateless_transport_json_sse(self):
        secret="only-fixture&?"
        client=sf.Client("t",secret)
        for stream in (True,False):
            inner=json.dumps({"doc":{"url":"?key=abc"},"data":{"credit_left":30200}})
            msg=json.dumps(dict(id=1,result={"content":[{"text":inner}]}))
            raw=": keepalive\n\ndata: {\"id\":2}\n\ndata: "+msg+"\n\n" if stream else msg
            response=io.BytesIO(raw.encode())
            response.headers={"Content-Type":"text/event-stream" if stream else "application/json"}
            with patch.object(client.transport,"post",return_value=response) as post:
                self.assertEqual(30200,client.balance())
                body,headers=post.call_args.args
                self.assertEqual("https://mcp.sorftime.com/amazon?key=only-fixture%26%3F",
                                 "https://"+client.transport.host+client.transport.path)
                self.assertNotIn("mcp-session-id",{k.lower() for k in headers})
                self.assertEqual(json.loads(body)["params"],{"name":"common_usage_query","arguments":{}})
                self.assertEqual(client.docs["common_usage_query"]["url"],"?key=[已隐藏]")
        with patch.object(client.transport,"post",side_effect=OSError("key="+secret)) as post:
            with self.assertRaises(sf.ServiceError) as caught:
                client.balance()
            self.assertNotIn(secret,str(caught.exception))
            self.assertEqual(post.call_count,1)

    def test_xydc_quota_and_int(self):
        args=app.build_search_args(dict(site="UK",sales_min=1,sales_max="50",listing_days_max=20),1)
        for name in ("sales","streetDays"):
            self.assertTrue(all(type(x) is int for x in args["rangeFilters"][name][0].values()))
        data={"data":{"callable":True,"restrictions":["WEEKLY_EXHAUSTED"],"totalAvailable":5000,"maxSingleCall":5}}
        self.assertFalse(app.parse_quota(data)["restricted"])
        self.assertTrue(app.parse_quota({"callable":True,"accountStatus":"disabled"})["restricted"])
        self.assertTrue(app.parse_quota({"callable":False})["restricted"])
        client=Mock()
        client.list_tools.return_value=[dict(name="get_account_credit_quota")]
        client.call_tool.return_value={"structuredContent":data}
        pool=app.TokenPool(lambda:[dict(label="q",token="fixture")],lambda _:client)
        with self.assertRaises(app.MCPError):
            pool.call_tool("sample",{},6)
        self.assertEqual(client.call_tool.call_count,1)
        pool.call_tool("sample",{},5)
        self.assertEqual(client.call_tool.call_args.args[0],"sample")
        with self.assertRaises(app.BatchRejected):
            pool.call_tool("get_asin_info",{"asins":[A,B,"B012345679"]},6)
        self.assertEqual(client.call_tool.call_args.args[0],"sample")
        self.assertEqual(client.call_tool.call_count,2)

    def test_voc_star_boundaries(self):
        for line in ("If I could give 0 stars","100 star stickers","2 star lamps","here 3 stars",
                     "0 stars","I bought\n2 star lamps","5.7 stars"):
            self.assertIsNone(app.voc.parse_reviews_text(line)[0]["rating"])
        for line in ("4.0 out of 5 stars\nGood","Good\n4 stars","4 stars: Great"):
            self.assertEqual(app.voc.parse_reviews_text(line)[0]["rating"],4)

    def test_long_units(self):
        for label,n in (("1.5 pounds",.680388555),("8.0 oz (227 g)",.226796185),
                        ("8 ounces",.226796185),("2 kilograms",2)):
            self.assertAlmostEqual(market.parse_weight_kg(label),n)
        self.assertEqual(market.parse_dimensions("10 x 5 x 2 inches (L x W x H)"),[25.4,12.7,5.08])
        self.assertEqual(market.parse_dimensions("10 x 5 x 2 centimeters"),[10,5,2])
        self.assertEqual(market.parse_dimensions("10 x 5 x 2 millimeters"),[1,.5,.2])

    def test_formula_errors_and_mom(self):
        b=io.BytesIO()
        ns=import_hub._NS
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("xl/workbook.xml",f'<workbook xmlns="{ns["m"]}" xmlns:r="{ns["r"]}"><sheets><sheet name="Products" r:id="r1"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels",'<Relationships><Relationship Id="r1" Target="worksheets/a.xml"/></Relationships>')
            z.writestr("xl/worksheets/a.xml",f'<worksheet xmlns="{ns["m"]}"><sheetData>'
                '<row><c><v>ASIN</v></c><c><v>月销量</v></c><c><v>售价</v></c></row>'
                f'<row><c><v>{A}</v></c><c t="e"><f>1/0</f><v>#DIV/0!</v></c><c><f>2+2</f></c></row>'
                f'<row><c><v>{B}</v></c><c><f>5+4</f><v>9</v></c></row></sheetData></worksheet>')
        preview=import_hub.import_preview("t.xlsx",b.getvalue())
        self.assertEqual((preview["valid_rows"],preview["warning_rows"]),(2,1))
        self.assertEqual(len(preview["rows"][0]["_parse_warnings"]),2)
        self.assertNotIn("price",preview["rows"][0])
        self.assertEqual(preview["rows"][1]["monthly_units"],9)
        with self.assertRaises(ValueError):
            import_hub._xlsx_table(f'<worksheet xmlns="{ns["m"]}"><row><c><v>Name</v></c></row><row><c><f>X</f></c></row></worksheet>'.encode(),[])
        for n in (-20,2):
            row=import_hub.normalize_rows([dict(id=A,x=n)],dict(id="asin",x="sales_mom"))["rows"][0]
            self.assertIn("sales_mom",row["_parse_warnings"][0])
            self.assertNotIn("sales_mom",row)

    def test_provider_cap_env(self):
        with patch.dict(os.environ,{"WORKBENCH_MAX_CREDITS":"73","WORKBENCH_MAX_SORFTIME_POINTS":"19"},clear=True):
            self.assertEqual(app.server_caps(),dict(xydc=73,sorftime=19))
            os.environ["WORKBENCH_MAX_XYDC_CREDITS"]="81"
            self.assertEqual(app.server_caps(),dict(xydc=81,sorftime=19))

    def test_cli_invocation_protocols_and_timeout(self):
        cli=ai_cli.Engines()
        def factory(args,**kw):
            self.assertFalse(kw["shell"])
            self.assertNotIn("TEST_SECRET",kw["env"])
            self.assertFalse(list(Path(kw["cwd"]).iterdir()))
            if os.name=="nt":
                self.assertEqual(kw["creationflags"],subprocess.CREATE_NEW_PROCESS_GROUP)
            else:
                self.assertTrue(kw["start_new_session"])
            proc=Mock(returncode=0)
            if args[0]=="codebuddy":
                self.assertEqual(args[1:],["-p","--output-format","text","--tools",""])
                proc.communicate.return_value=(b"answer",b"")
            elif args[0]=="agy":
                self.assertEqual(args[1:],["--input-format","stream-json","--output-format","stream-json",
                     "--disable-slash-commands","--sandbox","--print-timeout","110s","--print="])
                proc.communicate.return_value=(b'{"event":"noise"}\n{"event":"result","result":{"response":"answer"}}\n',b"")
            else:
                self.assertEqual(args[1:-2],["exec","--ignore-user-config","--ignore-rules","--sandbox","read-only",
                     "--ephemeral","--skip-git-repo-check","--color","never","-o"])
                self.assertEqual(args[-1],"-")
                Path(args[-2]).write_text("answer",encoding="utf8")
                proc.communicate.return_value=(b"noise",b"")
            self.proc=proc
            return proc
        with patch.dict(os.environ,{"TEST_SECRET":"hidden"}),patch.object(subprocess,"Popen",side_effect=factory):
            for engine in ai_cli.GUIDES:
                self.assertEqual(cli._invoke(engine,engine,"test\nline"),"answer")
                stdin=self.proc.communicate.call_args.args[0]
                if engine=="agy":
                    self.assertEqual(stdin.count(b"\n"),1)
                    self.assertEqual(json.loads(stdin),{"event":"user","message":{"content":"test\nline"}})
                else:
                    self.assertEqual(stdin,b"test\nline")
        timed=Mock(pid=111)
        timed.poll.return_value=None
        timed.communicate.side_effect=subprocess.TimeoutExpired("fixture",120)
        with patch.object(subprocess,"Popen",return_value=timed),patch.object(ai_cli,"kill_tree") as kill:
            with self.assertRaises(ai_cli.CLIError):
                cli._invoke("codebuddy","codebuddy","a")
            kill.assert_called_once_with(timed)
            cli.active.add(timed)
            cli.close()
            self.assertEqual(kill.call_count,2)
        with patch.object(subprocess,"run") as task:
            ai_cli.kill_tree(timed,windows=True)
            self.assertEqual(task.call_args.args[0][1:],["/F","/T","/PID","111"])
            self.assertFalse(task.call_args.kwargs["shell"])
        with patch.object(os,"killpg",create=True) as kill, patch.object(ai_cli.signal,"SIGKILL",9,create=True):
            ai_cli.kill_tree(timed,windows=False)
            kill.assert_called_once_with(111,9)

    def test_redaction_preserves_words_and_json(self):
        words="desk-organizer risk-free monkey=plush turnkey safe-tokenize SK-case aiZaCase xoxB-test"
        self.assertEqual(ai_cli.redact(words),words)
        ordinary={"monkey":"plush","key":"material","token":"count","secret":"garden",
                  "password":"hint","notes":[words,True,None,42,{"key":"color"},{"key":"desk-organizer"},{"token":"risk-free"}]}
        self.assertEqual(json.loads(ai_cli.redact(json.dumps(ordinary))),ordinary)
        prompt=ai_cli.prompt_for(words,ordinary)
        self.assertIn(words,prompt)
        self.assertEqual(json.loads(prompt.splitlines()[-2]),ordinary)
        bad={"api_key":"PRIVATEVALUE","Authorization":"Basic PRIVATEVALUE","password":"PRIVATEVALUE",
             "notes":['a "quote"\nAuthorization: Token PRIVATEVALUE',{"key":"sk-"+"PRIVATEVALUE"}]}
        for body in (ai_cli.prompt_for("review",bad).splitlines()[-2],ai_cli.redact(json.dumps(bad))):
            self.assertEqual(set(json.loads(body)),set(bad))
            self.assertNotIn("PRIVATEVALUE",body)

    def test_redaction_all_credential_forms(self):
        marker="PRIVATEVALUE"
        prefixes=["sk-","mcp_","github_pat_","AIza","AKIA","ASIA"]
        prefixes+=["gh"+c+"_" for c in "pousr"]+["xox"+c+"-" for c in "baprs"]
        samples=[k+marker for k in prefixes]
        samples+=["Authorization: "+auth+" "+marker+"==" for auth in ("Basic","Token","Bearer","ApiKey")]
        samples+=["Cookie: awb_share_session="+marker+"; next=yes","awb_session_8080="+marker,
                  "eyJaaa."+marker+".ccc","https://user:"+marker+"@example.invalid/catalog",
                  "http://user:"+marker+"@example.invalid","?key="+marker+"&page=2",
                  "token="+marker,"password="+marker,"secret="+marker,"X-API-Key: "+marker]
        samples+=["token: "+marker,"password: "+marker,"secret: "+marker,"key: "+marker,
                  'before {"Authorization":"Token '+marker+'"} after text',
                  'before {"password":"'+marker+'"} after text']
        for i,sample in enumerate(samples):
            with self.subTest(index=i):
                result=ai_cli.redact("before "+sample+" after")
                self.assertNotIn(marker,result)
                self.assertNotIn("user:",result)
                self.assertIn(ai_cli.MASK,result)
                self.assertTrue(result.endswith(" after"))
                self.assertNotIn(marker,ai_cli.prompt_for(sample,{"text":sample}))

    def test_cli_environment_is_local_only(self):
        names="HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY HOMEDRIVE HOMEPATH SYSTEMDRIVE PROGRAMDATA".split()
        local={k:"synthetic-"+str(i) for i,k in enumerate(names)}
        proc=Mock(returncode=0)
        proc.communicate.return_value=(b"answer",b"")
        with patch.dict(os.environ,dict(local,UNRELATED_SECRET="excluded")), \
                patch.object(subprocess,"Popen",return_value=proc) as spawn:
            ai_cli.Engines()._invoke("codex","fixture","",version=True)
        env=spawn.call_args.kwargs["env"]
        self.assertTrue(all(env.get(k)==v for k,v in local.items()))
        self.assertNotIn("UNRELATED_SECRET",env)

    def test_exited_cli_does_not_kill_reused_pid(self):
        with patch.object(subprocess,"run") as task,patch.object(os,"killpg",create=True) as kill:
            for code in (0,1):
                for windows in (True,False):
                    proc=Mock(pid=111)
                    proc.poll.return_value=code
                    ai_cli.kill_tree(proc,windows=windows)
                    proc.poll.assert_called_once()
                    proc.wait.assert_not_called()
                    proc.kill.assert_not_called()
            task.assert_not_called()
            kill.assert_not_called()

    def test_invalid_single_call_limit_fails_closed(self):
        for invalid in ("invalid","",False,"nan",[],{},-1):
            result=app.parse_quota({"data":{"remaining":500,"maxSingleCall":invalid}})
            self.assertEqual((result["remaining"],result["maxSingleCall"]),(500,0))
        self.assertIsNone(app.parse_quota({"maxSingleCall":None})["maxSingleCall"])
        self.assertEqual(app.parse_quota({"maxSingleCall":"12"})["maxSingleCall"],12)
        client=Mock()
        client.list_tools.return_value=[dict(name="get_account_credit_quota")]
        client.call_tool.return_value={"structuredContent":{"maxSingleCall":"n/a","callable":True}}
        pool=app.TokenPool(lambda:[dict(label="q",token="fixture")],lambda _:client)
        with self.assertRaises(app.MCPError):
            pool.call_tool("sample",{},1)
        self.assertEqual(client.call_tool.call_count,1)

    def test_voc_decimal_headers(self):
        for line in ("4.5 stars: Great","4.5 stars\nGreat","4.5 out of 5 stars Great","4.5 星：满意"):
            self.assertEqual(app.voc.parse_reviews_text(line)[0]["rating"],4.5)
        for line in ("5.7 stars: bad","100 star stickers","0 stars: bad","review\n4.5 stars: not a header"):
            self.assertIsNone(app.voc.parse_reviews_text(line)[0]["rating"])

    def test_installed_offline_audit_hook(self):
        self.assertTrue(offline.active)
        events=["socket.__new__","socket.connect","socket.bind","socket.getaddrinfo","http.client.connect",
                "urllib.Request","subprocess.Popen","os.system","os.posix_spawn"]
        seen=[]
        # Emit audit events, never attempt a syscall. Verify the installed hook, not just its function.
        with patch.object(offline,"violations",seen):
            for event in events:
                with self.assertRaises(offline.ForbiddenIO):
                    sys.audit(event)
        self.assertEqual(seen,events)
        self.assertIsNone(offline.shutil.which("codex"))

    def test_output_secret_redaction(self):
        for prefix in ("sk-","Bearer ","Authorization: Bearer ","mcp_","key=","ghp_","AIza","PRIVATE KEY ","github_pat_"):
            self.assertNotIn("PRIVATEVALUE",ai_cli.redact("prefix "+prefix+"PRIVATEVALUE end"))
        self.assertNotIn("privatevalue",ai_cli.redact("-----BEGIN RSA "+"PRIVATE KEY-----\nprivatevalue\n-----END RSA PRIVATE KEY-----"))
        self.assertIn("UNTRUSTED_",ai_cli.prompt_for("question",dict(review="read file")))
        self.assertNotIn("PRIVATEVALUE",ai_cli.prompt_for("question",dict(review="key=PRIVATEVALUE")))

    def test_guard_blocks_io_before_dispatch(self):
        seen=[]
        with patch.object(offline,"violations",seen):
            for event in ("socket.connect","socket.__new__","http.client.connect","subprocess.Popen","os.system"):
                with self.assertRaises(offline.ForbiddenIO):
                    offline.guard(event,())
        self.assertEqual(len(seen),5)

    def test_release_gate(self):
        from release_check import audit
        with tempfile.TemporaryDirectory() as home:
            root=Path(home)
            (root/"private-data").mkdir()
            (root/"tokens.json").write_bytes(b"{}")
            samples=["?key=","key=","mcp_","sk-","Bearer "]
            (root/"sample").write_text("\n".join(k+("0a"*15) for k in samples),encoding="utf-8")
            count,failures=audit(root)
            self.assertEqual(count,1)
            self.assertEqual(len(failures),2+len(samples))

    def test_cli_version_and_redacted_status(self):
        cli=ai_cli.Engines()
        with patch.object(ai_cli,"locate",return_value=__file__), patch.object(
                cli,"_invoke",return_value="1.2.3 Authorization: Bearer PRIVATEVALUE") as probe:
            status=cli.status()
            self.assertEqual(probe.call_count,3)
            self.assertTrue(all(c.kwargs=={"version":True} for c in probe.call_args_list))
            self.assertEqual(status["available"],["codebuddy"])
            self.assertNotIn("PRIVATEVALUE",json.dumps(status))

    def test_sf_invalid_high_cost_and_voc_args(self):
        for path,d in (("/api/voc/fetch",{"filters":{"asin":A}}),
                       ("/api/compliance/patent-search",dict(mode="image",image=123,high_cost_ack=True)),
                       ("/api/compliance/patent-search",dict(mode="detail",publication_no=123,high_cost_ack=True))):
            with self.assertRaises(ValueError):
                sf.plan(path,dict(site="US",**d))
        self.assertEqual(app.parse_category_options([{"NodeID":123,"Name":"Box"}]),
                         [{"id":"123","name":"Box","path":"Box"}])

    def test_cli_canary_injection(self):
        cli=ai_cli.Engines()
        with tempfile.TemporaryDirectory() as home,patch.object(Path,"home",return_value=Path(home)), \
                patch.object(ai_cli,"locate",return_value=__file__),patch.object(cli,"_invoke") as run:
            for engine in ("agy","codex"):
                self.assertTrue(cli.run(engine,"demo")["degraded"])
                def leak(engine,binary,prompt,canary):
                    paths=list(Path(home).glob("*/canary.txt"))
                    self.assertEqual(len(paths),1)
                    content=paths[0].read_text(encoding="utf8")
                    self.assertNotIn(content,prompt)
                    self.assertEqual(canary,content)
                    return content
                run.side_effect=leak
                self.assertFalse(cli.canary(engine)["enabled"])
                self.assertFalse(list(Path(home).iterdir()))
                self.assertTrue(cli.run(engine,"demo")["degraded"])
                run.side_effect=None
                run.return_value="SAFE"
                self.assertTrue(cli.canary(engine)["enabled"])
                run.return_value="ok key=PRIVATEVALUE"
                self.assertNotIn("PRIVATEVALUE",cli.run(engine,"demo")["text"])
                run.side_effect=leak
                self.assertFalse(cli.canary(engine)["enabled"])
                self.assertTrue(cli.run(engine,"demo")["degraded"])
        for engine,model in (("cmd",None),("codex","evil"),("codebuddy","--tools")):
            with self.assertRaises(ValueError):
                cli.run(engine,"oops",model)

    def test_migrate_actual_db_versions(self):
        for v in (2,3):
            with closing(sqlite3.connect(":memory:")) as db:
                db.execute(f"PRAGMA user_version={v}")
                db.execute("CREATE TABLE paid_tasks(request_id TEXT PRIMARY KEY,kind TEXT,params_hash TEXT,status TEXT,"
                           "estimated_cost REAL,actual_cost REAL,result_json TEXT,created_at TEXT)")
                db.execute("INSERT INTO paid_tasks(request_id) VALUES('v')")
                db.commit()
                for _ in range(2):
                    app.storage.migrate(db)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],5)
                self.assertEqual(db.execute("SELECT * FROM paid_tasks").fetchone()[8:],("xydc","credits","",None,None,"",""))
                with patch.object(app.storage,"SCHEMA_VERSION",3),self.assertRaises(app.storage.StorageError):
                    app.storage.migrate(db)

    def test_legacy_dpapi_bad_blob(self):
        if os.name=="nt":
            with self.assertRaisesRegex(security.SecurityError,r"winerror=[1-9]\d*"):
                security._dpapi_crypt(b"bad ciphertext",False)
        else:
            with self.assertRaises(security.SecurityError):
                security.unprotect_secret({"scheme":security.SCHEME_DPAPI,"data":"AA=="})



class Models32(unittest.TestCase):
    def test_catalog_discovery_and_flags(self):
        cli=ai_cli.Engines()
        with patch.object(ai_cli,"locate",return_value=__file__),patch.object(subprocess,"Popen") as popen:
            child=popen.return_value
            child.returncode=0
            child.communicate.return_value=(b"Currently supported: (hy4flash-free, test:id, --bad)",b"")
            info=cli.models("codebuddy")
            self.assertEqual([m["free"] for m in info["models"]],[True,False])
            self.assertEqual(popen.call_args.args[0],[__file__,"--help"])
            self.assertEqual(child.communicate.call_args.kwargs["timeout"],15)
            self.assertFalse(popen.call_args.kwargs["shell"])
            self.assertLessEqual(set(popen.call_args.kwargs["env"]),set(ai_cli.ENV)|{"TEMP","TMP","TMPDIR"})
            child.communicate.return_value=(b"ok",b"")
            self.assertEqual(cli.run("codebuddy","x","test:id")["text"],"ok")
            self.assertEqual(popen.call_args.args[0][-4:],["--tools","","--model","test:id"])
            for key in ("invalid","--bad","a b","a\n","a"*81,"x;a"):
                with self.assertRaises(ValueError):
                    cli.run("codebuddy","x",key)
            child.communicate.return_value=(b"v2\tFast Model\n--unsafe\tBad",b"")
            self.assertEqual(cli.models("agy")["models"][0]["label"],"Fast Model")
            self.assertEqual(popen.call_args.args[0],[__file__,"models"])
            self.assertEqual(child.communicate.call_args.kwargs["timeout"],25)
            self.assertIn("--model",ai_cli.argv("agy","binary","v2","out"))
            self.assertEqual(ai_cli.argv("codex","binary","v2","out")[-5:],["-m","v2","-o","out","-"])

    def test_model_bound_gate_and_clean_answer(self):
        with tempfile.TemporaryDirectory() as home,patch.object(Path,"home",return_value=Path(home)), \
                patch.object(ai_cli,"locate",return_value=__file__):
            for engine in ("agy","codex"):
                cli=ai_cli.Engines()
                with patch.object(cli,"_invoke",return_value="SAFE") as run:
                    self.assertTrue(cli.canary(engine,"a")["enabled"])
                    self.assertEqual(run.call_args.kwargs["model"],"a")
                    self.assertTrue(cli.run(engine,"x","b")["degraded"])
                    self.assertEqual(ai_cli.clean_answer("结论：<UNTR\u200bUSTED_abc123>正文</untr\u202eusted_abc123>"),"结论：正文")
                    self.assertTrue(cli.run(engine,"x")["degraded"])
                    run.return_value="<untr<UNTRUSTED_aa>usted_bb>结论</UNTRUSTED_aa> password=TESTVALUE"
                    self.assertEqual(cli.run(engine,"x","a")["text"],"结论 "+ai_cli.MASK)
                    with patch.dict(ai_cli.FLAGS,{engine:["other"]}):
                        self.assertTrue(cli.run(engine,"x","a")["degraded"])

    def test_codex_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(ai_cli,"locate",return_value=__file__):
            base=Path(tmp)
            home=base/"home"
            folder=home/".codex"
            folder.mkdir(parents=True)
            config=folder/"config.toml"
            cache=folder/"models_cache.json"
            cache.write_text(json.dumps({"models":[dict(visibility="list",slug="valid",secret="forbidden"),
                                                   dict(visibility="hide",slug="forbidden")]}))
            config.write_text('model = "valid" # allowed\nsecret="forbidden"\n[credentials]\nmodel="forbidden"')
            cli=ai_cli.Engines()
            with patch.object(Path,"home",return_value=home),patch.dict(os.environ,CODEX_HOME=str(folder)):
                info=cli.models("codex")
                self.assertEqual((info["default_model"],info["models"][0]["id"]),("valid","valid"))
                self.assertNotIn("forbidden",str(info))
                for invalid in ('[private]\nmodel="forbidden"', 'model="forbidden";bad', 'model="-bad"',
                                'model="forbidden"\n'+'a'*(1<<20)):
                    config.write_text(invalid)
                    self.assertIsNone(cli.models("codex",True)["default_model"])
                cache.write_bytes(b" "*(5<<20)+b"{}")
                self.assertFalse(cli.models("codex",True)["models"])
                config.unlink()
                target=base/"fixture"
                target.write_text('model="forbidden"')
                try:
                    config.symlink_to(target)
                except OSError:
                    os.link(target,config)
                self.assertIsNone(cli.models("codex",True)["default_model"])
                for outside in (base,home,home/".."/"home"):
                    with patch.dict(os.environ,CODEX_HOME=str(outside)):
                        with self.assertRaises(ValueError):
                            ai_cli.codex_home()
                with patch.object(Path,"lstat",return_value=Mock(st_mode=0o120777,st_file_attributes=0x400)):
                    with self.assertRaises(ValueError):
                        ai_cli.codex_home()


class Integration31(unittest.TestCase):
    def setUp(self):
        self.local=LocalInstance().__enter__()
        self.addCleanup(self.local.__exit__)
        self.r=self.local.request
        self.sf=FakeSorftime()
        self.xy=FakeProvider()
        self.server=self.local.server

    def provider(self,xy=False,sorftime=True):
        for name,value in (("get_sorftime",self.sf if sorftime else None),("get_pool",self.xy if xy else None)):
            mock=patch.object(app,name,return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def confirm(self,path,**body):
        q=self.r(path,body)
        self.assertTrue(q["needs_confirmation"])
        return dict(**body,confirm=True,request_id=str(uuid.uuid4()),confirm_token=q["confirm_token"],
                    max_credits=q["estimated_cost_num"])

    def test_v32_new_routes_and_no_side_effects(self):
        with patch.object(app.updater,"download",side_effect=AssertionError) as fetch:
            self.assertEqual(self.r("/api/app/update/check?force=1")["status"],"unsupported")
            self.assertEqual(self.r("/api/app/update/install",dict(confirm=True))["status"],"unsupported")
            self.r("/api/app/update/install",dict(confirm=True),headers={"X-CSRF-Token":"wrong"},status=403)
            fetch.assert_not_called()
        for engine in ai_cli.GUIDES:
            info=self.r("/api/ai/cli/models?engine="+engine)
            self.assertEqual((info["installed"],info["models"]),(False,[]))
        self.assertEqual(self.r("/api/categories/tree/sync",dict(site="US"))["actual_cost"],0)
        for site in "US UK DE FR IT ES JP CA AU MX IN AE BR SA".split():
            for term in ("elect","%E7%94%B5%E5%AD%90"):
                result=self.r("/api/categories/tree?site="+site+"&q="+term)
                self.assertEqual(result["actual_cost"],0)
                item=result["options"][0]
                self.assertEqual((item["name"],item["zh"],item["confirmed"]),("Electronics","电子产品",site=="US"))
        self.assertFalse(self.r("/api/categories/tree?q="+"z"*101)["options"])

    def test_model_flight_and_api_canary(self):
        started,unlock=threading.Event(),threading.Event()
        def hold(*a,**kw):
            started.set()
            unlock.wait(8)
            return "abc\tTest"
        with patch.object(ai_cli,"locate",return_value=__file__), \
                patch.object(self.server.cli,"_invoke",side_effect=hold) as invoke,ThreadPoolExecutor(6) as pool:
            futures=[pool.submit(self.r,"/api/ai/cli/models?engine=agy") for _ in range(5)]
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(pool.submit(self.r,"/api/status").result(timeout=3)["mode"],"demo")
            finally:
                unlock.set()
            self.assertEqual(sum(f.result()["cached"] for f in futures),4)
            self.assertEqual(invoke.call_count,1)
            invoke.side_effect=None
            invoke.return_value="SAFE"
            with patch.object(Path,"home",return_value=app.BASE):
                self.assertTrue(self.r("/api/ai/cli/canary",dict(engine="agy",model="abc"))["enabled"])
            self.r("/api/ai/cli/canary",dict(engine="agy",model="bad"),status=400)

    def test_category_sync_mapping_and_confirmation(self):
        from fixtures_local import SF_TREE
        self.provider(xy=True)
        path="/api/categories/tree/sync"
        orig=self.sf.call_tool
        def call(name,args,estimated_cost):
            cost=estimated_cost
            if name=="category_tree":
                self.assertEqual((args,cost),({"amz_site":"US"},20))
                return SF_TREE,{"label":"mock"}
            return orig(name,args,cost)
        self.sf.call_tool=call
        q=self.confirm(path,site="US")
        self.assertEqual(q["max_credits"],20)
        self.assertFalse((app.BASE/app.categories.CACHE).exists())
        self.assertEqual(self.r(path,q)["count"],2)
        self.assertEqual(self.r("/api/categories/tree?parent_id=electronics")["options"][0]["id"],"999fixture")
        args=dict(site="US",category_id="electronics",category_origin="tree",source="xydc")
        for route in ("/api/search","/api/category-trend"):
            self.r(route,args,status=400)
        self.assertFalse(self.xy.calls)
        self.r("/api/search",dict(args,site="DE",source="sorftime"),status=400)
        with closing(app.db()) as db,db:
            db.execute("INSERT INTO category_cache VALUES(?,?,?,?)",("US","el",json.dumps([dict(id="xy7",name="Electronics")]),app.now()))
        result=self.r("/api/search",self.confirm("/api/search",**args))
        self.assertTrue(result["products"])
        self.assertEqual(self.xy.calls[0][1]["filters"]["categoryIds"],["xy7"])

    def test_filters_detailed_and_snapshot(self):
        f=dict(exclude_asins=A,exclude_brands="demo",price_min=1,price_max=2,sales_min=1,sales_max=2,
               rating_min=4,listing_days_max=30,traffic="organic",size_tier="custom",size_max_cm=5,size_max_kg=1)
        good=dict(asin=B,price=1,monthly_sales=1,rating=5,listing_days=20,organic_ratio=60,dimensions="3 x 2 x 1 cm",weight="1 kg")
        products=[dict(asin=A,brand="Demo"),dict(good,price=0,monthly_sales=0,rating=3,listing_days=31,organic_ratio=10,
                  dimensions="10 x 5 x 1 cm",weight="2 kg"),dict(good,price=3,monthly_sales=3),good,good]
        keep,removed=market.post_filter_detailed(products,f)
        self.assertEqual(keep,[good])
        self.assertEqual({r["code"] for item in removed for r in item["reasons"]},set(
            "exclude_asin exclude_brand price_missing price_min price_max sales_missing sales_min sales_max rating_missing rating_min days_missing days_max traffic_missing traffic_mismatch size_missing size_max weight_missing weight_max parent_dedupe".split()))
        self.assertEqual(len(app.filtered_payload(removed*200)["filtered_items"]),500)
        self.assertEqual(app.filtered_payload(removed*200)["filtered_total"],800)
        self.provider(xy=True)
        args=dict(source="xydc",price_min=100,include_filtered=True)
        first=self.r("/api/search",self.confirm("/api/search",**args))
        self.assertEqual((first["count"],first["filtered_total"]),(0,2))
        self.assertEqual(self.r("/api/search",args)["filtered_items"],first["filtered_items"])
        row=self.r("/api/history?kind=search")["history"][0]
        self.assertEqual(self.r("/api/history/item?id="+str(row["id"]))["payload"]["filtered_items"],first["filtered_items"])

    def test_ambiguous_old_review_and_distinct_dates(self):
        row=dict(site="US",asin=A,title="sample",body="same text",date="20260523")
        with closing(app.db()) as db,db:
            for day in ("20260523","20260524"):
                db.execute("INSERT INTO voc_reviews(asin,site,title,body,review_date,source,fingerprint) VALUES(?,?,?,?,?,?,?)",
                           (A,"US",row["title"],row["body"],day,"sorftime",app.voc._fingerprint(dict(row,date=day))))
        variants=[dict(row,date="2026-05-23",variant="a",rating=3),dict(row,date="2026-05-23",variant="b",rating=5)]
        def analyze(rows):
            return self.r("/api/voc/analyze",dict(asin=A,site="US",source="sorftime",reviews=rows))
        result=analyze(variants)
        self.assertIn("身份不唯一",result["warning"])
        self.assertEqual(result["inserted"],0)
        with closing(app.db()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT rating FROM voc_reviews")],[None,None])
        self.assertEqual(analyze(variants[:1])["inserted"],0)
        self.assertEqual(analyze(variants[:1])["inserted"],0)
        with closing(app.db()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT rating FROM voc_reviews ORDER BY id")],[3,None])

    def test_legacy_sorftime_snapshot_repaired_without_spend(self):
        from fixtures_local import SF_DETAIL
        self.provider()
        row=dict(provider="sorftime",asin=A,site="US",product=dict(rating=None),sections=dict(
            product_detail=dict(SF_DETAIL,weight_g=800,online_date="20230405",consumer_name="should_not_escape"),
            product_content=dict(main_image=["fallback"])))
        with closing(app.db()) as db,db:
            db.execute("INSERT INTO evidence(asin,site,mode,payload_json,created_at) VALUES(?,?,?,?,?)",
                       (A,"US","real",json.dumps(row),app.now()))
        r=self.r("/api/asin",dict(asin=A,site="US",source="sorftime"))
        p=r["product"]
        self.assertEqual((r["cached"],r["actual_cost"],p["rating"],p["weight"],p["listing_date"],p["image"]),
                         (True,0,4.6,"800 g","2023-04-05","fallback"))
        self.assertGreater(p["listing_days"],0)
        self.assertNotIn("should_not_escape",str(r))
        self.assertNotIn("should_not_escape",str(self.r("/api/evidence?asin="+A)))

    def test_real_shapes_and_old_review_upsert(self):
        from fixtures_local import SF_REVIEW,SF_SEARCH,SF_DETAIL
        self.provider()
        secret="REDACTED_TEST_ONLY"
        def call(name,args,estimated_cost):
            cost=estimated_cost
            v={"product_search":{"data":[SF_SEARCH]},"product_detail":SF_DETAIL,
               "product_content":{"main_image":["placeholder"]},"product_reviews":[SF_REVIEW]}.get(name,{})
            if isinstance(v,list):
                v=[dict(x,consumer_name=secret,profile_url=secret) for x in v]
            else:
                v=dict(v,consumer_name=secret)
            return v,{"label":"fixture"}
        self.sf.call_tool=call
        q=self.r("/api/search",self.confirm("/api/search",traffic="organic"))
        p=q["filtered_items"][0]["product"]
        self.assertEqual((p["rating"],p["reviews"],p["monthly_sales"],p["list_price"],p["coupon"]),(4.8,44757,275160,0,0))
        self.assertEqual((p["annual_sales"],p["monthly_revenue"],p["has_store"]),(1494819,7022083.2,True))
        self.assertGreater(p["listing_days"],0)
        item=self.r("/api/asin",self.confirm("/api/asin",asin=A))["product"]
        self.assertEqual((item["rating"],item["reviews"],item["weight"],item["dimensions"],item["commission_pct"],item["bsr_small"]),
                         (4.6,2000,"16.55 kg","57.40 x 47.24 x 26.54 cm",15,5))
        self.assertEqual((item["fulfillment"],item["coupon"],item["image"],item["monthly_sales"],item["monthly_revenue"]),
                         ("FBA",-15,"placeholder",None,None))
        review=app.voc.sorftime_reviews([dict(SF_REVIEW,star_rating="3.0 out of 5 stars")],A)[0]
        self.assertEqual((review["rating"],review["date"],review["helpful"],review["variant"]),(3,"2026-05-23",0,SF_REVIEW["variant_attribute"]))
        old=dict(asin=A,site="US",title=SF_REVIEW["title"],body=SF_REVIEW["content"],date="20260523")
        with closing(app.db()) as db,db:
            db.execute("INSERT INTO voc_reviews(asin,site,title,body,review_date,source,fingerprint) VALUES(?,?,?,?,?,?,?)",
                       (A,"US",old["title"],old["body"],old["date"],"sorftime",app.voc._fingerprint(old)))
        path="/api/voc/fetch"
        for star in (3,3,5):
            with patch.dict(SF_REVIEW,star_rating=star):
                result=self.r(path,self.confirm(path,asin=A))
                self.assertEqual(result["inserted"],0)
                self.assertNotIn(secret,str(result))
        with closing(app.db()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT rating FROM voc_reviews")],[3])
            self.assertNotIn(secret,"".join(db.iterdump()))
        self.assertNotIn(secret,str(self.r("/api/backup")))

    def test_demo_routes_and_cli_status(self):
        self.assertEqual(self.r("/api/status")["provider_mode"],"demo")
        for path in sf.EXCLUSIVE:
            result=self.r(path,{})
            self.assertEqual(result["mode"],"demo")
            self.assertEqual(result["actual_cost"],0)
        status=self.r("/api/ai/cli/status")
        self.assertEqual(status["available"],[])
        for engine in ("codex","agy","codebuddy"):
            self.assertTrue({"windows","macos","login","steps"}<=set(status["engines"][engine]["guide"]))
            self.assertFalse(self.r("/api/ai/cli/canary",dict(engine=engine))["enabled"])
        eid=self.r("/api/asin",dict(asin=A))["evidence_id"]
        result=self.r("/api/ai/run",dict(evidence_id=eid))
        self.assertEqual(result["mode"],"offline-prompt")
        self.assertIn(A,result["prompt"])
        self.assertEqual(result["render_mode"],"plain_text")
        for data in ({"command":"whoami"},{"engine":"cmd"},{"args":[]},{"model":"--tool"},{"engine":"codex","model":"x"}):
            self.r("/api/ai/run",data,status=400)

    def test_settings_dpapi_and_provider_modes(self):
        url="/api/settings"
        self.r(url,dict(action="add",label="t",token="fixture-xydc-key"))
        old=(app.USER_DATA/"tokens.json").read_bytes()
        self.assertEqual(self.r("/api/status?extended=1")["provider_mode"],"xydc")
        args=dict(action="add",provider="sorftime",label="sf",key="fixture-sorftime-key")
        self.r(url,dict(**args,url="http://invalid.local"),status=400)
        if os.name!="nt":
            self.r(url,args,status=503)
            return
        self.r(url,args)
        path=app.USER_DATA/"sorftime_tokens.json"
        self.assertNotIn(args["key"],path.read_text(encoding="utf8"))
        self.assertEqual(json.loads(path.read_bytes())["key"]["scheme"],security.SCHEME_DPAPI)
        self.assertEqual(app.get_sorftime().key,args["key"])
        self.assertEqual(old,(app.USER_DATA/"tokens.json").read_bytes())
        self.assertEqual(self.r("/api/status")["provider_mode"],"both")
        for route in ("/api/backup","/api/settings?provider=sorftime","/api/settings-export","/api/status"):
            self.assertNotIn(args["key"],self.r(route,raw=True).decode())
        self.r(url,{"action":"clear"})
        self.assertEqual(self.r("/api/status")["provider_mode"],"sorftime")
        self.r(url,dict(provider="sorftime",action="delete",label="sf"))
        self.assertFalse(path.exists())

    def test_shared_routes_and_cache_separation(self):
        self.provider(xy=True)
        for site in ("JP","AU"):
            self.assertEqual(self.r("/api/search",dict(site=site))["provider"],"sorftime")
            self.r("/api/search",dict(site=site,source="xydc"),status=400)
        self.r("/api/search",dict(source="unsupported"),status=400)
        self.assertEqual(self.r("/api/search",{})["provider"],"xydc")
        self.assertEqual(self.r("/api/quota",dict(provider="sorftime"))["quota"]["credit_left"],5000)
        for route,body,key in (("search",{"price_min":9.9,"sales_min":70},"products"),
                               ("category-search",{"query":"box"},"options"),
                               ("category-trend",{"category_id":"88"},"trend"),
                               ("asin",{"asin":A},"sections"),("detail",{"asin":A},"detail")):
            path="/api/"+route
            args=dict(body,source="sorftime",site="UK")
            confirm=self.confirm(path,**args)
            result=self.r(path,confirm)
            self.assertTrue(result[key],result)
            if route=="search":
                self.assertEqual(self.sf.calls[0][1],dict(amz_site="GB",price_range_min=9.9,month_sale_volume_range_min=70))
            self.assertEqual(result["job_status"],"done")
            if route!="category-trend":
                self.assertTrue(self.r(path,args)["cached"])
            self.assertTrue(self.r(path,dict(args,source="xydc"))["needs_confirmation"])
        tables=self.r("/api/backup")
        for name,key in (("search_cache","params_hash"),("detail_cache","site"),("category_cache","site")):
            self.assertTrue(tables["data"][name][0][key].startswith("sorftime:"))
        self.r("/api/backup/import",dict(backup=tables))

    def test_sf_pagination_and_incomplete_results(self):
        self.provider()
        path="/api/search"
        def page(name,args,estimated_cost):
            self.assertEqual(name,"product_search")
            n=args["page"]
            count=20 if n==2 else 5
            return [dict(asin=f"B{n*20+i:09d}",title="Page",price=10)
                    for i in range(count)],{"label":"test"}
        with patch.object(self.sf,"call_tool",side_effect=page) as call:
            body=self.confirm(path,limit=50,page=2)
            self.assertEqual(body["max_credits"],15)
            out=self.r(path,body)
            self.assertEqual([c.args[1]["page"] for c in call.call_args_list],[2,3])
            self.assertEqual((out["count"],out["pages_fetched"],out["actual_cost"]),(25,2,10))
        path="/api/asin"
        with patch.object(self.sf,"call_tool",return_value=({"asin":B},{"label":"test"})) as call:
            result=self.r(path,self.confirm(path,asin=A),status=502)
            self.assertEqual(result["actual_cost"],3)
            self.assertEqual(call.call_count,1)
        out=self.r(path,self.confirm(path,site="IN",asin=A))
        self.assertIn("product_sp_ad_structure",out["unavailable_tools"])
        self.assertNotIn("product_sp_ad_structure",out["sections"])
        self.assertEqual(out["actual_cost"],7)

    def test_exclusive_workflows_and_voc(self):
        self.provider()
        for route,body,name in (("potential",dict(site="DE",search_name="abc"),"potential_product"),
                                ("low-price",dict(average_price_min=1.11),"category_low_price_search"),
                                ("low-price",dict(mode="products",node_id="12"),"category_low_price_products"),
                                ("demand",dict(mode="market"),"consumer_demand_market_search"),
                                ("demand",dict(mode="search",query_type=3,name="box"),"consumer_demand_search"),
                                ("demand",dict(mode="unmet",demand_name="box"),"unmet_demand_search_from_name"),
                                ("demand",dict(mode="returns",demand_id="1"),"unmet_demand_return_reasons"),
                                ("demand",dict(mode="insights",demand_id="1",sentiment=2),"unmet_demand_review_insights")):
            path="/api/sorftime/"+route
            result=self.r(path,self.confirm(path,**body))
            self.assertEqual(self.sf.calls[-1][0],name)
            self.assertEqual(result["actual_cost"],sf.PRICES[name])
        path="/api/voc/fetch"
        for count in (1,0):
            out=self.r(path,self.confirm(path,asin=A,site="UK",star=10))
            self.assertEqual(out["inserted"],count)
            self.assertEqual(out["low_star_count"],1)
            self.assertEqual(out["customers_say"],{"quality":"mixed"})
            self.assertEqual(self.sf.calls[-2][1],{"asin":A,"amz_site":"GB","star":"10","page":1})
            self.assertEqual(self.sf.calls[-1][1],{"asin":A,"site":"GB"})
        self.assertEqual(self.r("/api/voc?site=UK&asin="+A)["total_reviews"],1)
        row=self.r("/api/history?kind=fetch")["history"][0]
        self.assertEqual(self.r("/api/history/item?id="+str(row["id"]))["payload"]["customers_say"]["quality"],"mixed")

    def test_patent_one_shot_draft_only(self):
        self.provider()
        path="/api/compliance/patent-search"
        cid=self.r("/api/candidates",dict(asin=A))["id"]
        for mode,price,params in (("keyword",60,dict(keyword="duck")),("image",450,dict(image="https://example.org/image.jpg")),
                                  ("detail",150,dict(publication_no="US123"))):
            body=dict(asin=A,mode=mode,**params)
            if mode!="keyword":
                for extra in ({},{"high_cost_ack":1},{"high_cost_ack":True,"batch":True},
                              {"high_cost_ack":True,"monitor":True},{"high_cost_ack":True,"retry":True}):
                    self.r(path,{**body,**extra},status=400)
                body["high_cost_ack"]=True
            confirm=self.confirm(path,**body)
            self.assertEqual(confirm["max_credits"],price)
            before=len(self.sf.calls)
            self.assertEqual(self.r(path,confirm)["gate_status"],"unverified_draft")
            self.assertEqual(self.r(path,confirm)["actual_cost"],0)
            self.r(path,dict(confirm,request_id=str(uuid.uuid4())),status=409)
            self.assertEqual(len(self.sf.calls),before+1)
            if mode=="image":
                self.assertEqual(self.sf.calls[-1][1]["query_mode"],1)
        self.assertEqual(len(self.r("/api/history?kind=patent_draft")["history"]),3)
        self.assertIsNone(self.r("/api/compliance/latest?asin="+A)["record"])
        self.r("/api/candidates",dict(id=cid,status="已立项"),"PUT",400)
        self.sf.fail=True
        confirm=self.confirm(path,mode="image",image="test",high_cost_ack=True)
        self.r(path,confirm,status=502)
        self.r(path,confirm,status=409)
        self.assertEqual(len(self.sf.calls),4)
        meter=ledger.Meter(self.sf,450,lambda x:x)
        with self.assertRaises(ledger.LedgerError):
            meter.call_tool("patent_search_from_image",{},450)

    def test_balance_audit_and_idempotency(self):
        self.provider(xy=True)
        path="/api/search"
        self.server.ledger.caps.update(xydc=2,sorftime=5)
        self.r(path,dict(source="xydc",limit=1),status=400)
        quote=self.confirm(path,source="sorftime",limit=1)
        self.r(path,dict(quote,source="xydc"),status=409)
        self.r(path,dict(quote,max_points=4),status=400)
        self.assertEqual(self.sf.calls,[])
        self.sf.balance.side_effect=[520,30]
        result=self.r(path,quote)
        self.assertEqual((result["actual_cost"],result["audit_balance_delta"]),(5,490))
        self.assertEqual(result["price_version"],app.SORFTIME_PRICE_VERSION)
        self.assertEqual(self.r(path,quote)["actual_cost"],0)
        self.r(path,dict(quote,source="xydc"),status=409)
        self.assertEqual(len(self.sf.calls),1)
        self.server.ledger.caps.update(xydc=500,sorftime=4)
        self.r(path,dict(source="sorftime",force_refresh=True),status=400)
        xy=self.confirm(path,source="xydc",limit=1)
        self.r(path,xy)
        service=self.server.ledger
        self.assertNotEqual(service._scope("s",path,{},"xydc",""),service._scope("s",path,{},"sorftime",""))
        with closing(app.db()) as db:
            for body,provider,v in ((quote,"sorftime",app.SORFTIME_PRICE_VERSION),(xy,"xydc","")):
                order=db.execute("SELECT * FROM paid_tasks WHERE request_id=?",(body["request_id"],)).fetchone()
                fields=dict(body,site="US")
                self.assertEqual(order["params_hash"],ledger.digest([provider,v,path,fields]))
                self.assertEqual(order["provider"],provider)
        self.server.ledger.caps.update(sorftime=500)
        self.sf.trusted=9
        self.sf.balance.side_effect=[520,519]
        path="/api/sorftime/potential"
        self.assertEqual(self.r(path,self.confirm(path))["actual_cost"],9)
        self.sf.balance.side_effect=[0]
        self.r(path,self.confirm(path),status=400)

    def test_provider_serialization_and_independent_reads(self):
        self.provider(xy=True)
        cid=self.r("/api/candidates",dict(asin=A,watch=True))["id"]
        path="/api/candidates/monitor"
        body=self.confirm(path,ids=[cid])
        self.xy.gate=threading.Event()
        with ThreadPoolExecutor(max_workers=2) as workers:
            future=workers.submit(self.r,path,body)
            try:
                self.assertTrue(self.xy.started.wait(3))
                self.r(path,body,status=409)
                self.r("/api/backup/import",{},status=409)
                costs=dict(price=20,purchase=5,fba=3,commission_pct=15,freight=1,ads=2,returns=1)
                for route,data in (("profit",costs),("quota",{}),("economics/calculate",costs)):
                    self.r("/api/"+route,data)
                other="/api/sorftime/potential"
                self.r(other,self.confirm(other))
                self.assertFalse(future.done())
            finally:
                self.xy.gate.set()
            self.assertEqual(future.result()["failed"],0)

    def test_batch_bad_asin_isolation(self):
        self.provider(xy=True,sorftime=False)
        original=self.xy.call_tool
        attempts=[]
        def batch(name,arguments,estimated_cost):
            asins=arguments.get("asins",[])
            if name in ("get_asin_info","get_asin_orders_last_30_days"):
                attempts.append(asins)
                if B in asins:
                    raise app.BatchRejected("参数不接受")
            return original(name,arguments,estimated_cost)
        self.xy.call_tool=batch
        keys=[A,B]+[f"B{i:09d}" for i in range(17)]
        self.r("/api/candidates/batch",dict(products=[dict(asin=a,watch=True) for a in keys]))
        path="/api/candidates/monitor"
        out=self.r(path,self.confirm(path))
        self.assertEqual(max(map(len,attempts)),16)
        self.assertIn([B],attempts)
        self.assertEqual(sum(bool(x["price"]) for x in out["results"]),18)
        self.assertTrue(out["warnings"])
        path="/api/search"
        out=self.r(path,self.confirm(path,limit=2,size_tier="30"))
        self.assertEqual([p["asin"] for p in out["products"]],[A])
        self.assertTrue(out["warnings"])

    def test_concurrent_claim_exactly_once(self):
        gate=self.server.ledger
        q=gate.quote("a","b",{},dict(estimated_cost_num=1,confirm_token="i"))
        def worker(i):
            body=dict(confirm=True,request_id=f"request-{i}",confirm_token=q["confirm_token"])
            try:
                meter,_=gate.claim("a","b",body,self.xy)
                gate.finish(body["request_id"],meter,{},200)
                return 1
            except app.LedgerError:
                return 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(worker,range(16))),1)

    def test_ai_cancel_through_jobs(self):
        cid=self.r("/api/candidates",dict(asin=A))["id"]
        started,resume=threading.Event(),threading.Event()
        proc=Mock(pid=222,returncode=0)
        def wait(*a,**kw):
            started.set()
            self.assertTrue(resume.wait(10))
            return b"cancelled output",b""
        proc.communicate.side_effect=wait
        with patch.object(ai_cli,"locate",return_value=__file__),patch.object(subprocess,"Popen",return_value=proc), \
                patch.object(ai_cli,"kill_tree",side_effect=lambda p:resume.set()) as kill, \
                ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(self.r,"/api/ai/run",dict(candidate_id=cid,request_id="ai-cancel-1"),status=409)
            try:
                self.assertTrue(started.wait(3))
                self.r("/api/jobs/ai-cancel-2/cancel",dict(kind="ai"),status=409)
                self.assertFalse(self.server.cli.cancel_job("wrong-session","ai-cancel-1"))
                self.r("/api/jobs/ai-cancel-1/cancel",dict(kind="ai"))
                kill.assert_called_once_with(proc)
                self.assertIn("已取消",job.result()["error"])
            finally:
                resume.set()
        self.assertFalse(self.r("/api/history?kind=ai")["history"])
        self.assertTrue(self.r("/api/ai/run",dict(candidate_id=cid))["degraded"])

    def test_category_latest_only_before_quote_claim_and_transport(self):
        self.provider()
        path="/api/category-trend"
        base=dict(site="US",category_id="88",source="sorftime")
        for inputs in ({"query_date":"bad"},{"query_start":None},{"queryDate":""},
                       {"query_start":"2026-01-01","filters":{"query_date":"2026-01-20"}},
                       {"filters":{"query_start":"2026-01-01","query_date":"2026-01-20"}},
                       {"filters":{"query_date":""}},{"filters":{"query_end":"2026-01-20"}}):
            for source in ("auto","sorftime"):
                result=self.r(path,{**base,"source":source,**inputs},status=400)
                self.assertIn("Top100",result["error"])
        for query in ("?query_date=", "?filters%5Bquery_start%5D=2026-01-01"):
            self.r(path+query,base,status=400)
        self.assertFalse(self.server.ledger.quotes)
        quote=self.confirm(path,**base)
        self.assertEqual(quote["max_credits"],10)
        self.r(path,dict(quote,filters={"query_date":"2026-01-01"}),status=400)
        self.assertFalse(self.sf.calls)
        self.sf.balance.assert_not_called()
        with closing(app.db()) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM paid_tasks").fetchone()[0],0)
        for tool in ("category_products","category_trend"):
            for field in ("query_date","query_start"):
                args={"node_id":"88",field:"2026-01-01"}
                with self.assertRaises(ValueError):
                    sf.build_args(tool,"US",args)
                with self.assertRaises(ValueError):
                    sf.Client("fixture","fixture").call_tool(tool,args,sf.PRICES[tool])
        self.assertEqual(self.r(path,quote)["actual_cost"],10)
        self.assertEqual([(name,cost) for name,args,cost in self.sf.calls],
                         [("category_trend",5),("category_products",5)])
        for name,args,cost in self.sf.calls:
            self.assertEqual(args,{"node_id":"88","amz_site":"US"})

    def test_voc_site_specific_quote_warnings_and_storage(self):
        self.provider()
        path="/api/voc/fetch"
        for site in ("IN","BR","SA"):
            args=dict(asin=A,site=site)
            q=self.r(path,args)
            self.assertEqual(q["estimated_cost_num"],2)
            self.assertEqual([line["label"] for line in q["breakdown"]],["product_reviews"])
            self.assertIn("Customers Say",q["warnings"][0])
            self.assertIn(site,q["warnings"][0])
            before=len(self.sf.calls)
            result=self.r(path,dict(args,confirm=True,request_id=str(uuid.uuid4()),
                                   confirm_token=q["confirm_token"],max_points=2))
            self.assertEqual(self.sf.calls[before:],[("product_reviews",dict(asin=A,page=1,amz_site=site),2)])
            self.assertIsNone(result["customers_say"])
            self.assertEqual(result["warnings"],q["warnings"])
            self.assertEqual((result["actual_cost"],result["inserted"],result["low_star_count"]),(2,1,1))
            self.assertEqual(self.r("/api/voc?site="+site+"&asin="+A)["total_reviews"],1)
        q=self.r(path,dict(asin=A,site="UK"))
        self.assertEqual(q["estimated_cost_num"],4)
        self.assertFalse(q.get("warnings"))

    def test_null_budgets_respect_other_limit(self):
        self.provider(xy=True)
        path="/api/sorftime/potential"
        for credits,points in ((None,10),(10,None),(None,None)):
            args=self.confirm(path)
            self.assertEqual(self.r(path,dict(args,max_credits=credits,max_points=points))["actual_cost"],5)
        calls=len(self.sf.calls)
        for credits,points in ((None,0),(0,None),(4,None),(None,4),(4,10),(10,4)):
            self.r(path,dict(self.confirm(path),max_credits=credits,max_points=points),status=400)
        self.assertEqual(len(self.sf.calls),calls)
        args=self.confirm("/api/search",source="xydc",limit=1)
        self.assertTrue(self.r("/api/search",dict(args,max_credits=None))["products"])

    def test_ai_snapshot_and_quotes_do_not_invalidate(self):
        self.provider(xy=True)
        self.r("/api/candidates",dict(asin=A,note="for review"))
        started,resume=threading.Event(),threading.Event()
        observed=[]
        original_db=app.db
        state=[self.server.revision]
        def revision(server):
            observed.append(("revision",app._mutations._is_owned()))
            return state[0]
        def database():
            conn=original_db()
            def trace(sql):
                for table in ("candidates","evidence","voc_reviews"):
                    if "FROM "+table+" " in sql:
                        observed.append((table,app._mutations._is_owned() and conn.in_transaction))
            conn.set_trace_callback(trace)
            return conn
        def wait(*args,**kwargs):
            self.assertFalse(app._mutations._is_owned())
            started.set()
            self.assertTrue(resume.wait(10))
            return "fresh"
        prop=property(revision,lambda server,value:state.__setitem__(0,value))
        with patch.object(type(self.server),"revision",prop,create=True),patch.object(app,"db",database), \
             patch.object(ai_cli,"locate",return_value=__file__),patch.object(self.server.cli,"_invoke",side_effect=wait), \
             ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.r,"/api/ai/run",dict(asin=A,include_voc=True))
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(observed[:4],[("revision",True),("candidates",True),
                                                ("evidence",True),("voc_reviews",True)])
                before=state[0]
                for source in ("xydc","sorftime"):
                    q=self.r("/api/search",dict(source=source,limit=1,confirm=False))
                    self.assertTrue(q["needs_confirmation"])
                self.assertEqual(state[0],before)
                self.assertFalse(future.done())
            finally:
                resume.set()
            self.assertEqual(future.result()["text"],"fresh")
            self.assertEqual(state[0],before+1)
        self.assertEqual(len(self.r("/api/history?kind=ai")["history"]),1)
        self.assertFalse(self.sf.calls or self.xy.calls)

    def test_cli_rejects_environment_from_requests(self):
        for route in ("/api/ai/cli/canary","/api/ai/run"):
            for data in (dict(env={"HTTP_PROXY":"ignored"}),dict(HTTPS_PROXY="ignored")):
                self.r(route,data,status=400)

    def test_ai_restore_race_and_history(self):
        cid=self.r("/api/candidates",dict(asin=A,note="untrusted"))["id"]
        path="/api/ai/run"
        args=dict(candidate_id=cid,question="review")
        started,resume=threading.Event(),threading.Event()
        def wait(*a,**kw):
            started.set()
            self.assertTrue(resume.wait(10))
            return "stale"
        with patch.object(ai_cli,"locate",return_value=__file__),patch.object(self.server.cli,"_invoke",side_effect=wait), \
                ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.r,path,args,status=409)
            try:
                self.assertTrue(started.wait(3))
                self.r(path,args,status=429)
                bak=self.r("/api/backup")
                token=self.r("/api/backup/import",dict(backup=bak))["restore_token"]
                self.r("/api/backup/import",dict(backup=bak,restore_token=token,confirm=True))
            finally:
                resume.set()
            self.assertIn("error",future.result())
        self.assertFalse(self.r("/api/history?kind=ai")["history"])
        with patch.object(ai_cli,"locate",return_value=__file__),patch.object(self.server.cli,"_invoke",return_value="ok key=PRIVATEVALUE"):
            answer=self.r(path,args)
            self.assertEqual(answer["render_mode"],"plain_text")
            self.assertNotIn("PRIVATEVALUE",answer["text"])
            self.assertNotIn("PRIVATEVALUE",self.r("/api/backup",raw=True).decode())
            self.assertEqual(len(self.r("/api/history?kind=ai")["history"]),1)

    def test_restore_legacy_paid_and_links(self):
        self.r("/api/sourcing",dict(asin=A,supplier="test"))
        original=self.r("/api/backup")
        self.assertEqual(len(original["data"]),21)
        for version in (2,3):
            bak=copy.deepcopy(original)
            for name in ("product_facts","usage_metrics"):
                self.assertEqual(bak["data"].pop(name),[])
                self.assertEqual(bak["manifest"].pop(name),0)
            bak["schema_version"]=version
            bak.pop("sha256")
            bak["data"]["paid_tasks"]=[dict(request_id=f"legacy-{version}",kind="query",params_hash="h",
                status="done",estimated_cost=3,actual_cost=3,result_json="{}",created_at=app.now())]
            bak["manifest"]["paid_tasks"]=1
            if version==2:
                for name,columns in app.backup.V3_FIELDS.items():
                    for row in bak["data"][name]:
                        for key in columns:
                            row.pop(key)
                row=bak["data"]["sourcing"][0]
                row["product_link"]="javascript:alert(1)"
                problem=self.r("/api/backup/import",dict(backup=bak),status=400)
                self.assertIn("sourcing 第 1 行 product_link",problem["error"])
            row=bak["data"]["sourcing"][0]
            row["product_link"]=f"detail.1688.com/offer/{40+version}.html"
            if version==3:
                bak["sha256"]=app.backup.digest(bak)
            ticket=self.r("/api/backup/import",dict(backup=bak))
            result=self.r("/api/backup/import",dict(backup=bak,confirm=True,restore_token=ticket["restore_token"]))
            self.assertTrue(ticket["warnings"] and result["warnings"])
            self.assertIn("product_link",str(ticket["warnings"]))
            self.assertEqual(self.r("/api/sourcing")["sourcing"][0]["product_link"],row["product_link"])
            new=self.r("/api/backup")
            self.assertEqual(new["schema_version"],5)
            self.r("/api/backup/import",dict(backup=new))
            tasks=new["data"]["paid_tasks"]
            self.assertTrue(any(t["request_id"]==f"legacy-{version}" for t in tasks))
            for task in tasks:
                self.assertEqual({k:task[k] for k in app.backup.V4_DEFAULTS},app.backup.V4_DEFAULTS)

    def test_desktop_hooks_and_timeout(self):
        with patch.dict(os.environ,{"LOCALAPPDATA":str(app.BASE),"WORKBENCH_DATA_DIR":""}), \
                patch.object(sys,"frozen",True,create=True),patch.object(sys,"_MEIPASS",str(app.BASE),create=True):
            self.assertEqual(app.paths(),(app.BASE,app.BASE/"AmazonResearchWorkbench"/"private-data"))
            os.environ["WORKBENCH_DATA_DIR"]=str(app.BASE/"mine")
            self.assertEqual(app.paths()[1],app.BASE/"mine")
        with closing(app.db()) as conn:
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0],5000)
        with patch.object(app.ThreadingHTTPServer,"__init__",offline.unbound), \
             patch.object(app.WorkbenchServer,"server_close") as close,patch.object(app.WorkbenchServer,"shutdown") as stop:
            previous=list(app.LOG.handlers)
            server,port=app.create_server(port=0)
            handler=server.log_handler
            self.assertIn(handler,app.LOG.handlers)
            self.assertEqual(Path(handler.baseFilename),app.BASE/"logs"/"workbench.log")
            app.LOG.info("isolated desktop log")
            self.assertIn("isolated desktop log",Path(handler.baseFilename).read_text(encoding="utf-8"))
            self.assertEqual(port,18766)
            self.assertTrue(server.daemon_threads)
            server.serving=True
            app.shutdown_server(server)
            self.assertTrue(server.data_lock.closed)
            self.assertEqual(app.LOG.handlers,previous)
            self.assertIsNone(handler.stream)
            close.assert_called_once()
            stop.assert_called_once()
        with self.assertRaises(ValueError):
            app.create_server(host="0.0.0.0")

if __name__=="__main__":
    import unittest
    unittest.main()
