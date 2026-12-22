"""Pure helpers: explicit units, site currency, category aggregation and freshness."""
from datetime import datetime
import math
import re

from . import domain

CURRENCY = {"US":"USD","UK":"GBP","DE":"EUR","CA":"CAD","JP":"JPY","MX":"MXN",
            "AU":"AUD","FR":"EUR","ES":"EUR","IT":"EUR",
            "IN":"INR","AE":"AED","BR":"BRL","SA":"SAR"}
LENGTH = {"mm":.1,"毫米":.1,"cm":1,"厘米":1,"公分":1,"m":100,"米":100,
          "in":2.54,"inch":2.54,"inches":2.54,'"':2.54,"英寸":2.54,"ft":30.48,"英尺":30.48}
WEIGHT = {"g":.001,"gram":.001,"grams":.001,"克":.001,"kg":1,"千克":1,"公斤":1,
          "lb":.45359237,"lbs":.45359237,"磅":.45359237,"oz":.028349523125,"盎司":.028349523125}
for names, scale in ((("millimeter","millimeters"),.1), (("centimeter","centimeters"),1),
                     (("meter","meters"),100), (("foot","feet"),30.48)):
    LENGTH.update(dict.fromkeys(names,scale))
for name, unit in (("pound","lb"),("ounce","oz"),("kilogram","kg")):
    WEIGHT.update(dict.fromkeys((name,name+"s"),WEIGHT[unit]))


def _main_unit(text):
    return re.sub(r"\s*\([^()]*\)$", "", str(text or "").strip().lower())


_NUM = r"(\d{1,9}(?:\.\d{1,12})?|\.\d{1,12})"
_DIM = re.compile(_NUM+r"\s*("+"|".join(re.escape(k) for k in LENGTH)+r")?\.?")
_KG = re.compile(_NUM+r"\s*("+"|".join(WEIGHT)+r")\.?")


def parse_dimensions(text):
    """Only accept a complete triplet, in an explicit common unit or three labelled units."""
    raw = _main_unit(text)
    parts = re.split(r"\s*[x×*✕]\s*",raw)
    if len(parts) != 3:
        return None
    matches = [_DIM.fullmatch(v) for v in parts]
    if not all(matches):
        return None
    units = [m[2] for m in matches]
    if not units[-1] or (not all(units) and len(set(units)-{None})>1):
        return None
    dims = [round(float(m[1])*LENGTH[m[2] or units[-1]],10) for m in matches]
    return dims if min(dims)>0 else None


def parse_weight_kg(text):
    match = _KG.fullmatch(_main_unit(text))
    if not match or float(match[1])<=0:
        return None
    return round(float(match[1])*WEIGHT[match[2]],12)


def age_seconds(stamp):
    try:
        delta = (datetime.now()-datetime.strptime(stamp,"%Y-%m-%d %H:%M:%S")).total_seconds()
        return delta if delta >= 0 else math.inf
    except (ValueError, TypeError, OverflowError):
        return math.inf


def post_filter(products, f):
    kept, removed = post_filter_detailed(products, f)
    return kept, len(removed)


