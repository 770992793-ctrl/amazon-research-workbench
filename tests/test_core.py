"""Offline model, import, storage and browser-contract regression tests."""
import ast
import csv
import io
import json
from contextlib import closing
from html.parser import HTMLParser
import math
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import offline

if __name__ == "__main__":
    offline.activate()

def setUpModule():
    offline.activate()

import app
from workbench import domain as model, validation as val, http_guard as http
from workbench import import_hub as hub, ledger, market, security, storage, voc

ROOT=Path(__file__).resolve().parents[1]
EXAMPLES=ROOT/"examples"
A="B012345678"
B="B087654321"


class DecisionTests(TestCase):
    def setUp(self):
        self.item=dict(asin=A,asin_scope="child",rating_scope="child",price=20,monthly_sales=100,
            listing_days=183,reviews=100,restricted="false",is_electric="否",fba_fit=True,
            size_tier="large_standard",paid_keyword_share="50%")
        self.head=[dict(asin=f"B0NEW{i:05d}",brand="A",monthly_sales=100,reviews=50) for i in range(5)]
        self.gates={k:True for k in ("supply","economics","funds","compliance","ip")}

    def hard(self,**changes):
        return model.hard_filter({**self.item,**changes},head_group=self.head,
                                 market={"new_family_count":3})

    def test_popularity_unknown_and_zero(self):
        self.assertIsNone(app.score_product({"price":20}))
        self.assertEqual(app.score_product({"monthly_sales":0}),0)
        self.assertEqual(app.score_product({"listing_days":0}),10)

    def test_hard_filter_edges(self):
        self.assertEqual(self.hard()["status"],"Pass")
        for changes in (dict(price=19.99),dict(reviews=101),dict(monthly_sales=99),dict(reviews=-1),
                        dict(asin_scope="parent"),dict(listing_days=184),dict(lithium_battery="是"),
                        dict(paid_keyword_share="50.01%"),dict(restricted=True)):
            self.assertEqual(self.hard(**changes)["status"],"Fail",changes)
        for key in ("asin","price","rating_scope","listing_days","restricted","is_electric","paid_keyword_share"):
            self.assertEqual(self.hard(**{key:None})["status"],"Hold",key)

    def test_competitor_scope(self):
        self.head[1]["parent_asin"]=self.head[0]["asin"]
        self.assertEqual(self.hard()["head"]["family_count"],4)
        self.assertEqual(self.hard()["status"],"Hold")
        self.head[2]["reviews"]=-3
        self.assertIn("missing:head_rep_metrics",self.hard()["hold_reasons"])

    def test_family_totals(self):
        self.assertEqual(model.family_units(400,[130,170],True)["family_units_est"],300)
        self.assertEqual(model.family_units(400,[130,None],True)["observed_child_lower_bound"],130)
        self.assertTrue(model.family_units(30,[130,170],True)["conflict_review"])
        self.assertIsNone(model.family_units(-1,[-2],True)["family_units_est"])

    def test_template_strict(self):
        for key in ("精铺","低客单","品牌精品"):
            model.get_template(key)
        for overrides in (dict(price_min=300),dict(min_coverage=0),dict(weights={"all":1}),
                           dict(head_families=1),dict(head_families=4.5)):
            with self.assertRaises(ValueError):
                model.get_template("jingpu_fba",overrides)

    def test_uncertainty_and_gates(self):
        score=model.configurable_score({"a":75},{"a":80,"b":20})
        self.assertEqual([score[x] for x in ("coverage","score_preview","score_floor","score_ceiling")],[.8,75,60,80])
        self.assertEqual(model.decide(score,"Pass",self.gates)["decision"],"Hold")
        score=model.configurable_score({"all":90})
        self.assertEqual(model.decide(score,"Pass",self.gates)["decision"],"Go")
        self.assertEqual(model.decide(score,"Pass",{})["decision"],"Hold")
        self.assertEqual(model.decide(score,"Pass",{**self.gates,"ip":False})["decision"],"Kill")

    def test_metric_dimensions(self):
        result=model.score_from_metrics(dict(monthly_search_demand=5000,demand_yoy="25%",qualified_clusters=5))
        self.assertEqual(result["coverage"],.15)
        self.assertEqual(result["score_preview"],100)
        with self.assertRaises(ValueError):
            model.score_from_metrics({"packaging_score":3})

    def test_concentration(self):
        self.assertEqual(model.concentration([50,30,15,5])["cr3"]["point"],.95)
        items=[dict(brand="Box",monthly_sales=40,price=20),dict(brand="BOX",monthly_sales=30,price=25),
               dict(brand="",monthly_sales=30),dict(brand="Unknown",price=0)]
        r=market.aggregate_category(items,"Travel","UK")
        self.assertEqual((len(r["brands"]),r["coverage"]["sales"]),(1,3))
        self.assertEqual(r["concentration"]["cr3"]["lower"],.7)
        self.assertIsNone(r["concentration"]["cr3"]["point"])
        self.assertIsNone(r["new_ratio"])
        self.assertIn("GBP",r["price_bands"][0]["label"])
        self.assertIsNone(market.aggregate_category([{}],"x")["total_sales"])

    def test_seasonality(self):
        months=[(f"{year}-{month:02}",100 if month!=12 else 550) for year in [2024,2025] for month in range(1,13)]
        self.assertTrue(model.seasonality(months)["warning"])
        self.assertIsNone(model.seasonality(months[:12]*2)["seasonal_index"])
        self.assertEqual(model.seasonality(months[:23])["months_available"],23)

    def test_click_share_and_ad_cost(self):
        self.assertEqual(model.click_cr3(["0.5%","1%","10%"])["click_cr3"],.115)
        self.assertEqual(model.click_cr3([.8,.7,0])["status"],"quarantined")
        self.assertEqual(model.click_cr3([.1,0,None])["partial_lower_bound"],.1)
        self.assertEqual(model.implied_cpa("1","10%"),10)
        self.assertIsNone(model.implied_cpa("1",0))
        self.assertIsNone(model.paid_keyword_share(2,1))
        self.assertEqual(model.keyword_cluster_gate([dict(keyword="box",cpc=.1,monthly_demand=800)],1)["qualified_demand"],0)

    def test_cost_and_purchase_cap(self):
        body=dict(price="19.99",commission_pct=15,freight=1,ads=2,returns=.8,fba=3,purchase=5,cvr_pct=10)
        direct=val.profit_calc(body)
        self.assertEqual(direct["contribution"],5.19)
        self.assertEqual(direct["break_even_cpc"],.71)
        reverse=val.profit_calc({**body,"target_margin_pct":30,"include_extras":True})
        self.assertEqual(reverse["purchase_cap"],4.19)
        self.assertEqual(reverse["sensitivity"][2]["purchase_cap"],reverse["purchase_cap"])
        self.assertIsNone(val.profit_calc({**body,"price":"1"})["break_even_cpc"])
        for k,v in (("commission_pct",101),("freight",-1),("fba",""),("cvr_pct",-8)):
            with self.assertRaises(ValueError):
                val.profit_calc({**body,k:v})

    def test_full_profit_model(self):
        base=dict(item_price=20,referral_rate=.15,purchase_cost=5,freight=1,fba_fee=3,return_rate=0,
                  paid_order_cvr="10%",target_margin=.30,ad_mode="per_unit",ad_per_unit=2)
        r=model.profit_model(base)
        self.assertEqual((r["cm_pre_ads"],r["cm_after_ads"],r["purchase_cap"],r["cpc_cap"]),(8,6,5,.2))
        self.assertTrue(r["feasible"])
        self.assertFalse(model.profit_model({**base,"target_margin":.6})["feasible"])
        for k in ("return_rate","referral_rate","ad_per_unit","fba_fee"):
            r=model.profit_model({**base,k:None})
            self.assertEqual(r["status"],"Hold")
            self.assertIsNone(r["cm_after_ads"])
        for k,v in (("ad_mode","other"),("return_rate",101),("fba_fee",-1)):
            with self.assertRaises(ValueError):
                model.profit_model({**base,k:v})

    def test_weekly_cash(self):
        r=model.cashflow_from_flows([-100,-20,90,60,-40,25])
        self.assertEqual((r["funding_peak"],r["first_positive_week"],r["payback_week"]),(120,3,5))
        r=model.stress_cashflow([dict(payout=100,ads=10)],weeks=26)
        self.assertEqual((r["weeks"][0]["cashflow"],r["weeks"][2]["cashflow"]),(-12,77.6))
        self.assertTrue(model.simulate_cashflow(26,[{"supplier":55}])["right_censored"])
        with self.assertRaises(ValueError):model.stress_cashflow([dict(cashflow=10)])

    def test_unit_conversion(self):
        self.assertEqual(market.parse_dimensions("5 x 2 x 1 in"),[12.7,5.08,2.54])
        self.assertEqual(market.parse_dimensions("1 in × 10 cm × 10 mm"),[2.54,10,1])
        for v in ("10x2x3","10x2cm","bad",None,"-1×2×3cm"):
            self.assertIsNone(market.parse_dimensions(v))
        self.assertAlmostEqual(market.parse_weight_kg("8 oz"),.226796185)
        self.assertEqual(market.parse_weight_kg("500 克"),.5)
        self.assertIsNone(market.parse_weight_kg("3"))

    def test_normalize_market(self):
        raw={"data":{"list":[{"primaryAsin":A,"title":"Tray","parentAsin":B,
             "priceDistribution":{"value":25},"sales":{"value":150},
             "traffic":[{"trafficType":"organic","ratio":"1%"}],
             "referralFeeRatio":.15,"rating":6,"size":{"package":"12 × 3 × 1 in"},
             "hasMagnet":True},{"asin":"BAD"}]}}
        items=app.normalize_search_products(raw)
        self.assertEqual(len(items),1)
        item=items[0]
        self.assertEqual((item["price"],item["monthly_sales"],item["organic_ratio"],item["commission_pct"]),(25,150,1,15))
        self.assertEqual(item["has_magnet"],True)
        self.assertIsNone(item["rating"])
        self.assertIsNone(item["annual_sales"])
        self.assertEqual(market.post_filter(items,{"size_tier":"30"})[0],[])
        self.assertEqual(market.post_filter(items,{"listing_days_max":"180"})[0],[])
        self.assertEqual(len(market.post_filter([item,item],{"price_min":"25"})[0]),1)

    def test_age_in_future(self):
        self.assertTrue(math.isinf(market.age_seconds("2099-02-01 10:00:00")))
        self.assertTrue(math.isinf(market.age_seconds("not a timestamp")))


