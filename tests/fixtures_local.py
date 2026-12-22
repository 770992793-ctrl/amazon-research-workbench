"""Shared offline protocol fixtures. Also runnable against the hashed v3.0 source."""
import json
import re
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
import offline
import app

A = "B012345678"
B = "B087654321"


class FakeProvider:
    """Protocol fixture exercising argument routing and cost receipts, not a provider emulator."""
    def __init__(self):
        self.calls = []
        self.fail = None
        self.over = False
        self.unknown = False
        self.gate = None
        self.started = threading.Event()
        self.active_label = "本地测试"
        self.exhausted = set()

    def list_tools(self, refresh=False):
        return [{"name":"search_market_insight_categories","inputSchema":{"properties":{
            "country":{},"keyword":{},"limit":{}}}},{"name":"search_products","description":"筛选商品",
            "inputSchema":{"properties":{"price":{},"sales":{},"asin":{},"rating":{}}}},
            {"name":"get_account_credit_quota"}], {"label":self.active_label}

    def entries(self):
        return [{"label":self.active_label,"token":"mock-only","source":"test"}]

    def check_quota(self,entry):
        return {"remaining":250,"restricted":False,"raw":{"totalAvailable":250}}

    def call_tool(self,name,arguments,estimated_cost):
        if name == "search_market_insight_categories" and app.storage.SCHEMA_VERSION>=4:
            previous = (app.date.today().replace(day=1)-app.timedelta(days=1)).replace(day=1)
            assert arguments["cycleFilter"] == {"cycle":"monthly","startDate":previous.isoformat()}
            assert arguments["user_task"] and arguments["intent_summary"]
        self.calls.append((name,arguments,estimated_cost))
        self.started.set()
        if self.gate:
            self.gate.wait(6)
        if self.fail==name:
            raise app.MCPError("模拟服务中断")
        asins = arguments.get("asins") or [arguments.get("asin") or A]
        items = [{"asin":a,"parentAsin":a,"title":"Test item "+a,"price":25.5,
                  "brand":"Sample","stars":4.5,"ratings":250,"orders":580,
                  "size":{"package":"10 x 7 x 2 in"},"weight":{"package":"8 oz"},
                  "fbaFee":3.5,"referralFeeRatio":.15} for a in asins]
        data = {"entities":items}
        if name=="search_products":
            data = {"list":[{"primaryAsin":a,"title":"Test item "+a,"parentAsin":a,
                    "brand":"Sample","priceDistribution":{"value":25.5},"sales":{"value":580},
                    "stars":4.5,"ratings":250,"streetAge":100,"traffic":[{"trafficType":"organic","ratio":.7}]}
                    for a in [A,B]]}
        elif name=="search_market_insight_categories":
            data = {"list":[{"categoryId":"700","categoryName":{"original":"Storage"}}]}
        elif name=="get_asin_variations":
            data = {"parentAsin":A,"children":[A,B]}
        elif name=="get_asin_bsr":
            data = {"classificationRanks":[{"rank":100},{"rank":2000}]}
        elif name=="get_asin_info_trends":
            data = {"trends":[{"date":"2025-03-01","listPrice":30,"coupon":"save 10%"}]}
        elif name=="get_asin_traffic":
            data = ({"organic_ratio":.7} if len(asins)==1 else
                    {"entities":[dict(asin=a,organic_ratio=.7) for a in asins]})
        elif name=="get_asin_order_trends":
            data = {"trends":[{"month":"2025-04","orders":580}]}
        elif name=="get_asin_keywords":
            data = {"keywords":[{"keyword":"box","rank":7}]}
        elif name=="get_parent_asin_ad_overview":
            data = {"campaigns":5}
        payload = {"data":data}
        if not self.unknown:
            payload["cost_credits"] = estimated_cost + int(self.over)
        return {"structuredContent":payload},{"label":self.active_label}


class LocalInstance:
    def __enter__(self):
        offline.activate()
        self.temp = tempfile.TemporaryDirectory(prefix="工作台 临时 # ")
        base = Path(self.temp.name)
        self.patch = patch.multiple(app,BASE=base,DB_PATH=base/"test.sqlite3",
            CONFIG_PATH=base/"config.local.json", USER_DATA=base/".user_data",_pool=None,SERVER_CAP=500)
        self.patch.start()
        # Speed up only the disposable fixture's SQLite writes (never production storage.connect).
        original = app.db
        def seed():
            conn = original()
            conn.execute("PRAGMA synchronous=OFF")
            return conn
        self.fast_db = patch.object(app,"db",seed)
        self.fast_db.start()
        app.init_db()
        self.server = offline.make_server(app)
        self.port = self.server.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self.login()
        return self

    def __exit__(self,*args):
        if hasattr(self.server,"reconciler"):
            self.server.reconciler.close()
        self.fast_db.stop()
        self.patch.stop()
        self.temp.cleanup()

    def login(self):
        response, page = self.http("GET","/",{})
        self.cookie = response.getheader("Set-Cookie").split(";")[0]
        self.csrf = re.search(r'name="csrf-token" content="([^"]+)"',page.decode())[1]

    def http(self,method,path,headers,body=None):
        return offline.exchange(app,self.server,method,path,headers,body)

    def request(self,path,data=None,method=None,status=200,headers=None,raw=False):
        method = method or ("GET" if data is None else "POST")
        h = {"Origin":self.url,"Cookie":self.cookie,"Content-Type":"application/json",
             "X-CSRF-Token":self.csrf,**(headers or {})}
        body = json.dumps(data,ensure_ascii=False).encode() if data is not None else None
        response,blob = self.http(method,path,h,body)
        if response.status != status:
            raise AssertionError((method,path,response.status,status,blob.decode()[:500]))
        return blob if raw else json.loads(blob)




# Sanitized field-evidence shapes. Only synthetic child nodes, identities and content.
SF_SEARCH=dict(asin=A,parent_asin=B,price=25.52,list_price=0.0,coupon=0.0,
               monthly_sales_volume=275160,monthly_sales_amount=7022083.2,yearly_sales_volume=1494819,
               ratings=4.8,rating_count=44757,has_brand_store=True,online_date="2022-05-19",
               category=["Health & Household","hpc"],subcategory_rank=47,main_image="sample")
SF_DETAIL=dict(asin=A,star_rating=4.6,review_count=2000,price=20,platform_fee=3,weight_g=16552.0,
               package_size_cm=["57.40,47.24,26.54"],sub_category=[["Sample","fixture","5","20261222"]],
               is_fba=True,coupon=-15,monthly_sales_volume=-1,monthly_sales_amount="-9999")
SF_REVIEW=dict(variant_attribute="Size=70inch;Color=Beige",review_date="20260523",star_rating=3.0,
               title="Sample review",content="Assembly instructions were missing",variant_asin=B,
               is_vp=True,helpful=0)
SF_TREE=[dict(category_name="Electronics",node_id="electronics",
              children=[dict(category_name="Fixture child",node_id="999fixture")])]