def post_filter_detailed(products, f):
    """A requested constraint needs actual evidence; unknown is not a match."""
    rules = [("price","price_min","price_max"), ("monthly_sales","sales_min","sales_max"),
             ("rating","rating_min",None), ("listing_days",None,"listing_days_max")]
    brands = {s.strip().casefold() for s in re.split(r"[,，;；\n]+",f.get("exclude_brands") or "") if s.strip()}
    excludes = {s.upper() for s in re.split(r"[,，;\s；]+",f.get("exclude_asins") or "") if s}
    tier = f.get("size_tier")
    max_cm = float(f.get("size_max_cm") or tier) if tier else None
    max_kg = float(f["size_max_kg"]) if f.get("size_max_kg") else None
    kept, seen, removed = [], set(), []
    fields = {"price":("price","售价"),"monthly_sales":("sales","月销"),
              "rating":("rating","评分"),"listing_days":("days","上架天数")}
    for p in products:
        reasons = []
        def reject(code,label):
            reasons.append(dict(code=code,label=label))
        if p["asin"] in excludes:
            reject("exclude_asin","已排除 ASIN")
        if str(p.get("brand") or "").strip().casefold() in brands:
            reject("exclude_brand","已排除品牌")
        for key, lo_key, hi_key in rules:
            val, lo, hi = p.get(key), f.get(lo_key), f.get(hi_key)
            code,label = fields[key]
            if lo in (None,"") and hi in (None,""):
                continue
            if val is None:
                reject(code+"_missing","缺少"+label)
            elif lo not in (None,"") and val<float(lo):
                reject(code+"_min",f"{label}低于 {lo}")
            elif hi not in (None,"") and val>float(hi):
                reject(code+"_max",f"{label}高于 {hi}")
        if f.get("traffic"):
            pct = p.get("organic_ratio")
            if pct is None:
                reject("traffic_missing","缺少自然流量占比")
            elif (pct>=50) != (f["traffic"]=="organic"):
                reject("traffic_mismatch","流量结构不符")
        if max_cm is not None:
            dims = parse_dimensions(p.get("dimensions"))
            if not dims:
                reject("size_missing","缺少有效尺寸")
            elif max(dims)>max_cm:
                reject("size_max",f"最长边超过 {max_cm:g} cm")
        if max_kg is not None:
            weight = parse_weight_kg(p.get("weight"))
            if weight is None:
                reject("weight_missing","缺少有效重量")
            elif weight>max_kg:
                reject("weight_max",f"重量超过 {max_kg:g} kg")
        family = p.get("parent_asin") or p["asin"]
        if family in seen:
            reject("parent_dedupe","已保留同父体商品")
        if reasons:
            removed.append(dict(product=p,reasons=reasons))
        else:
            seen.add(family)
            kept.append(p)
    return kept, removed


def aggregate_category(products, name, site="US"):
    brands = {}
    concentration = domain.concentration(products, "brand", "monthly_sales")
    for p in products:
        brand = str(p.get("brand") or "").strip()
        if brand.casefold() in ("","unknown","未知","n/a"):
            continue
        b = brands.setdefault(brand.casefold(),{"brand":brand,"count":0,"sales":None})
        b["count"] += 1
        if p.get("monthly_sales") is not None:
            b["sales"] = (b["sales"] or 0)+p["monthly_sales"]
    total = concentration["total"]
    brand_list = sorted(brands.values(),key=lambda x:-(x["sales"] if x["sales"] is not None else -1))
    for b in brand_list:
        b["share"] = round(b["sales"]/total*100,1) if total and b["sales"] is not None else None
    currency = CURRENCY[site]
    # Display bands are expressed in the marketplace's own currency, not converted USD.
    a,b,c = {"JP":(1500,3000,5000),"MX":(300,600,1000)}.get(site,(15,30,50))
    bands = [(f"< {a}",0,a),(f"{a} 至 < {b}",a,b),(f"{b} 至 < {c}",b,c),(f"≥ {c}",c,math.inf)]
    prices = [p["price"] for p in products if p.get("price") is not None]
    price_bands = [{"label":f"{label} {currency}", "count":sum(lo<=v<hi for v in prices)}
                   for label,lo,hi in bands]
    ages = [p["listing_days"] for p in products if p.get("listing_days") is not None]
    moms = [p["sales_mom"] for p in products if p.get("sales_mom") is not None]
    valid_sales = len(products)-concentration["missing_metric_count"]
    return {"category_name":name,"site":site,"sample_count":len(products),"brands":brand_list[:10],
            "price_bands":price_bands,"total_sales":total if valid_sales else None,
            "concentration":concentration,
            "coverage":{"price":len(prices),"sales":valid_sales,"age":len(ages),"momentum":len(moms)},
            "avg_price":round(sum(prices)/len(prices),2) if prices else None,
            "new_ratio":round(sum(v<=365 for v in ages)/len(ages)*100,1) if ages else None,
            "momentum":round(sum(moms)/len(moms)*100,1) if moms else None,
            "note":"只统计返回样本中有数据的商品；环比为商品环比的算术平均，不代表类目全量趋势。未知品牌不合并。"}