class ImportTests(TestCase):
    def test_jumbled_encoding_and_line_numbers(self):
        for encoding in ("utf-8-sig","gb18030","utf-16"):
            text="ASIN\t标题\t月销量\r\n\r\n"+A+"\t收纳\t0\r\n缺少\t错误\t1\r\n"
            r=hub.import_preview("data.csv",text.encode(encoding),site="US")
            self.assertEqual(r["rows"][0]["title"],"收纳")
            self.assertEqual(r["rows"][0]["monthly_units"],0)
            self.assertEqual(r["rejected"][0]["source_row"],4)
            self.assertEqual(r["rows"][0]["_source_row"],3)

    def test_empty_duplicate_columns_and_bad_csv(self):
        for blob in (b"asin,ASIN\nx,y",b"x,y\n1,2,3",b'asin,name\n1,"unfinished', b"x,\x00"):
            with self.assertRaises(ValueError):
                hub.parse_csv_bytes(blob)
        for filename in ("sample.xls","sample.xlsx"):
            with self.assertRaises(ValueError):
                hub.parse_file_bytes(filename,b"bad input")

    def test_xlsx_sheets_serials_and_fingerprint(self):
        blob=(EXAMPLES/"workbook.xlsx").read_bytes()
        front=hub.import_preview("example.xlsx",blob)
        self.assertEqual(len(front["sheet_names"]),4)
        self.assertEqual(front["valid_rows"],0)
        sample=hub.import_preview("example.xlsx",blob,sheet="商品")
        self.assertEqual(sample["valid_rows"],3)
        self.assertEqual(sample["rows"][0]["listed_date"],"2026-10-05")
        self.assertEqual(sample["rows"][0]["organic_ratio"],.01)
        kw=hub.import_preview("example.xlsx",blob,sheet="关键词")
        self.assertNotEqual(kw["fingerprint"],sample["fingerprint"])
        self.assertEqual(kw["dataset_kind"],"keyword")
        self.assertEqual(hub.import_preview("example.xlsx",blob,sheet="细分市场")["dataset_kind"],"poe")
        for serial,expected in [(59,"1900-02-28"),(60,None),(61,"1900-03-01")]:
            self.assertEqual(hub.excel_serial_to_iso(serial),expected)
        self.assertEqual(hub.excel_serial_to_iso(0,True),"1904-01-01")
        with self.assertRaises(ValueError):
            hub.import_preview("example.xlsx",blob,sheet="不存在")

    def test_xlsx_percent_style_and_malformed_cover(self):
        import zipfile
        b=io.BytesIO()
        main=hub._NS["m"]
        def tab(name, content):
            return '<'+name+' xmlns="'+main+'">'+content+'</'+name+'>'
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("xl/workbook.xml",tab("workbook",'<sheets xmlns:r="'+hub._NS["r"]+'"><sheet name="Intro" r:id="r1"/><sheet name="Products" r:id="r2"/></sheets>'))
            z.writestr("xl/_rels/workbook.xml.rels",'<Relationships><Relationship Id="r1" Target="worksheets/a.xml"/><Relationship Id="r2" Target="worksheets/b.xml"/></Relationships>')
            z.writestr("xl/styles.xml",tab("styleSheet",'<numFmts><numFmt numFmtId="175" formatCode="0.000%"/></numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="9"/><xf numFmtId="175"/></cellXfs>'))
            z.writestr("xl/worksheets/a.xml",tab("worksheet","<sheetData><row><c><v>Intro</v></c><c><v>Intro</v></c></row></sheetData>"))
            text='<sheetData><row><c><v>ASIN</v></c><c><v>自然流量占比 (%)</v></c></row>'
            for i,(style,value) in enumerate([(0,1),(1,.01),(2,.65),(2,1.2)]):
                text+=f'<row><c><v>B{i:09d}</v></c><c s="{style}"><v>{value}</v></c></row>'
            z.writestr("xl/worksheets/b.xml",tab("worksheet",text+"</sheetData>"))
        doc = b.getvalue()
        self.assertIn("重复",hub.import_preview("a.xlsx",doc)["sheet_warning"])
        result=hub.import_preview("a.xlsx",doc,sheet="Products")
        self.assertEqual([x.get("organic_ratio") for x in result["rows"]],[.01,.01,.65,None])
        self.assertEqual(result["warning_rows"],1)

    def test_export_units(self):
        r=hub.import_preview("e.csv",("ASIN,自然流量占比 (%),月销量环比 (%)\n"+A+",1,-12\n"+B+",0.5%,1%").encode())
        self.assertEqual([(v["organic_ratio"],v["sales_mom"]) for v in r["rows"]],[(.01,-.12),(.005,.01)])
        self.assertIsNone(hub.parse_number("1,2"))
        self.assertEqual(hub.parse_number("$1,234.00"),1234)
        self.assertIsNone(hub.parse_number("1e999"))

    def test_import_cross_site_and_unknown(self):
        r=hub.import_preview("d.csv",("ASIN,站点,评论数,价格,上架日期\n"+A+",UK,4,1,2025-01-01\n"+B+",US,-3,NaN,2025-02-30").encode(),site="US")
        self.assertEqual((r["valid_rows"],r["warning_rows"],r["rejected_rows"]),(1,1,1))
        self.assertNotIn("rating_count",r["rows"][0])
        self.assertNotIn("price",r["rows"][0])

    def test_examples_and_voc(self):
        for name,kind,count in (("products","product",3),("aba","keyword",2),("poe","poe",1),("reviews","reviews",3)):
            result=hub.import_preview(name+".csv",(EXAMPLES/(name+".csv")).read_bytes(),dataset_kind=kind)
            self.assertEqual(result["valid_rows"],count,name)
            self.assertEqual(result["warning_rows"],0,name)
        rows=voc.normalize_reviews(result["rows"])
        report=voc.analyze_voc(rows+rows)
        self.assertEqual(report["total_reviews"],3)
        self.assertEqual(report["low_star_count"],2)
        self.assertEqual(report["duplicate_count"],3)


