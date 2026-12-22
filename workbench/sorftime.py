"""Stateless Sorftime MCP. Parameter definitions are the frozen vendor snapshot."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import time
import urllib.request
from urllib.parse import urlencode, quote, quote_plus
from . import security, validation as valid

ENDPOINT = "https://mcp.sorftime.com/amazon"
SCHEMAS = json.loads(Path(__file__).with_name("sorftime_core_schemas.json").read_text(encoding="utf-8-sig"))
SITE_KEYS = ("amz_site","site","keyword_support_site","amz_seller_site")
SORFTIME_PRICE_VERSION = "2026-12-22-v1"
# Server-side estimate snapshot, not an assertion about the supplier's final bill.
PRICES = {
    "common_usage_query":0, "category_tree":20, "product_search":5, "potential_product":5,
    "category_low_price_search":5, "category_low_price_products":5,
    "category_name_search":5, "category_trend":5, "category_products":5,
    "consumer_demand_search":2, "consumer_demand_market_search":5,
    "unmet_demand_search_from_name":5, "unmet_demand_return_reasons":5,
    "unmet_demand_review_insights":5, "product_detail":2, "product_content":1,
    "product_trend":1, "product_variations":1, "product_traffic_terms":1,
    "product_sp_ad_structure":2, "product_reviews":2, "product_customers_say":2,
    "patent_search_from_keyword":60, "patent_request":150, "patent_search_from_image":450,
}
EXCLUSIVE = {"/api/categories/tree/sync","/api/sorftime/potential","/api/sorftime/low-price","/api/sorftime/demand",
             "/api/voc/fetch","/api/compliance/patent-search"}
SHARED = {"/api/search","/api/category-search","/api/category-trend","/api/asin","/api/detail"}
PATENTS = {"keyword":"patent_search_from_keyword","detail":"patent_request","image":"patent_search_from_image"}
DEMAND = {"market":"consumer_demand_market_search","search":"consumer_demand_search",
          "unmet":"unmet_demand_search_from_name","returns":"unmet_demand_return_reasons",
          "insights":"unmet_demand_review_insights"}


class ServiceError(Exception):
    pass


def redact(text, key=""):
    if key:
        for token in (key,quote(key,safe=""),quote_plus(key)):
            text=text.replace(token,"[已隐藏]")
    return re.sub(r'(?i)(key\s*=)[^\s&"\x27<>]+',r'\1[已隐藏]',text)


def clean(value,key):
    if isinstance(value,dict):
        return {redact(k,key):clean(v,key) for k,v in value.items()}
    if isinstance(value,list):
        return [clean(x,key) for x in value]
    return redact(value,key) if isinstance(value,str) else value


def load(path):
    if not path.exists():
        return None
    try:
        data=valid.strict_loads(path.read_text(encoding="utf-8"))
        if set(data)!={"label","key"} or data["key"]["scheme"]!=security.SCHEME_DPAPI:
            raise ValueError
        key=security.unprotect_secret(data["key"])
        if not re.fullmatch(r"[!-~]+",key) or not data["label"] or key in data["label"]:
            raise ValueError
        return Client(data["label"],key)
    except Exception:
        raise security.SecurityError("Sorftime 凭据无法读取") from None


def configure(path, data):
    previous=load(path)
    action=data.get("action")
    label=valid.text(data.get("label"),"名称",80)
    if action in ("clear","delete"):
        if action=="delete" and (not previous or label!=previous.label):
            raise ValueError("未找到指定凭据")
        path.unlink(missing_ok=True)
        return
    if action!="add" or set(data)-{"action","provider","key","token","label"}:
        raise ValueError("只能配置 Sorftime 名称和密钥")
    key=valid.text(data.get("key") or data.get("token"),"密钥",4096,True)
    label=label or "Sorftime"
    if not re.fullmatch(r"[!-~]+",key) or key in label or redact(label)!=label:
        raise ValueError("请检查密钥或名称")
    if previous and previous.key!=key:
        raise ValueError("已有 Sorftime 凭据，请先删除再添加")
    protected=security.protect_secret(key)
    if protected["scheme"]!=security.SCHEME_DPAPI or security.unprotect_secret(protected)!=key:
        raise security.SecurityError("必须使用 Windows DPAPI")
    security.atomic_write_json(path,{"label":label,"key":protected})


def scalar(name, value, spec, low=False):
    kind=spec["type"]
    if kind=="array":
        return [scalar(name,x,spec["items"]) for x in valid.rows(value,name,100,minimum=1)]
    if kind=="string":
        if name in ("image","publication_no") and not isinstance(value,str):
            raise ValueError(name+" 应为文本")
        value=valid.text(value,name,6*1024**2 if name=="image" else 8192,True)
        if value=="Unknow" or ("enum" in spec and value not in spec["enum"]):
            raise ValueError(name+" 枚举无效")
        return value
    if kind=="boolean":
        return valid.flag(value)
    if type(value) is bool:
        raise ValueError(name+" 必须是数字")
    try:
        number=Decimal(str(value))
    except InvalidOperation:
        raise ValueError(name+" 数值无效") from None
    if not number.is_finite() or not 0<=number<=10**14:
        raise ValueError(name+" 超出范围")
    if low:
        if "_ratio_" in name and number>100:
            raise ValueError("占比应为 0–100 的整数")
        if name.startswith("average_star_"):
            if number>5:
                raise ValueError("星级超出范围")
            number*=10
        elif any(x in name for x in ("_sale_amount_","average_price_","average_weight_","average_volume_")):
            number*=100
    if kind=="integer" or low:
        if number!=number.to_integral_value():
            raise ValueError(name+" 精度或单位错误")
        return int(number)
    return float(number)


def require_latest_category(values):
    """This price covers only the latest Top 100, even on direct tool calls."""
    for key, value in values.items():
        field = re.sub("[^a-z]", "", str(key).lower())
        if field.endswith(("querystart", "querydate", "queryend", "querystartdt", "queryenddt")):
            raise ValueError("Sorftime 类目趋势仅支持最新 Top100 快照，不接受历史日期参数")
        if isinstance(value,dict):
            require_latest_category(value)


def supports_site(name, site):
    code = "GB" if site == "UK" else site
    return code != "Unknow" and code in SCHEMAS[name]["properties"]["site"]["enum"]


def build_args(name, site, values):
    if name in ("category_trend","category_products"):
        require_latest_category(values)
    spec=SCHEMAS[name]
    props=spec["properties"]
    code=str(site or "US").strip().upper()
    code="GB" if code=="UK" else code
    result={}
    for key,field in props.items():
        value=code if key in SITE_KEYS else values.get(key)
        if value is None or value==[] or (isinstance(value,str) and not value.strip()):
            continue
        result[key]=scalar(key,value,field,name=="category_low_price_search")
    # Two mandatory fields are only marked as required in the property description.
    required=set(spec["required"])
    if name=="category_trend":
        required.add("node_id")
    if name=="unmet_demand_review_insights":
        required.add("sentiment")
    if not required.issubset(result):
        raise ValueError(name+" 缺少必填参数")
    for k,v in result.items():
        if k.endswith("_min") and v>result.get(k[:-3]+"max",v):
            raise ValueError(k+" 区间错误")
        if k in ("page","page_index") and v<1:
            raise ValueError("页码从 1 开始")
        if k=="asin":
            result[k]=valid.asin(v)
            if valid.DEMO.fullmatch(result[k]):
                raise ValueError("不能使用演示 ASIN")
        if k in ("query_start","query_end","query_startdt","online_date_range_min","online_date_range_max",
                 "earliest_listing_date_start","earliest_listing_date_end",
                 "latest_listing_date_start","latest_listing_date_end"):
            if not re.fullmatch(r"\d{4}-\d\d-\d\d",v) or date.fromisoformat(v).isoformat()!=v:
                raise ValueError(k+" 需要有效日期 yyyy-MM-dd")
            if k.endswith("_start") and v>result.get(k[:-5]+"end",v):
                raise ValueError(k+" 日期区间错误")
        if name=="consumer_demand_market_search" and "_ratio_" in k and v>100:
            raise ValueError(k+" 占比应为 0–100")
    if name=="product_reviews" and not re.fullmatch(r"(?:[1-5]|10|11)(?:,(?:[1-5]|10|11))*",result.get("star","1")):
        raise ValueError("评论星级无效")
    if name.startswith(("consumer_demand","unmet_demand","category_low_price")) and code!="US":
        raise ValueError("低价与需求仅支持 US")
    for k,allowed in (("query_type",range(1,4)),("trend_index",range(41)),("sentiment",(1,2)),
                      ("class_type",range(1,5)),("query_mode",(1,2))):
        if k in result and result[k] not in allowed:
            raise ValueError(k+" 枚举无效")
    for k,limit in (("patent_type",4),("legal_status",6)):
        if any(not 1<=x<=limit for x in result.get(k,[])):
            raise ValueError(k+" 枚举无效")
    return result


def plan(path,d):
    site=d["site"]
    if set(d).intersection(("endpoint","base_url","url","mcp_url")):
        raise ValueError("禁止设置自定义服务地址")
    filters=d.get("filters",{})
    if not isinstance(filters,dict) or set(filters).intersection(SITE_KEYS):
        raise ValueError("筛选条件无效，站点应单独传入")
    values={**d,**filters}
    mode=d.get("mode")
    if path=="/api/categories/tree/sync":
        tools=["category_tree"]
        values={}
    elif path=="/api/search":
        tools=["product_search"]
        for old,new in (("price_min","price_range_min"),("price_max","price_range_max"),
                        ("sales_min","month_sale_volume_range_min"),("sales_max","month_sale_volume_range_max"),
                        ("rating_min","star_range_min"),("category_id","node_id"),("category_keyword","keyword")):
            if values.get(old) not in valid.MISSING and not values.get(new):
                values[new]=values[old]
        if d.get("listing_days_max") not in valid.MISSING:
            days=valid.number(d["listing_days_max"],"上架天数",0,365000,True)
            values["online_date_range_min"]=(date.today()-timedelta(days=days)).isoformat()
    elif path=="/api/category-search":
        tools=["category_name_search"]
        values["category_name"]=d.get("query") or values.get("category_name")
    elif path=="/api/category-trend":
        tools=["category_trend","category_products"]
        values["node_id"]=d.get("category_id") or values.get("node_id")
    elif path in ("/api/asin","/api/detail"):
        tools=["product_detail","product_variations","product_trend"]
        if path=="/api/asin":
            tools+=["product_content","product_traffic_terms"]
            # The SP endpoint supports a narrower set of sites than product_detail.
            if supports_site("product_sp_ad_structure",site):
                tools.append("product_sp_ad_structure")
    elif path=="/api/sorftime/potential":
        tools=["potential_product"]
        values.setdefault("search_name",d.get("keyword"))
    elif path=="/api/sorftime/low-price":
        tools=[{None:"category_low_price_search","search":"category_low_price_search",
                "products":"category_low_price_products"}.get(mode)]
    elif path=="/api/sorftime/demand":
        tools=[DEMAND.get(mode or "market")]
    elif path=="/api/voc/fetch":
        valid.asin(d.get("asin"))
        tools=["product_reviews"]
        if supports_site("product_customers_say",site):
            tools.append("product_customers_say")
        values.setdefault("page",1)
    elif path=="/api/compliance/patent-search":
        tools=[PATENTS.get(mode or "keyword")]
        if mode in ("detail","image"):
            if d.get("high_cost_ack") is not True:
                raise ValueError("高价专利查询必须单次人工授权 high_cost_ack=true")
            allowed={"mode","source","site","confirm","confirm_token","request_id","max_points","max_credits",
                     "high_cost_ack","filters","asin"} | set(SCHEMAS[tools[0]]["properties"])
            if set(d)-allowed:
                raise ValueError("禁止批量、监控与重试高价专利")
            if mode=="image":
                values.setdefault("query_mode",1)
            elif not re.fullmatch(r"[A-Za-z0-9./-]+",str(values.get("publication_no",""))):
                raise ValueError("仅允许一个专利公开号")
    else:
        raise ValueError("该功能不支持 Sorftime")
    if not all(tools) or set(filters)-set().union(*(SCHEMAS[t]["properties"] for t in tools)):
        raise ValueError("模式或筛选字段不受支持")
    if "asin" in d:
        values["asin"]=valid.asin(d["asin"])
    calls=[(t,build_args(t,site,values),PRICES[t]) for t in tools]
    if path=="/api/search":
        limit=valid.number(d.get("limit"),"返回数量",1,100,True) or 20
        if limit>20:
            tool,args,price=calls[0]
            # product_search has a fixed page size. Quote every page before dispatch.
            return [(tool,{**args,"page":args.get("page",1)+i},price) for i in range((limit+19)//20)]
    return calls


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def parse(response, request_id):
    remaining=12*1024**2
    def frames():
        nonlocal remaining
        if "text/event-stream" not in response.headers.get("Content-Type","").lower():
            raw=response.read(remaining+1)
            if len(raw)<=remaining:
                yield raw.decode("utf-8-sig")
            return
        until=time.monotonic()+60
        lines=[]
        while time.monotonic()<until:
            raw=response.readline(remaining+1)
            remaining-=len(raw)
            if remaining<0:
                break
            line=raw.decode("utf-8-sig").rstrip("\r\n")
            if line.startswith("data:"):
                lines.append(line[5:].lstrip())
            if not line and lines:
                yield "\n".join(lines)
                lines=[]
            if not raw:
                break
    for frame in frames():
        if frame=="[DONE]":
            continue
        packet=valid.strict_loads(frame)
        for msg in packet if isinstance(packet,list) else [packet]:
            if not isinstance(msg,dict) or type(msg.get("id"))!=type(request_id) or msg["id"]!=request_id:
                continue
            result=msg.get("result")
            if msg.get("error") or not isinstance(result,dict) or result.get("isError"):
                raise ServiceError("Sorftime 返回错误，请核对参数和余额")
            text=result["content"][0]["text"]
            try:
                obj=valid.strict_loads(text)
            except ValueError:
                obj={"text":text}
            if isinstance(obj,dict) and "data" in obj:
                return obj["data"],obj.get("doc")
            return obj,None
    raise ServiceError("Sorftime 未返回匹配结果")


class Client:
    def __init__(self,label,key):
        self.label,self.key=label,key
        self.docs={}

    def call_tool(self,name,arguments,estimated_cost=0):
        if name not in PRICES or estimated_cost!=PRICES[name]:
            raise ValueError("工具或报价不匹配")
        if name in ("category_trend","category_products"):
            require_latest_category(arguments)
        payload={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":arguments}}
        try:
            request=urllib.request.Request(ENDPOINT+"?"+urlencode({"key":self.key}),
                data=json.dumps(payload).encode(),headers={"Content-Type":"application/json",
                "Accept":"application/json, text/event-stream","MCP-Protocol-Version":"2025-03-26"})
            with urllib.request.build_opener(NoRedirect()).open(request,timeout=60) as response:
                data,doc=parse(response,1)
            self.docs[name]=clean(doc,self.key)
            return clean(data,self.key),{"label":self.label}
        except Exception:
            raise ServiceError("Sorftime 调用失败，请核对授权与账单，未自动重试") from None

    def balance(self):
        data,_=self.call_tool("common_usage_query",{})
        try:
            return valid.number(data["credit_left"],"可用点数",required=True)
        except (ValueError,KeyError,TypeError):
            raise ServiceError("Sorftime 未返回有效余额") from None


def first_image(node):
    if isinstance(node,dict):
        images=node.get("main_image")
        if isinstance(images,list):
            images=images[0] if images else ""
        if isinstance(images,str) and images:
            return images
        node=list(node.values())
    if isinstance(node,list):
        for item in node:
            found=first_image(item)
            if found:
                return found
    return ""


def clean_business(value):
    """Never retain reviewer profile metadata in evidence, caches or ledger responses."""
    if isinstance(value,list):
        return [clean_business(x) for x in value]
    if isinstance(value,dict):
        return {k:clean_business(v) for k,v in value.items()
                if not re.match(r"(?i)^(consumer(?!_demand)|reviewer|profile|user_?(name|id|url)|avatar|email|author)",k)}
    if value in (-1,-9999) or (isinstance(value,str) and re.fullmatch(r"-(1|9999)(\.0+)?",value.strip())):
        return None
    return value
