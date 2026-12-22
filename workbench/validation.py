"""Shared boundary checks for the portable HTTP service (no external dependencies)."""
import json
import math
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

SITES = ("US", "UK", "DE", "CA", "JP", "FR", "IT", "ES", "AU", "MX", "IN", "AE", "BR", "SA")
ASIN = re.compile(r"[A-Z0-9]{10}")
DEMO = re.compile(r"B0DEMO[0-9]{4}")
MISSING = (None, "")


def site(value):
    s = str(value or "US").strip().upper()
    if s not in SITES:
        raise ValueError("请使用支持的站点代码")
    return s


def asin(value, optional=False):
    s = str(value or "").strip().upper()
    if not s and optional:
        return ""
    if not ASIN.fullmatch(s):
        raise ValueError("ASIN 应为 10 位字母或数字")
    return s


def text(value, label, limit=4096, required=False):
    if value is None:
        value = ""
    if isinstance(value, (list, dict, bool)):
        raise ValueError(label+" 应为文本")
    s = str(value).strip()
    if required and not s:
        raise ValueError(label+" 不能为空")
    if len(s)>limit:
        raise ValueError(f"{label} 超过 {limit} 个字符")
    return s


def rows(value, label, maximum, mappings=False, minimum=0):
    if not isinstance(value,list) or not minimum<=len(value)<=maximum:
        raise ValueError(f"{label} 需要 {minimum}–{maximum} 条列表数据")
    if mappings and not all(isinstance(x,dict) for x in value):
        raise ValueError(label+" 每条必须是对象")
    return value


def flag(value):
    if type(value) is bool: return value
    if type(value) is int and value in (0,1): return bool(value)
    if isinstance(value,str) and value.strip().lower() in ("true","1","false","0"):
        return value.strip().lower() in ("true","1")
    raise ValueError("布尔字段只接受 true / false 或 1 / 0")


def number(value, label, minimum=0, maximum=10**12, integer=False, required=False):
    if value in MISSING:
        if required: raise ValueError(label+" 不能为空")
        return None
    try:
        if isinstance(value,bool): raise ValueError
        n = float(value)
        if (not math.isfinite(n) or not minimum<=n<=maximum or
                (integer and not n.is_integer())):
            raise ValueError
    except (TypeError,ValueError,OverflowError):
        raise ValueError(f"{label} 需为 {minimum}–{maximum} 的"+("整数" if integer else "数字")) from None
    return int(n) if integer else n


def rowid(value):
    if type(value) not in (int,str) or not re.fullmatch(r"[1-9][0-9]{0,18}",str(value)) or int(value)>2**63-1:
        raise ValueError("无效记录编号")
    return int(value)


def link(value):
    s = text(value,"链接",2048)
    if not s: return ""
    try:
        u = urlsplit(s)
        if (u.scheme.lower() not in ("https","http") or not u.hostname or u.username is not None
                or any(x.isspace() or ord(x)<32 or x=="\\" for x in s)):
            raise ValueError
        _ = u.port
    except ValueError:
        raise ValueError("请输入有效的 http(s) 商品链接") from None
    return s


def strict_loads(raw):
    def no_constants(_):
        raise ValueError("不接受非有限数值")
    def pairs(items):
        out = {}
        for k,v in items:
            if k in out: raise ValueError("JSON 存在重复字段")
            out[k]=v
        return out
    try:
        value = json.loads(raw,parse_constant=no_constants,object_pairs_hook=pairs)
        validate_tree(value)
        return value
    except (RecursionError,UnicodeError,OverflowError,ValueError) as e:
        raise ValueError("JSON 格式、数值、字符或嵌套深度无效") from e


def validate_tree(v, depth=0):
    if depth>48: raise ValueError("嵌套层数过深")
    if isinstance(v,dict):
        for k,x in v.items():
            validate_tree(k,depth+1)
            validate_tree(x,depth+1)
    elif isinstance(v,list):
        for x in v: validate_tree(x,depth+1)
    elif isinstance(v,float) and not math.isfinite(v): raise ValueError("数值溢出")
    elif type(v) is int and v.bit_length()>1024: raise ValueError("整数过大")
    elif isinstance(v,str):
        if "\x00" in v: raise ValueError("不接受空字符")
        v.encode("utf-8")