class StorageAndContractTests(TestCase):
    def test_json_and_ids(self):
        for text in ('{"a":1,"a":2}',"1e999",'{"k":NaN}','"\\ud800"',"["*60+"0"+"]"*60):
            with self.assertRaises(ValueError):val.strict_loads(text)
        for value in (0,False,-1,"1.2",2**63,"+1"):
            with self.assertRaises(ValueError):val.rowid(value)
        for s in ("1","3",300):
            self.assertEqual(val.rowid(s),int(s))

    def test_text_and_csv(self):
        self.assertTrue(http.csv_safe_cell(" =note").startswith("'"))
        self.assertTrue(http.csv_safe_cell("\u200b＠商品").startswith("'"))
        self.assertEqual(http.csv_safe_cell(-3),-3)
        self.assertFalse(http.accepts_gzip("gzip;q=0, *;q=1"))
        self.assertFalse(http.accepts_gzip("gzip;q=not-a-number"))
        self.assertTrue(http.accepts_gzip("GZIP;q=0.3"))
        self.assertFalse(http.accepts_gzip("identity"))

    def test_cost_unknown(self):
        self.assertEqual(ledger.cost({"cost_credits":2,"list":[{"cost_credits":2}]}),2)
        self.assertEqual(ledger.cost([{"cost_credits":2},{"cost_credits":3}]),5)
        self.assertEqual(ledger.cost({"cost_credits":0}),0)
        for v in (-1,None,"inf",True):
            self.assertIsNone(ledger.cost({"cost_credits":v}))
        self.assertIsNone(ledger.cost({"NoChargeInfo":True}))

    def test_credentials_migration_failure_and_preservation(self):
        with TemporaryDirectory() as path:
            path=Path(path)
            cfg=path/"config.json"
            store=security.TokenStore(path/"test.json")
            secret="fixture-secret-only"
            security.atomic_write_json(cfg,dict(xydc_mcp_token=secret,other="keep"))
            with patch.object(security,"_dpapi_available",return_value=True),\
                 patch.object(security,"_dpapi_crypt",side_effect=OSError("simulated")):
                with self.assertRaises(security.SecurityError):store.migrate_from_config(cfg)
            self.assertEqual(json.loads(cfg.read_text())["xydc_mcp_token"],secret)
            store.migrate_from_config(cfg)
            self.assertEqual(json.loads(cfg.read_text()),{"other":"keep"})
            self.assertEqual(store.load_tokens()[0]["token"],secret)
            self.assertNotIn(secret,store.path.read_text(encoding="utf-8"))
            store.path.write_bytes(b"bad record")
            with self.assertRaises(security.SecurityError):store.clear()
            self.assertEqual(store.path.read_bytes(),b"bad record")

    def test_storage_migration_search_backup_and_integrity(self):
        with TemporaryDirectory(prefix="db test # ") as temp:
            db=Path(temp)/"db.sqlite"
            with closing(storage.connect(db)) as conn:
                storage.migrate(conn)
                storage.migrate(conn)
                with conn:
                    key=storage.put_json_payload(conn,{"large":"中文"*5000})
                    storage.index_document(conn,"product",1,"桌面收纳盒","ASIN "+A)
                self.assertEqual(storage.get_json_payload(conn,key)["large"],"中文"*5000)
                self.assertEqual(storage.search_documents(conn,"收纳")[0]["ref_id"],"1")
                self.assertEqual(storage.search_documents(conn,"%"),[])
                self.assertTrue(storage.backup_database(conn,Path(temp)/"copy.sqlite")["ok"])
                with conn:storage.delete_document(conn,"product",1)
                self.assertEqual(storage.search_documents(conn,"收纳"),[])
            with self.assertRaises(storage.StorageError):storage.backup_database(db,db)
            self.assertTrue(storage.verify_database(db)["ok"])

    def test_markup_and_python39(self):
        class Ids(HTMLParser):
            ids=[]
            def handle_starttag(self, tag, attrs):
                k=dict(attrs).get("id")
                if k:self.ids.append(k)
        index=Ids()
        index.feed((ROOT/"static/index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(index.ids),len(set(index.ids)))
        self.assertEqual(len([x for x in index.ids if x.startswith("page-") and x not in ("page-title","page-sub","page-size")]),13)
        for p in [ROOT/"app.py",ROOT/"doctor.py",*(ROOT/"workbench").glob("*.py")]:
            ast.parse(p.read_text(encoding="utf-8"),feature_version=(3,9))


class TransportTests(TestCase):
    def test_parse_response_and_events(self):
        client=app.MCPClient("http://127.0.0.1:9","no-service-credentials")
        receipt='{"jsonrpc":"2.0","id":7,"result":{"value":13}}'
        data=': monitor\n\ndata: {"method":"progress","params":{}}\n\ndata: '+receipt+"\n\n"
        class Reader(io.BytesIO):
            def readline(self,n):
                if self.tell()==len(self.getvalue()):raise AssertionError("do not wait for EOF")
                return super().readline(n)
        self.assertEqual(client._stream(Reader(data.encode()),7)["result"]["value"],13)
        self.assertEqual(client._parse(receipt,"application/json",7)["id"],7)
        self.assertIsNone(client._parse("","application/json",None))
        with self.assertRaises(app.MCPError):client._parse(receipt,"application/json",2)
        with self.assertRaises(app.MCPError):client._stream(io.BytesIO(b":closed\n\n"),7)

    def test_preflight_does_not_repeat_paid_calls(self):
        class MockClient:
            def __init__(self,remaining):
                self.remaining=remaining
                self.calls=[]
            def list_tools(self):
                return [{"name":"get_account_credit_quota"}]
            def call_tool(self,name,arguments):
                self.calls.append(name)
                if name=="get_account_credit_quota":
                    return {"structuredContent":{"data":{"totalAvailable":self.remaining}}}
                raise app.MCPError("simulated delivery ambiguity")
        clients={"one":MockClient(0),"two":MockClient(9),"three":MockClient(12)}
        pool=app.TokenPool(lambda:[dict(label=k,token=k) for k in clients],clients.get)
        with self.assertRaises(app.MCPError):
            pool.call_tool("sample",{},estimated_cost=3)
        self.assertEqual(clients["one"].calls,["get_account_credit_quota"])
        self.assertEqual(clients["two"].calls,["get_account_credit_quota","sample"])
        self.assertFalse(clients["three"].calls)
        self.assertEqual(app.parse_quota({"weekly":{"remaining":15},"monthly":{"remaining":11},"creditPacks":{"remaining":0}})["remaining"],11)
        self.assertTrue(app.parse_quota({"data":{"restrictions":["paused"]}})["restricted"])

    def test_tool_list_cursor_error_not_cached(self):
        client=app.MCPClient("http://127.0.0.1:9","no-service-credentials")
        client.initialized=True
        with patch.object(client,"_rpc",return_value={"tools":[{"name":"a"}],"nextCursor":"same"}):
            with self.assertRaises(app.MCPError):client.list_tools()
        self.assertIsNone(client._tools_cache)


if __name__=="__main__":
    import unittest
    unittest.main()