def validate_search(f):
    if f.get("reviews_max") not in MISSING:
        f["reviews_max"]=number(f["reviews_max"],"评价数上限",0,10**9,True,True)
    if f.get("fulfillment") not in (None,"","FBA","FBM","OTHER"):
        raise ValueError("配送方式无效")
    terms=f.get("pushdown_exclude_terms")
    if terms is True:
        terms=f.get("exclude_terms")
    if isinstance(terms,str):
        terms=[s.strip() for s in re.split("[,，;；\\n]",terms) if s.strip()]
    if terms is not None and terms is not False:
        values=rows(terms,"明确排除词",30,minimum=1)
        if any(not isinstance(v,str) or not re.fullmatch(r"[\w]+(?:[ -][\w]+)*",v) or len(v)>64
               or re.search(r"(?i)\b(?:or|and|not)\b",v) for v in values):
            raise ValueError("仅限明确的排除词，请移除表达式、通配符及逻辑条件")
        f["pushdown_exclude_terms"]=list(dict.fromkeys(values))
    for k in ("price_min","price_max","sales_min","sales_max","rating_min","listing_days_max"):
        if f.get(k) not in MISSING:
            number(f[k],k,maximum=5 if k=="rating_min" else 10**12,
                   integer=k.startswith("sales") or k.startswith("listing"))
    if f.get("limit") not in MISSING:
        f["limit"]=number(f["limit"],"返回数量",1,100,True)
    if f.get("size_tier") not in (None,"","30","45","60","custom"):
        raise ValueError("尺寸选项无效")
    if f.get("size_tier")=="custom":
        number(f.get("size_max_cm"),"最长边",.01,100000,required=True)
        number(f.get("size_max_kg"),"重量",.001,100000)
    elif any(f.get(k) not in MISSING for k in ("size_max_cm","size_max_kg")):
        raise ValueError("自定义尺寸只能与自定义档同时使用")
    if f.get("traffic") not in (None,"","ads","organic"):
        raise ValueError("不支持的流量类型")
    for key in ("keyword","category_name","category_id","category_keyword","exclude_asins","exclude_brands"):
        if key in f: f[key] = text(f[key],key,8000)
    for v in re.split(r"[,，;\s；]+",f.get("exclude_asins","")):
        if v: asin(v)


def profit_calc(data):
    """All costs in one currency. Caps rounded down, not to nearest."""
    from decimal import ROUND_FLOOR, ROUND_HALF_UP
    reverse = data.get("target_margin_pct") not in MISSING
    extras = flag(data.get("include_extras",False)) if reverse else True

    def amount(k, default=None, percentage=False):
        v=data.get(k)
        if v in MISSING: v=default
        number(v,k,0,100 if percentage else 10**12,required=True)
        try: return Decimal(str(v))
        except InvalidOperation: raise ValueError("数值无效") from None

    def cents(n,cap=False):
        return float(n.quantize(Decimal(".01"),rounding=ROUND_FLOOR if cap else ROUND_HALF_UP))

    price=amount("price")
    if price<Decimal("0.01"): raise ValueError("售价至少为 0.01")
    commission=price*amount("commission_pct",percentage=True)/100
    packaging=amount("packaging",0)
    freight=amount("freight")
    fba=amount("fba")
    ad=amount("ads") if extras else Decimal(0)
    returns=amount("returns") if extras else Decimal(0)
    result={"price":cents(price),"commission":cents(commission)}
    if reverse:
        target=amount("target_margin_pct",percentage=True)
        def cap(margin):
            return price*(1-Decimal(margin)/100)-commission-fba-returns-ad
        total=cap(target)
        maximum=total-packaging-freight
        result.update(target_margin_pct=float(target),target_profit=cents(price*target/100),
                      cost_cap=cents(total,True),purchase_cap=cents(maximum,True),
                      feasible=maximum>=0,include_extras=extras,
                      sensitivity=[{"margin_pct":m,"cost_cap":cents(cap(m),True),
                                    "purchase_cap":cents(cap(m)-packaging-freight,True)}
                                   for m in (20,25,30,35,40)])
    else:
        fixed=amount("purchase")+packaging+freight+fba+returns+commission
        cvr=amount("cvr_pct",10,True)
        pre=price-fixed
        post=pre-ad
        result.update(fixed_cost=cents(fixed),contribution_before_ads=cents(pre),
                      contribution=cents(post),margin_pct=cents(post/price*100),
                      break_even_acos_pct=cents(pre/price*100,True) if pre>0 else None,
                      break_even_cpc=cents(pre*cvr/100,True) if pre>0 else None,
                      assumed_cvr_pct=float(cvr))
    return result
