"""Pure business-domain logic for the Amazon selection workbench.

Zero IO, zero third-party deps. All inputs/outputs are plain dicts/lists so
app.py (or any caller) can JSON-serialise results directly.


Key invariants enforced here:
  * missing enabled field -> Hold (never silently passed, never zero-filled)
  * verified hard failure -> Fail/Kill, outranks Hold and any score
  * exclude_brands/exclude_asins are part of the decision cache key
  * child/parent/unknown scope is explicit; parent units never fill a child
  * scores carry coverage + [floor, ceiling]; preview is renormalised only
  * negative reverse purchase cap -> infeasible (never clamped to feasible)
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from statistics import median

__all__ = [
    "TEMPLATES", "get_template", "legacy_score", "hard_filter",
    "origin_filter_hash", "decision_filter_hash", "cache_key",
    "family_units", "normalize_up", "normalize_down",
    "configurable_score", "score_from_metrics", "decide",
    "concentration", "category_metrics", "price_bands", "DEFAULT_PRICE_BANDS",
    "seasonality", "cohort_survival",
    "supply_demand", "click_cr3", "sfr_improvement", "keyword_opportunity",
    "implied_cpa", "paid_keyword_share", "cpc_gate", "keyword_cluster_gate",
    "profit_model", "profit_scenarios", "cashflow_from_flows",
    "simulate_cashflow", "stress_cashflow",
]

# ---------------------------------------------------------------- templates
# Weights: demand / accessibility / ads / profit_funds / differentiation / supply
TEMPLATES = {
    "jingpu_fba": {
        "id": "jingpu_fba", "label": "精铺FBA", "version": 1,
        "price_min": 20.0, "price_max": 80.0,
        "rating_count_max": 100, "age_days_max": 183, "orders_30d_min": 100,
        "min_new_families": 3,
        "head_families": 5, "head_rating_max": 300, "head_orders_max": 1000,
        "paid_keyword_share_max": 0.50,
        "max_size_tier": "large_standard", "allow_electric": False,
        "max_weight_oz": None,
        "weights": {"demand": 15, "accessibility": 25, "ads": 20,
                    "profit_funds": 25, "differentiation": 5, "supply": 10},
        "margin_floor": 0.18, "payback_limit_days": 120, "min_coverage": 0.85,
    },
    "low_ticket": {
        "id": "low_ticket", "label": "低客单非标", "version": 1,
        "price_min": 7.0, "price_max": 15.0,
        "rating_count_max": 100, "age_days_max": 183, "orders_30d_min": 100,
        "min_new_families": 3,
        "head_families": 5, "head_rating_max": 300, "head_orders_max": 1000,
        "paid_keyword_share_max": 0.50,
        "max_size_tier": "large_standard", "allow_electric": False,
        "max_weight_oz": 8.0,          # <= 8 oz packaging (K10)
        "food_contact_high_risk": "hold",
        "weights": {"demand": 10, "accessibility": 20, "ads": 25,
                    "profit_funds": 30, "differentiation": 10, "supply": 5},
        "margin_floor": 0.15, "payback_limit_days": 90, "min_coverage": 0.85,
    },
    "brand_premium": {
        "id": "brand_premium", "label": "品牌精品", "version": 1,
        "price_min": 20.0, "price_max": 200.0,
        "rating_count_max": 500, "age_days_max": 365, "orders_30d_min": 50,
        "min_new_families": 1,
        # 精铺 head-wall thresholds are relaxed only under this template.
        "head_families": 5, "head_rating_max": 1000, "head_orders_max": 3000,
        "paid_keyword_share_max": 0.65,
        "max_size_tier": None, "allow_electric": True,
        "max_weight_oz": None,
        "weights": {"demand": 15, "accessibility": 10, "ads": 15,
                    "profit_funds": 25, "differentiation": 25, "supply": 10},
        "margin_floor": 0.20, "payback_limit_days": 180, "min_coverage": 0.85,
    },
}
_TEMPLATE_ALIASES = {"精铺": "jingpu_fba", "精铺fba": "jingpu_fba", "jingpu": "jingpu_fba",
                     "低客单": "low_ticket", "低客单非标": "low_ticket",
                     "品牌精品": "brand_premium", "brand": "brand_premium"}


def get_template(name_or_dict=None, overrides=None):
    """Resolve a template by id/alias/dict; overrides create a new version copy."""
    if isinstance(name_or_dict, dict):
        base = name_or_dict.get("id", "jingpu_fba")
        if not isinstance(base,str) or base not in TEMPLATES:
            raise ValueError("未知选品模板")
        tpl = {**TEMPLATES[base], **name_or_dict}
        if isinstance(tpl["weights"],dict): tpl["weights"] = dict(tpl["weights"])
    else:
        key = _TEMPLATE_ALIASES.get(str(name_or_dict or "jingpu_fba").strip().lower(),
                                    str(name_or_dict or "jingpu_fba").strip().lower())
        if key not in TEMPLATES:
            raise ValueError(f"unknown template: {name_or_dict!r}")
        tpl = {k: (dict(v) if isinstance(v, dict) else v) for k, v in TEMPLATES[key].items()}
    if overrides is not None and not isinstance(overrides,dict):
        raise ValueError("模板覆盖参数必须为对象")
    if overrides:
        if set(overrides)-set(tpl)-{"food_contact_high_risk"} or {"id","version","label"}&set(overrides):
            raise ValueError("模板覆盖参数含未知字段或不可编辑标识")
        tpl.update(overrides)
        tpl["version"] = int(tpl.get("version", 1)) + 1
    if tpl.get("id") not in TEMPLATES or not isinstance(tpl.get("weights"),dict):
        raise ValueError("无效选品模板")
    weights = tpl["weights"]
    if set(weights) != set(TEMPLATES["jingpu_fba"]["weights"]) or any(
            type(v) not in (int,float) or not 0 <= v <= 100 for v in weights.values()
    ) or not math.isclose(sum(weights.values()),100.0):
        raise ValueError("六项评分权重须为非负数且合计 100")
    for key in ("price_min","price_max","rating_count_max","age_days_max",
                "orders_30d_min","min_new_families","head_families","head_rating_max",
                "head_orders_max","paid_keyword_share_max","margin_floor",
                "payback_limit_days","min_coverage","max_weight_oz"):
        v=tpl[key]
        if key == "max_weight_oz" and v is None:
            continue
        if type(v) not in (int,float) or not 0 <= v <= 1e12:
            raise ValueError("模板参数无效："+key)
    if (tpl["price_min"]>tpl["price_max"] or not 0 < tpl["min_coverage"] <= 1
            or tpl["margin_floor"]>1 or tpl["paid_keyword_share_max"]>1
            or type(tpl["head_families"]) is not int or not 3<=tpl["head_families"]<=100
            or any(type(tpl[k]) is not int for k in ("rating_count_max","age_days_max","min_new_families",
                   "head_rating_max","orders_30d_min","head_orders_max","payback_limit_days"))
            or (tpl.get("max_weight_oz") is not None and tpl["max_weight_oz"]<=0)
            or tpl["payback_limit_days"]<=0 or type(tpl["allow_electric"]) is not bool
            or (tpl.get("max_size_tier") is not None and tpl["max_size_tier"] not in _SIZE_RANK)):
        raise ValueError("选品模板范围无效")
    return tpl


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        f = float(str(v).replace(",", "").replace("$", "").strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _share(value):
    """Explicit percent text is unambiguous even for 0.5% / 1%."""
    n = _num(value)
    if n is None:
        return None
    if str(value).strip().endswith("%") or abs(n)>1:
        return n/100.0
    return n


def _flag(value):
    t=str(value).strip().casefold()
    if t in ("true","1","yes","y","是","有","含"):
        return True
    if t in ("false","0","no","n","否","无","不含"):
        return False
    return None


def _get(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) is not None and d.get(k) != "":
            return d[k]
    return None


# ---------------------------------------------------------------- legacy score
def legacy_score(monthly_sales=None, stars=None, rating_count=None,
                 age_days=None, organic_share=None):
    """Old score_product, kept only as 历史热销分. Rewards old high-rating links.

    100 sales/4.3 stars/50 ratings/180d/60% organic -> 37.2
    3000 sales/4.7 stars/3200 ratings/800d/60% organic -> 83.0
    Missing values score 0 here (legacy behaviour, documented, not reused
    by the new gate). organic_share accepts 0-1 or 0-100.
    """
    sales = _num(monthly_sales) or 0.0
    star = _num(stars) or 0.0
    ratings = _num(rating_count) or 0.0
    age = _num(age_days)
    organic = max(0,min(1,_share(organic_share) or 0.0))
    freshness = 10.0 if (age is not None and age <= 365) else (
        5.0 if (age is not None and age <= 730) else 0.0)
    score = (min(35.0, sales / 60.0) + max(0.0, star - 3.5) * 20.0
             + min(15.0, ratings / 100.0) + organic * 15.0 + freshness)
    return round(min(100.0, score), 1)  # spec examples are 1-decimal: 37.2/83.0


# ---------------------------------------------------------------- cache keys
def _hash(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _norm_list(values):
    if isinstance(values,str):
        values=re.split(r"[,，;；]+",values)
    return sorted({str(v).strip().lower() for v in (values or []) if str(v).strip()})


def origin_filter_hash(site=None, window=None, node_id=None, query=None, page=None):
    """Source-fetch identity: same origin may be shared across exclude sets."""
    return _hash({"site": str(site or "").upper(), "window": window,
                  "node_id": node_id, "query": query, "page": page})


def decision_filter_hash(origin_hash=None, exclude_brands=None, exclude_asins=None,
                         template=None, rule_version=None, snapshot=None, **post_filter):
    """Decision identity. Exclusions MUST be in here (spec: 排除串缓存 bug)."""
    tpl = get_template(template) if template is not None else None
    return _hash({
        "origin": origin_hash,
        "exclude_brands": _norm_list(exclude_brands),
        "exclude_asins": [a.upper() for a in _norm_list(exclude_asins)],
        "template": tpl if tpl else None,
        "rule_version": rule_version if rule_version is not None
                        else (tpl["version"] if tpl else None),
        "snapshot": snapshot, "post_filter": post_filter,
    })


def cache_key(site=None, asin=None, origin_hash=None, exclude_brands=None,
              exclude_asins=None, template=None, **kw):
    """Full per-entity cache key; site+asin prevents cross-site collision."""
    return {
        "site": str(site or "").upper(), "asin": str(asin or "").upper(),
        "origin_filter_hash": origin_hash,
        "decision_filter_hash": decision_filter_hash(
            origin_hash, exclude_brands, exclude_asins, template, **kw),
    }


# ---------------------------------------------------------------- hard filter
_SIZE_RANK = {"small_standard": 1, "large_standard": 2, "small_oversize": 3,
              "medium_oversize": 4, "large_oversize": 5, "special_oversize": 6}


def _rule(results, rule_id, state, observed, required, reason):
    results.append({"rule_id": rule_id, "state": state, "observed_value": observed,
                    "required_range": required, "reason_code": reason})


def hard_filter(product, template="jingpu_fba", head_group=None, market=None,
                exclude_brands=None, exclude_asins=None,
                head_scope_exhaustive=False):
    """Pass/Hold/Fail for one target child ASIN.

    product keys (aliases accepted): asin, brand, price/paid_price,
    rating_count/reviews, age_days, orders_30d/monthly_orders/monthly_sales,
    asin_scope (child/parent/unknown), rating_scope, paid_keyword_share,
    package_weight_oz/weight_oz, size_tier, is_electric/has_battery,
    restricted, food_contact_risk ('high'...), fba_fit (bool).
    head_group: comparable direct competitors (family reps derived inside).
    market: optional dict with new_family_count.
    Missing enabled field -> Hold with reason missing:<field>.
    """
    tpl = get_template(template)
    p = product or {}
    results = []

    asin = str(_get(p, "asin") or "").upper()
    brand = str(_get(p, "brand") or "").strip()
    if not re.fullmatch(r"[A-Z0-9]{10}", asin):
        _rule(results,"asin","hold",asin,"10 letters or digits","missing:valid_asin")
    if asin and asin.casefold() in _norm_list(exclude_asins):
        _rule(results, "exclude_asin", "fail", asin, "not excluded", "EXCLUDED_ASIN")
    if brand and brand.lower() in _norm_list(exclude_brands):
        _rule(results, "exclude_brand", "fail", brand, "not excluded", "EXCLUDED_BRAND")

    scope = str(_get(p, "asin_scope", "scope") or "unknown").lower()
    if scope == "parent":
        _rule(results, "asin_scope", "fail", scope, "child", "FAIL_PARENT_SCOPE")
    elif scope != "child":
        _rule(results, "asin_scope", "hold", scope, "child", "missing:asin_scope")
    rating_scope = str(_get(p, "rating_scope") or "unknown").lower()
    if rating_scope != "child":
        _rule(results, "rating_scope", "hold", rating_scope, "child",
              "missing:rating_scope" if rating_scope == "unknown" else "RATING_FAMILY_SCOPE")

    price = _num(_get(p, "paid_price", "price", "effective_price"))
    if price is None:
        _rule(results, "price", "hold", None, [tpl["price_min"], tpl["price_max"]], "missing:price")
    elif price <= 0:
        _rule(results, "price", "fail", price, ">0", "FAIL_INVALID_PRICE")
    elif not (tpl["price_min"] <= price <= tpl["price_max"]):
        _rule(results, "price", "fail", price, [tpl["price_min"], tpl["price_max"]], "FAIL_PRICE_BAND")

    ratings = _num(_get(p, "rating_count", "reviews", "ratings"))
    if ratings is None:
        _rule(results, "rating_count", "hold", None, f"<={tpl['rating_count_max']}", "missing:rating_count")
    elif ratings < 0 or not ratings.is_integer() or ratings > tpl["rating_count_max"]:
        _rule(results, "rating_count", "fail", ratings, f"<={tpl['rating_count_max']}", "FAIL_RATING_COUNT")

    age = _num(_get(p, "age_days", "listing_age_days", "listing_days"))
    if age is None:
        _rule(results, "age_days", "hold", None, f"<={tpl['age_days_max']}", "missing:age_days")
    elif age < 0 or not age.is_integer() or age > tpl["age_days_max"]:
        _rule(results, "age_days", "fail", age, f"<={tpl['age_days_max']}", "FAIL_AGE")

    orders = _num(_get(p, "orders_30d", "monthly_orders", "monthly_sales", "units_30d"))
    if orders is None:
        _rule(results, "orders_30d", "hold", None, f">={tpl['orders_30d_min']}", "missing:orders_30d")
    elif orders < tpl["orders_30d_min"]:
        _rule(results, "orders_30d", "fail", orders, f">={tpl['orders_30d_min']}", "FAIL_ORDERS")

    # market-level: at least N distinct new families (colours != families)
    if tpl["min_new_families"]>0:
        nf = _num(_get(market, "new_family_count", "distinct_new_families"))
        if nf is None:
            _rule(results, "new_families", "hold", None, f">={tpl['min_new_families']}", "missing:new_family_count")
        elif not nf.is_integer() or nf < tpl["min_new_families"]:
            _rule(results, "new_families", "fail", nf, f">={tpl['min_new_families']}", "FAIL_NEW_FAMILIES")

    # head wall: one rep (max orders) per family, top head_families families
    head_info = None
    if head_group is None:
        _rule(results, "head_wall", "hold", None, "head group required", "missing:head_group")
    else:
        fams = {}
        for row in head_group:
            fam = str(_get(row, "parent_asin", "family_id", "asin") or "").strip().upper()
            if not fam:
                _rule(results,"head_wall","hold",None,"family id required","missing:family_id")
                continue
            o = _num(_get(row, "orders_30d", "monthly_orders", "monthly_sales"))
            if o is None: o = -1
            if fam not in fams or o > fams[fam][0]:
                fams[fam] = (o, row)
        reps = [r for _, r in sorted(fams.values(), key=lambda t: -t[0])[:tpl["head_families"]]]
        head_info = {"family_count": len(fams), "rep_count": len(reps)}
        if len(fams) < 3:
            _rule(results, "head_wall", "hold", len(fams), ">=3 families", "missing:head_families")
        elif len(fams) < tpl["head_families"] and not head_scope_exhaustive:
            _rule(results, "head_wall", "hold", len(fams),
                  f"{tpl['head_families']} families or exhaustive scope", "missing:head_scope")
        for rep in reps:
            rr = _num(_get(rep, "rating_count", "reviews"))
            ro = _num(_get(rep, "orders_30d", "monthly_orders", "monthly_sales"))
            if rr is None or ro is None or rr<0 or ro<0 or not rr.is_integer():
                _rule(results, "head_wall", "hold", _get(rep, "asin"),
                      "rep rating+orders known", "missing:head_rep_metrics")
                continue
            if rr > tpl["head_rating_max"]:
                _rule(results, "head_wall", "fail", rr, f"<={tpl['head_rating_max']}", "FAIL_HEAD_RATING")
            if ro > tpl["head_orders_max"]:
                _rule(results, "head_wall", "fail", ro, f"<={tpl['head_orders_max']}", "FAIL_HEAD_ORDERS")

    share = _share(_get(p,"paid_keyword_share"))
    if share is None:
        _rule(results, "paid_keyword_share", "hold", None,
              f"<={tpl['paid_keyword_share_max']}", "missing:paid_keyword_share")
    elif share < 0 or share > tpl["paid_keyword_share_max"]:
        _rule(results, "paid_keyword_share", "fail", share,
              f"<={tpl['paid_keyword_share_max']}", "FAIL_PAID_KEYWORD_SHARE")

    if tpl.get("max_weight_oz") is not None:
        w = _num(_get(p, "package_weight_oz", "weight_oz"))
        if w is None:
            g = _num(_get(p, "package_weight_g", "weight_g"))
            w = g / 28.349523125 if g is not None else None
        if w is None:
            _rule(results, "package_weight", "hold", None, f"<={tpl['max_weight_oz']}oz",
                  "missing:package_weight_oz")
        elif w <= 0 or w > tpl["max_weight_oz"]:
            _rule(results, "package_weight", "fail", round(w, 3),
                  f"<={tpl['max_weight_oz']}oz", "FAIL_PACKAGE_WEIGHT")

    if tpl.get("max_size_tier"):
        tier = _get(p, "size_tier")
        if tier is None:
            _rule(results, "size_tier", "hold", None, f"<={tpl['max_size_tier']}", "missing:size_tier")
        elif _SIZE_RANK.get(str(tier).lower().replace(" ", "_"), 99) > _SIZE_RANK[tpl["max_size_tier"]]:
            _rule(results, "size_tier", "fail", tier, f"<={tpl['max_size_tier']}", "FAIL_SIZE_TIER")

    power = [_flag(p.get(k)) for k in ("is_electric","has_battery","electric","lithium_battery","batteries_required")]
    electric = True if True in power else _flag(_get(p,"is_electric","electric"))
    if not tpl.get("allow_electric", True):
        if electric is None:
            _rule(results, "electric", "hold", None, "not electric", "missing:is_electric")
        elif electric:
            _rule(results, "electric", "fail", True, "not electric", "FAIL_ELECTRIC")
    restricted = _flag(_get(p, "restricted", "is_restricted"))
    if restricted is None:
        _rule(results, "restricted", "hold", None, "verified not restricted", "missing:restricted")
    elif restricted:
        _rule(results, "restricted", "fail", True, "not restricted", "FAIL_RESTRICTED")
    if tpl.get("food_contact_high_risk") == "hold" and \
            str(_get(p, "food_contact_risk") or "").lower() == "high":
        _rule(results, "food_contact", "hold", "high", "pause for review", "HOLD_FOOD_CONTACT_RISK")
    fba_fit = _flag(_get(p, "fba_fit"))
    if fba_fit is None:
        _rule(results,"fba_fit","hold",None,"FBA fit verified","missing:fba_fit")
    elif fba_fit is False:
        _rule(results, "fba_fit", "fail", False, "FBA fit", "FAIL_FBA_FIT")

    fails = [r for r in results if r["state"] == "fail"]
    holds = [r for r in results if r["state"] == "hold"]
    status = "Fail" if fails else ("Hold" if holds else "Pass")
    return {"status": status, "template": tpl["id"], "template_version": tpl["version"],
            "asin": asin or None, "rule_results": results,
            "reasons": [r["reason_code"] for r in results],
            "fail_reasons": [r["reason_code"] for r in fails],
            "hold_reasons": [r["reason_code"] for r in holds],
            "head": head_info}


def family_units(parent_units=None, child_units=None, children_complete=False):
    """Parent/child units without double counting.

    Complete child enumeration -> sum(children). Partial -> observed lower
    bound + coverage unknown. Parent value is never allocated to a child.
    """
    kids = [_num(c) for c in (child_units or [])]
    known = [c for c in kids if c is not None and c>=0]
    parent = _num(parent_units)
    if parent is not None and parent<0: parent=None
    if children_complete and known and len(known) == len(kids):
        total = sum(known)
        conflict = bool(parent is not None and max(parent,total) > 0
                        and abs(parent - total) / max(parent, total) > 0.30)
        return {"family_units_est": total, "basis": "sum_complete_children",
                "parent_units_est": parent, "coverage": 1.0,
                "conflict_review": conflict}
    if known:
        return {"family_units_est": None, "observed_child_lower_bound": sum(known),
                "basis": "partial_children_lower_bound", "parent_units_est": parent,
                "coverage": None, "conflict_review": False}
    return {"family_units_est": parent, "basis": "parent_direct" if parent is not None else "unknown",
            "parent_units_est": parent, "coverage": None, "conflict_review": False}


# ---------------------------------------------------------------- scoring
def normalize_up(x, lo, hi):
    if x is None or hi <= lo:
        return None
    return max(0.0, min(1.0, (float(x) - lo) / (hi - lo)))


def normalize_down(x, lo, hi):
    up = normalize_up(x, lo, hi)
    return None if up is None else 1.0 - up


def configurable_score(components, weights=None, template=None):
    """components: {dimension: score0-100|None} or leaf list
    [{name, weight, score|None}] with weights summing to 1.
    Returns preview/floor/ceiling/coverage. Missing is never zero in preview,
    but floor assumes 0 and ceiling assumes 100 for the missing weight.
    Example: coverage .80, known weighted sum 60 -> preview 75, [60, 80].
    """
    if isinstance(components, dict):
        w = weights or (get_template(template)["weights"] if template else
                        {k: 1 for k in components})
        if any(_num(v) is None or _num(v)<0 for v in w.values()):
            raise ValueError("评分权重必须为非负数字")
        total_w = sum(_num(v) for v in w.values()) or 1.0
        leaves = [{"name": k, "weight": _num(v)/total_w, "score": components.get(k)}
                  for k, v in w.items()]
    else:
        leaves = [{"name": c.get("name"), "weight": float(c.get("weight", 0)),
                   "score": c.get("score")} for c in components]
        if any(not math.isfinite(l["weight"]) or l["weight"]<0 for l in leaves):
            raise ValueError("评分权重无效")
        tw = sum(l["weight"] for l in leaves)
        if tw > 0 and abs(tw - 1.0) > 1e-9:
            for l in leaves:
                l["weight"] /= tw
    known = [l for l in leaves if _num(l["score"]) is not None]
    coverage = sum(l["weight"] for l in known)
    floor = sum(l["weight"] * max(0.0, min(100.0, _num(l["score"]))) for l in known)
    ceiling = floor + 100.0 * (1.0 - coverage)
    return {"score_preview": round(floor / coverage, 4) if coverage > 0 else None,
            "score_floor": round(floor, 4), "score_ceiling": round(ceiling, 4),
            "coverage": round(coverage, 4),
            "missing": [l["name"] for l in leaves if _num(l["score"]) is None],
            "leaves": leaves}


def _dim(leaves):
    """Dimension score from (weight, value0-1|None) leaves; None if all missing.
    Partial dimension renormalises inside the dimension but reports coverage
    via score_from_metrics leaf flattening, so prefer that path."""
    known = [(w, v) for w, v in leaves if v is not None]
    if not known:
        return None
    return 100.0 * sum(w * v for w, v in known) / sum(w for w, _ in known)


def score_from_metrics(metrics, template="jingpu_fba"):
    """Spec §5 dimension formulas flattened to leaves (missing stays missing).

    metrics keys: monthly_search_demand, demand_yoy, qualified_clusters,
    brand_cr3, low_rating_sales_share, survival_90d, cpc_ratio (cpc/cap),
    qualified_demand_share_q, head_paid_share_median, margin_after_launch,
    funding_peak, cash_budget, payback_days, differentiation_score (0-100),
    lead_time_ratio, moq_cost_ratio, packaging_score (0/0.5/1).
    Ratios accept 0-1 (larger magnitudes or explicitly marked % are percentage points).
    """
    tpl = get_template(template)
    m = metrics or {}

    def share(key):
        v = _share(m.get(key))
        if v is not None and key not in ("demand_yoy","margin_after_launch") and not 0<=v<=1:
            return None
        return v

    margin_line = tpl["margin_floor"]
    payback_line = tpl["payback_limit_days"]
    peak, budget = _num(m.get("funding_peak")), _num(m.get("cash_budget"))
    for k in ("funding_peak","cash_budget","monthly_search_demand","qualified_clusters",
              "payback_days","lead_time_ratio","moq_cost_ratio","cpc_ratio","packaging_score"):
        v=_num(m.get(k))
        if v is not None and (v<0 or (k=="packaging_score" and v>1)):
            raise ValueError("指标范围无效："+k)
    headroom = (1 - peak / budget) if (peak is not None and budget) else None
    diff = _num(m.get("differentiation_score"))
    dims = {
        "demand": [(.55, normalize_up(_num(m.get("monthly_search_demand")), 500, 5000)),
                   (.25, normalize_up(share("demand_yoy"), -0.20, 0.20)),
                   (.20, normalize_up(_num(m.get("qualified_clusters")), 1, 4))],
        "accessibility": [(.40, normalize_down(share("brand_cr3"), .30, .70)),
                          (.25, normalize_up(share("low_rating_sales_share"), .05, .25)),
                          (.35, normalize_up(share("survival_90d"), .20, .60))],
        "ads": [(.45, normalize_down(_num(m.get("cpc_ratio")), .6, 1.2)),
                (.35, normalize_up(share("qualified_demand_share_q"), .40, .85)),
                (.20, normalize_down(share("head_paid_share_median"), .25, .65))],
        "profit_funds": [(.45, normalize_up(share("margin_after_launch"),
                                            margin_line, margin_line + .15)),
                         (.35, normalize_up(headroom, 0, .5)),
                         (.20, normalize_down(_num(m.get("payback_days")),
                                              payback_line / 2, payback_line))],
        "differentiation": [(1.0, None if diff is None else max(0, min(100, diff)) / 100)],
        "supply": [(.40, normalize_down(_num(m.get("lead_time_ratio")), .5, 1.3)),
                   (.35, normalize_down(_num(m.get("moq_cost_ratio")), .15, .70)),
                   (.25, _num(m.get("packaging_score")))],
    }
    leaves, dim_scores = [], {}
    for dim, parts in dims.items():
        dim_w = tpl["weights"][dim] / 100.0
        dim_scores[dim] = _dim(parts)
        for i, (w, v) in enumerate(parts):
            leaves.append({"name": f"{dim}.{i}", "weight": dim_w * w,
                           "score": None if v is None else 100.0 * v})
    out = configurable_score(leaves)
    out["dimensions"] = {k: (None if v is None else round(v, 4))
                         for k, v in dim_scores.items()}
    out["template"] = tpl["id"]
    return out


def decide(score=None, hard_status=None, gates=None, template="jingpu_fba",
           fixable=False, kill_reasons=None, hold_reasons=None):
    """Go/Fix/Hold/Kill in spec order. gates: {name: True/False/None}
    e.g. economics, compliance, funds, supply, ip. None = unverified -> Hold,
    False on a redline gate -> Kill. Score alone can never produce Go.
    """
    tpl = get_template(template)
    gates = gates or {}
    kills = list(kill_reasons or [])
    holds = list(hold_reasons or [])
    if hard_status == "Fail":
        kills.append("FAIL_HARD_FILTER")
    elif hard_status == "Hold":
        holds.append("HOLD_HARD_FILTER")
    elif hard_status != "Pass":
        holds.append("missing:hard_filter")
    required_gates = dict.fromkeys(("economics","compliance","funds","supply","ip"))
    for name, ok in {**required_gates, **gates}.items():
        if ok is False:
            kills.append(f"FAIL_GATE:{name}")
        elif ok is not True:
            holds.append(f"missing:gate:{name}")
    if kills:
        return {"decision": "Kill", "reasons": kills + holds}
    if score is None:
        return {"decision": "Hold", "reasons": holds + ["missing:score"]}
    floor, ceiling = score.get("score_floor"), score.get("score_ceiling")
    coverage = score.get("coverage") or 0
    if coverage < tpl["min_coverage"]:
        holds.append(f"coverage<{tpl['min_coverage']}")
    if floor is not None and ceiling is not None and floor < 75 <= ceiling:
        holds.append("score_interval_crosses_go_threshold")
    if holds:
        return {"decision": "Hold", "reasons": holds}
    if floor is not None and floor >= 75:
        return {"decision": "Go", "reasons": ["floor>=75", "all_gates_pass"]}
    if ceiling is not None and ceiling < 60 and not fixable:
        return {"decision": "Kill", "reasons": ["ceiling<60", "no_verified_fix"]}
    return {"decision": "Fix", "reasons": ["floor<75", "fixable_gap"]}


# ---------------------------------------------------------------- category
def concentration(rows, entity_key="brand", metric_key="units"):
    """CR3/CR10 with unknown-attribution interval.

    Unknown entity weight is never merged into one fake entity:
    interval = [top_known/T, min(1,(top_known+U)/T)].
    Brand units [50,30,15,5] -> CR3 .95, CR10 1.0.
    """
    totals, unknown, valid_total, missing_metric = {}, 0.0, 0.0, 0
    for row in rows or []:
        if isinstance(row, (int, float)):
            entity, metric = None, _num(row)
            # bare numbers = known distinct entities
            entity = f"__entity_{len(totals)}"
        else:
            entity = _get(row, entity_key)
            metric = _num(_get(row, metric_key, "units", "sales", "orders_30d", "monthly_sales"))
        if metric is None or metric < 0:
            missing_metric += 1
            continue
        valid_total += metric
        if entity is None or str(entity).strip().casefold() in ("", "unknown", "未知", "n/a"):
            unknown += metric
        else:
            name=str(entity).strip().casefold()
            totals[name] = totals.get(name, 0.0) + metric
    ranked = sorted(totals.values(), reverse=True)

    def cr(k):
        top = sum(ranked[:k])
        if valid_total <= 0:
            return {"point": None, "lower": None, "upper": None, "k_available": len(ranked)}
        return {"point": round(top / valid_total, 6) if unknown == 0 else None,
                "lower": round(top / valid_total, 6),
                "upper": round(min(1.0, (top + unknown) / valid_total), 6),
                "k_available": min(k, len(ranked))}

    return {"cr3": cr(3), "cr10": cr(10), "entity_count": len(totals),
            "total": valid_total, "unknown_weight": unknown,
            "unknown_share": round(unknown / valid_total, 6) if valid_total else None,
            "missing_metric_count": missing_metric,
            "top_entities": sorted(totals.items(), key=lambda t: -t[1])[:10]}


# label, lo, hi, lo_inclusive, hi_inclusive  ($15 falls only in [12,15])
DEFAULT_PRICE_BANDS = [("<7", None, 7, False, False), ("[7,10)", 7, 10, True, False),
                       ("[10,12)", 10, 12, True, False), ("[12,15]", 12, 15, True, True),
                       ("(15,20)", 15, 20, False, False), ("[20,30)", 20, 30, True, False),
                       ("[30,50)", 30, 50, True, False), (">=50", 50, None, True, False)]


def price_bands(rows, bands=None):
    bands = bands or DEFAULT_PRICE_BANDS
    out = [{"label": b[0], "asin_count": 0, "units": 0.0, "gmv": 0.0,
            "new_count": 0, "low_rating_units": 0.0} for b in bands]
    missing_price = missing_units = 0
    total_units = total_gmv = 0.0
    for row in rows or []:
        price = _num(_get(row, "paid_price", "price"))
        units = _num(_get(row, "units", "orders_30d", "monthly_sales"))
        if price is None:
            missing_price += 1
            continue
        if units is None:
            missing_units += 1
            units = 0.0
        for band, slot in zip(bands, out):
            _, lo, hi, lo_inc, hi_inc = band
            if lo is not None and (price < lo or (price == lo and not lo_inc)):
                continue
            if hi is not None and (price > hi or (price == hi and not hi_inc)):
                continue
            slot["asin_count"] += 1
            slot["units"] += units
            slot["gmv"] += price * units
            age = _num(_get(row, "age_days","listing_days"))
            if age is not None and 0<=age <= 183:
                slot["new_count"] += 1
            ratings = _num(_get(row, "rating_count", "reviews"))
            if ratings is not None and ratings <= 100:
                slot["low_rating_units"] += units
            total_units += units
            total_gmv += price * units
            break
    n = sum(s["asin_count"] for s in out)
    for s in out:
        s["asin_share"] = round(s["asin_count"] / n, 6) if n else None
        s["units_share"] = round(s["units"] / total_units, 6) if total_units else None
        s["gmv_share"] = round(s["gmv"] / total_gmv, 6) if total_gmv else None
    return {"bands": out, "missing_price_count": missing_price,
            "missing_units_count": missing_units, "total_units": total_units,
            "total_gmv": round(total_gmv, 2)}


def category_metrics(rows):
    """Listing/brand/seller concentration + fulfilment + price bands."""
    rows = list(rows or [])
    def share(pred, metric="units"):
        num = den = 0.0
        for r in rows:
            u = _num(_get(r, metric, "orders_30d", "monthly_sales"))
            if u is None or u<0:
                continue
            flag=pred(r)
            if flag is None: continue
            den += u
            if flag:
                num += u
        return round(num / den, 6) if den else None

    return {
        "sample_size": len(rows),
        "listing": concentration(rows, "asin"),
        "brand": concentration(rows, "brand"),
        "seller": concentration(rows, "seller"),
        "seller_basis": "current_buy_box_proxy",
        "amazon_units_share": share(lambda r: _flag(_get(r, "is_amazon", "amazon_self"))),
        "fba_units_share": share(lambda r: None if not _get(r,"fulfillment") else str(_get(r, "fulfillment")).upper() == "FBA"),
        "fbm_units_share": share(lambda r: None if not _get(r,"fulfillment") else str(_get(r, "fulfillment")).upper() == "FBM"),
        "low_rating_units_share": share(
            lambda r: None if _num(_get(r,"rating_count","reviews")) is None else _num(_get(r,"rating_count","reviews")) <= 100),
        "price_bands": price_bands(rows),
        "note": "sample description only; not a market point estimate if coverage <80% or n<30",
    }


def seasonality(monthly):
    """24+ complete months -> seasonal index per calendar month.

    monthly: [{month:'YYYY-MM', value}] or [(month, value)].
    SI_m = median over years of value/year_month_avg, renormalised to mean 1.
    Warning if peak/trough >= 2 or peak-3-month share >= 45%.
    """
    pts = []
    for item in monthly or []:
        if isinstance(item, dict):
            month, value = item.get("month"), _num(_get(item, "value", "units", "search_volume"))
        else:
            month, value = item[0], _num(item[1])
        if re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])",str(month)) and value is not None and value >=0:
            pts.append((str(month), value))
    by_year = {}
    for month, value in pts:
        by_year.setdefault(month[:4], {})[int(month[5:7])] = value
    complete = {y: ms for y, ms in by_year.items() if len(ms) == 12}
    if len(complete) < 2:
        return {"status": "unknown", "reason": "need >=24 complete months",
                "months_available": sum(map(len,by_year.values())), "seasonal_index": None}
    ratios = {m: [] for m in range(1, 13)}
    for ms in complete.values():
        avg = sum(ms.values()) / 12.0
        if avg <= 0:
            return {"status": "unknown", "reason": "year average is zero",
                    "seasonal_index": None}
        for m, v in ms.items():
            ratios[m].append(v / avg)
    if any(len(v) < 1 for v in ratios.values()):
        return {"status": "unknown", "reason": "missing calendar month", "seasonal_index": None}
    si = {m: median(v) for m, v in ratios.items()}
    mean_si = sum(si.values()) / 12.0
    if mean_si<=0:
        return {"status":"unknown","reason":"no stable seasonal baseline","seasonal_index":None}
    si = {m: round(v / mean_si, 6) for m, v in si.items()}
    peak, trough = max(si.values()), min(si.values())
    peak3_share = sum(sorted(si.values(), reverse=True)[:3]) / sum(si.values())
    return {"status": "ok", "seasonal_index": si,
            "peak_trough_ratio": round(peak / trough, 6) if trough > 0 else None,
            "peak3_share": round(peak3_share, 6),
            "warning": bool((trough == 0 or peak / trough >= 2) or peak3_share >= 0.45),
            "years_used": sorted(complete)}


def cohort_survival(matured=None, alive=None, failed=None, unknown=None,
                    records=None, endpoint_units=None):
    """90/180d cohort survival. M=20,A=10,F=6,U=4 -> point .625,
    bounds [.50,.70], coverage .80. Cross-section alone cannot call this."""
    if records is not None:
        alive = sum(1 for r in records if str(_get(r, "status") or r).lower() in ("alive", "survived", "active"))
        failed = sum(1 for r in records if str(_get(r, "status") or r).lower() in ("failed", "dead", "delisted"))
        matured = len(records)
        unknown = matured - alive - failed
    m = int(matured or 0)
    a, f = int(alive or 0), int(failed or 0)
    u = int(unknown) if unknown is not None else m - a - f
    if m <= 0 or min(a,f,u)<0 or a+f+u!=m:
        return {"status": "unknown", "reason": "no matured cohort"}
    units = [_num(x) for x in (endpoint_units or [])]
    known_units = [x for x in units if x is not None]
    return {"status": "ok", "matured": m, "alive": a, "failed": f, "unknown": u,
            "point_estimate": round(a / (a + f), 6) if (a + f) else None,
            "lower_bound": round(a / m, 6), "upper_bound": round((a + u) / m, 6),
            "coverage": round((a + f) / m, 6),
            "usable_for_scoring": bool(m >= 20 and (a + f) / m >= 0.80),
            "endpoint_avg_units": round(sum(known_units) / len(known_units), 4)
                                  if known_units else None,
            "endpoint_units_n": len(known_units)}


# ---------------------------------------------------------------- keywords
def supply_demand(demand=None, competing_families=None, observed_families=None,
                  exhaustive=False):
    d = _num(demand)
    if d is None or d<0:
        return {"status": "unknown", "reason": "missing:demand", "ds_ratio": None}
    comp = _num(competing_families)
    if comp is None or comp<0:
        obs = _num(observed_families)
        if obs and obs>0:
            return {"status": "sample_upper_bound", "ds_ratio": None,
                    "sample_ds": round(d / obs, 4),
                    "note": "Top-N observed only; not comparable to full supply"}
        return {"status": "unknown", "reason": "missing:competing_families", "ds_ratio": None}
    if comp == 0:
        return {"status": "NO_COMPETITOR_OBSERVED" if exhaustive else "unknown",
                "ds_ratio": None, "note": "check purchasable intent; no infinite score"}
    return {"status": "ok", "ds_ratio": round(d / comp, 4), "demand": d,
            "competing_families": comp}


def click_cr3(shares):
    """ABA Top-3 click shares. Missing slot -> unknown/partial lower bound.
    Explicit 0 counts as zero. Sum >100% -> quarantined."""
    vals = [_share(s) for s in (shares or [])][:3]
    if any(v is not None and not 0<=v<=1 for v in vals) or sum(v for v in vals if v is not None)>1+1e-9:
        return {"status":"quarantined","click_cr3":None,"reason":"invalid shares"}
    if len(vals) < 3 or any(v is None for v in vals[:3]):
        known = [v for v in vals if v is not None]
        return {"status": "unknown", "click_cr3": None,
                "partial_lower_bound": round(sum(known), 6) if known else None}
    total = sum(vals[:3])
    return {"status": "ok", "click_cr3": round(total, 6)}


def sfr_improvement(old_rank=None, current_rank=None):
    old, cur = _num(old_rank), _num(current_rank)
    if not old or not cur or old <= 0 or cur <= 0:
        return {"status": "unknown", "sfr_improvement": None}
    return {"status": "ok", "sfr_improvement": round(math.log(old / cur), 6)}


def implied_cpa(recommended_cpc=None, keyword_click_cvr=None):
    cpc, cvr = _num(recommended_cpc), _share(keyword_click_cvr)
    if cpc is None or cpc < 0 or not cvr or not 0<cvr<=1:
        return None
    return round(cpc / cvr, 6)


def paid_keyword_share(paid_relevant=None, total_relevant=None):
    paid, total = _num(paid_relevant), _num(total_relevant)
    if paid is None or not total or not 0<=paid<=total:
        return None
    return round(paid / total, 6)


def keyword_opportunity(ds_ratio=None, ds_p10=None, ds_p90=None, click_cr3_value=None,
                        sfr_imp=None, relevance=None, cpc=None, cpc_cap=None,
                        comparable_count=0):
    """Opportunity score; missing dims -> interval+coverage, <20 comparables
    means the D/S percentile dimension is unpublished (missing)."""
    ds_term = None
    if ds_ratio is not None and ds_p10 is not None and ds_p90 is not None \
            and comparable_count >= 20 and ds_p90 > ds_p10:
        ds_term = normalize_up(math.log1p(ds_ratio),
                               math.log1p(ds_p10), math.log1p(ds_p90))
    cpc_ratio = (_num(cpc) / _num(cpc_cap)) if (_num(cpc) is not None and _num(cpc_cap)) else None
    leaves = [
        {"name": "ds_percentile", "weight": .30,
         "score": None if ds_term is None else 100 * ds_term},
        {"name": "click_cr3", "weight": .25,
         "score": None if click_cr3_value is None
                  else 100 * normalize_down(click_cr3_value, .30, .80)},
        {"name": "sfr_improvement", "weight": .15,
         "score": None if sfr_imp is None
                  else 100 * normalize_up(sfr_imp, -.3, .3)},
        {"name": "relevance", "weight": .20,
         "score": None if relevance is None else 100 * float(relevance)},
        {"name": "cpc_vs_cap", "weight": .10,
         "score": None if cpc_ratio is None
                  else 100 * normalize_down(cpc_ratio, .6, 1.2)},
    ]
    return configurable_score(leaves)


def cpc_gate(cpc=None, max_cpc=None, relevance=None):
    """K10 replay: $1 hard line. 1.40-1.46 and 1.12 fail; relevant
    0.72/0.90 long-tail pass; cheap but irrelevant never counts."""
    c, cap = _num(cpc), _num(max_cpc)
    if c is None or cap is None or c<0 or cap<0:
        return {"status": "Hold", "reason": "missing:cpc_or_cap"}
    if relevance is not None and _num(relevance) != 1:
        return {"status": "Fail", "reason": "FAIL_RELEVANCE",
                "note": "irrelevant cheap keyword does not count"}
    if c > cap:
        return {"status": "Fail", "reason": "FAIL_CPC", "cpc": c, "max_cpc": cap}
    return {"status": "Pass", "reason": "cpc_within_cap", "cpc": c, "max_cpc": cap}


def keyword_cluster_gate(keywords, max_cpc=None, min_monthly_demand=500,
                         min_clusters=2):
    """keywords: [{keyword,cpc,relevance,monthly_demand,cluster}].
    Only relevance==1 and CPC<=cap demand counts toward q / demand gate."""
    total_known = qualified = 0.0
    clusters, results, seen = set(), [], set()
    for kw in keywords or []:
        normalized = " ".join(str(kw.get("keyword") or "").strip().casefold().split())
        if not normalized or normalized in seen: continue
        seen.add(normalized)
        demand = max(0,_num(_get(kw, "monthly_demand", "demand")) or 0.0)
        total_known += demand
        gate = cpc_gate(_get(kw, "cpc", "recommended_cpc"), max_cpc,
                        _get(kw, "relevance"))
        if _get(kw,"relevance") is None:
            gate={"status":"Hold","reason":"missing:relevance"}
        results.append({"keyword": _get(kw, "keyword"), **gate})
        if gate["status"] == "Pass" and demand>0 and _get(kw,"keyword") is not None:
            qualified += demand
            clusters.add(" ".join(str(_get(kw,"cluster","root") or normalized).casefold().split()) or normalized)
    q = round(qualified / total_known, 6) if total_known else None
    ok = qualified >= min_monthly_demand and len(clusters) >= min_clusters
    return {"status": "Pass" if ok else "Hold", "qualified_demand": qualified,
            "known_demand": total_known, "q": q,
            "qualified_clusters": len(clusters), "keyword_results": results,
            "reason": "demand_gate_met" if ok else "qualified demand/clusters below gate"}


# ---------------------------------------------------------------- profit
def _referral_fee(base, rate=None, minimum=None, segments=None):
    """segments: [(upper_bound_or_None, rate), ...] applied marginally."""
    if segments:
        fee, prev = 0.0, 0.0
        for upper, seg_rate in segments:
            top = base if upper is None else min(base, float(upper))
            if top > prev:
                fee += (top - prev) * float(seg_rate)
            prev = top
            if upper is not None and base <= float(upper):
                break
    else:
        fee = base * float(rate or 0)
    return max(fee, float(minimum or 0))


def profit_model(inp):
    """Full per-shipped-unit model (spec §4.2).

    Required-ish inputs (missing economics -> Hold reasons, not zeros, except
    explicitly optional fee lines defaulting 0 only when key present as 0):
      item_price, seller_funded_discount, shipping_receipt, referral_rate /
      referral_segments, referral_min, referral_base,
      purchase_cost, packaging_qc, freight, duties, inbound (landed parts)
      or landed_cost directly, fba_fee, storage, promo_fee, other_cost,
      return_rate, avg_refund (default paid price), return_service,
      handling_disposal, fee_credit, resale_recovery (per returned unit),
      ad_mode: 'tacos'|'cpc'|'budget'|'none', tacos, sales_basis_per_unit,
      cpc, planned_paid_clicks, shipped_units, ad_budget_total,
      non_ad_launch_amort_per_unit (or launch_non_ad_total/horizon_units),
      upo, paid_order_cvr, target_margin.
    Spec example -> CM_pre 2.28, CM_after_launch 1.18, CPC cap 0.073.
    """
    i = dict(inp or {})
    holds = []

    def req(key, *aliases):
        v = _num(_get(i, key, *aliases))
        if v is None:
            holds.append(f"missing:{key}")
        return v

    def opt(key, default=0.0):
        v = _num(i.get(key))
        return default if v is None else v

    for key in ("seller_funded_discount","shipping_receipt","referral_base","referral_min",
                "landed_cost","purchase_cost","packaging_qc","freight","duties","inbound",
                "fba_fee","storage","promo_fee","other_cost","avg_refund","other_discounts",
                "return_service","handling_disposal","fee_credit","resale_recovery","cpc",
                "planned_paid_clicks","ad_budget_total","ad_per_unit","launch_non_ad_total",
                "non_ad_launch_amort_per_unit","shipped_units","horizon_units","upo","sales_basis_per_unit"):
        if i.get(key) not in (None,""):
            value=_num(i[key])
            if value is None or not 0<=value<=1e12 or (key in ("upo","horizon_units") and not value):
                raise ValueError("成本或数量无效："+key)
    for key in ("referral_rate","return_rate","tacos","paid_order_cvr","cvr","target_margin"):
        if i.get(key) not in (None,""):
            value=_share(i[key])
            if value is None or not 0<=value<=1:
                raise ValueError("比例超出有效范围："+key)
            i[key]=value
    if not i.get("referral_segments") and _num(i.get("referral_rate")) is None:
        holds.append("missing:referral_rate")
    if i.get("referral_segments"):
        segs=i["referral_segments"]
        prev=0
        if not isinstance(segs,list):
            raise ValueError("佣金分段应为列表")
        for n,seg in enumerate(segs):
            if not isinstance(seg,(list,tuple)) or len(seg)!=2:
                raise ValueError("佣金分段需提供上限和费率")
            upper,rate=seg
            if (upper is None)!=(n==len(segs)-1) or (upper is not None and (_num(upper) is None or _num(upper)<=prev)) or _num(rate) is None or not 0<=_num(rate)<=1:
                raise ValueError("佣金分段上限须递增、以 null 封顶，费率为 0–1")
            prev=_num(upper)
    item_price = req("item_price", "price")
    if item_price is not None and item_price <= 0:
        holds.append("invalid:item_price<=0")
    paid = None
    if item_price is not None:
        paid = item_price - opt("seller_funded_discount") + opt("shipping_receipt")
        if paid<=0: holds.append("invalid:paid_price")
    referral = None
    if paid is not None and "missing:referral_rate" not in holds:
        base = _num(i.get("referral_base"))
        referral = _referral_fee(paid if base is None else base,
                                 i.get("referral_rate"), i.get("referral_min"),
                                 i.get("referral_segments"))
    landed_parts = ["purchase_cost", "packaging_qc", "freight", "duties", "inbound"]
    if _num(i.get("landed_cost")) is not None:
        landed = _num(i.get("landed_cost"))
        purchase = _num(i.get("purchase_cost"))
        other_land = landed - purchase if purchase is not None else None
    else:
        purchase = req("purchase_cost")
        other_land = sum(opt(k) for k in landed_parts[1:])
        landed = None if purchase is None else purchase + other_land
    fba = req("fba_fee")
    r = _num(i.get("return_rate"))
    if r is None:
        holds.append("missing:return_rate")
        r = 0.0
    avg_refund = _num(i.get("avg_refund"))
    if avg_refund is None:
        avg_refund = paid or 0.0
    e_rev = None if paid is None else paid - r * avg_refund - opt("other_discounts")
    return_net_per_return = (opt("return_service") + opt("handling_disposal")
                             - opt("fee_credit") - opt("resale_recovery"))
    c_noads = None
    if None not in (landed, fba, referral):
        c_noads = (landed + fba + referral + opt("storage") + opt("promo_fee")
                   + opt("other_cost") + r * return_net_per_return)
    cm_pre = None if (e_rev is None or c_noads is None) else e_rev - c_noads

    shipped = _num(i.get("shipped_units"))
    ad_mode = str(i.get("ad_mode") or "none").lower()
    ad_per_unit = 0.0
    if ad_mode == "tacos":
        tacos = _num(i.get("tacos"))
        basis = _num(i.get("sales_basis_per_unit"))
        if tacos is None or basis is None:
            holds.append("missing:tacos_inputs")
        else:
            ad_per_unit = tacos * basis
    elif ad_mode == "cpc":
        cpc, clicks = _num(i.get("cpc")), _num(i.get("planned_paid_clicks"))
        if cpc is None or clicks is None or not shipped:
            holds.append("missing:cpc_inputs")
        else:
            ad_per_unit = cpc * clicks / shipped
    elif ad_mode == "budget":
        budget = _num(i.get("ad_budget_total"))
        if budget is None or not shipped:
            holds.append("missing:ad_budget_inputs")
        else:
            ad_per_unit = budget / shipped
    elif ad_mode == "per_unit":
        if _num(i.get("ad_per_unit")) is None:
            holds.append("missing:ad_per_unit")
        ad_per_unit = opt("ad_per_unit")
    elif ad_mode!="none":
        raise ValueError("不支持的广告计费方式")
    launch_amort = _num(i.get("non_ad_launch_amort_per_unit"))
    if launch_amort is None:
        total, horizon = _num(i.get("launch_non_ad_total")), _num(i.get("horizon_units"))
        if total and not horizon: holds.append("missing:horizon_units")
        launch_amort = (total / horizon) if (total is not None and horizon) else 0.0

    cm_after_ads = None if cm_pre is None else cm_pre - ad_per_unit
    cm_after_launch = None if cm_after_ads is None else cm_after_ads - launch_amort
    margin = (cm_after_launch / e_rev) if (cm_after_launch is not None and e_rev) else None

    upo = _num(i.get("upo")) or 1.0
    cvr = _num(i.get("paid_order_cvr", i.get("cvr")))
    target_margin = _num(i.get("target_margin"))
    basis_per_unit = _num(i.get("sales_basis_per_unit")) or e_rev
    bep_tacos = (cm_pre / basis_per_unit) if (cm_pre is not None and basis_per_unit) else None
    bep_cpa = max(0.0, cm_pre * upo) if cm_pre is not None else None
    bep_cpc = bep_cpa * cvr if (bep_cpa is not None and cvr is not None) else None
    cpa_cap = cpc_cap = None
    if cm_pre is not None and target_margin is not None and e_rev is not None:
        cpa_cap = max(0.0, (cm_pre - e_rev * target_margin - launch_amort) * upo)
        cpc_cap = cpa_cap * cvr if cvr is not None else None
    if cm_pre is not None and cm_pre <= 0:
        holds.append("FAIL_NEGATIVE_ECONOMICS")

    # Reverse purchase cap: CM_after_launch >= E_rev*target_margin, solving
    # for purchase_cost with everything else fixed. Negative -> infeasible.
    purchase_cap = feasible = None
    if None not in (e_rev, referral, fba) and target_margin is not None \
            and other_land is not None:
        fixed = (other_land + fba + referral + opt("storage") + opt("promo_fee")
                 + opt("other_cost") + r * return_net_per_return
                 + ad_per_unit + launch_amort)
        purchase_cap = e_rev - e_rev * target_margin - fixed
        feasible = purchase_cap >= 0
        if purchase is not None:
            feasible = bool(feasible and purchase <= purchase_cap + 1e-9)

    if e_rev is not None and e_rev<=0:
        holds.append("invalid:expected_revenue")
    if cm_after_launch is not None and cm_after_launch<=0 and cm_pre>0:
        holds.append("FAIL_AFTER_LAUNCH")
    if any(h.startswith(("missing:","invalid:")) for h in holds):
        feasible=purchase_cap=cm_after_ads=cm_after_launch=margin=None
        cpa_cap=cpc_cap=None
        if "missing:return_rate" in holds:
            cm_pre=bep_tacos=bep_cpa=bep_cpc=e_rev=c_noads=None
    def r6(v):
        return None if v is None else round(v, 6)

    return {
        "status": "Hold" if holds else "ok", "hold_reasons": holds,
        "paid_price": r6(paid), "expected_revenue": r6(e_rev),
        "referral_fee": r6(referral), "landed_cost": r6(landed),
        "cost_no_ads": r6(c_noads), "cm_pre_ads": r6(cm_pre),
        "ad_per_unit": r6(ad_per_unit), "ad_mode": ad_mode,
        "non_ad_launch_amort_per_unit": r6(launch_amort),
        "cm_after_ads": r6(cm_after_ads), "cm_after_launch": r6(cm_after_launch),
        "margin_after_launch": r6(margin),
        "bep_tacos": r6(bep_tacos), "bep_cpa": r6(bep_cpa), "bep_cpc": r6(bep_cpc),
        "cpa_cap": r6(cpa_cap), "cpc_cap": r6(cpc_cap),
        "purchase_cap": r6(purchase_cap), "feasible": feasible,
        "economics_gate": False if any(x.startswith("FAIL_") for x in holds) else (None if holds else (feasible is not False)),
    }


def profit_scenarios(base, scenarios=None):
    """Normal/conservative/promo-exit etc: {name: input overrides}."""
    scenarios = scenarios or {"normal": {}}
    return {name: profit_model({**base, **over}) for name, over in scenarios.items()}


# ---------------------------------------------------------------- cashflow
def cashflow_from_flows(flows, initial_cash=0.0, reserve=0.0,
                        operating_profit=None):
    """flows indexed from week 0. [-100,-20,90,60,-40,25] -> peak 120,
    first positive week 3, sustained payback week 5."""
    cum, series = 0.0, []
    for w, f in enumerate(flows or []):
        cum += float(f)
        series.append({"week": w, "cashflow": round(float(f), 6),
                       "cumulative": round(cum, 6),
                       "cash_balance": round(initial_cash + cum, 6)})
    trough = min([0.0] + [s["cumulative"] for s in series])
    peak = max(0.0, -trough)
    first_pos = sustained = None
    seen_deficit = False
    for row in series:
        if row["cumulative"] < 0:
            seen_deficit = True
            sustained = None
        elif seen_deficit:
            if first_pos is None: first_pos = row["week"]
            if sustained is None: sustained = row["week"]
    return {"weeks": series, "funding_peak": round(peak, 6),
            "first_positive_week": first_pos, "payback_week": sustained,
            "right_censored": sustained is None and peak > 0,
            "reserve_breach": any(s["cash_balance"] < reserve for s in series),
            "project_roi": (round(operating_profit / peak, 6)
                            if operating_profit is not None and peak > 0 else None)}


def simulate_cashflow(weeks=26, weekly=None, initial_cash=0.0, reserve=0.0,
                      operating_profit=None):
    """26-52 week simulation. weekly: list of dicts with any of
    payout, credits, recovery, supplier, logistics, fees_paid, ads, launch,
    other_out (or a ready 'cashflow'). Shorter lists are zero-padded.
    Settlement-withheld fees/refunds must not be subtracted again: they
    belong inside payout, not in fees_paid."""
    if type(weeks) is not int or not (26 <= weeks <= 52):
        raise ValueError("weeks must be 26..52")
    flows = []
    for w in range(int(weeks)):
        row = (weekly or [])[w] if w < len(weekly or []) else {}
        if "cashflow" in row:
            flows.append(float(row["cashflow"]))
        else:
            inflow = sum(float(row.get(k, 0) or 0) for k in ("payout", "credits", "recovery"))
            outflow = sum(float(row.get(k, 0) or 0) for k in
                          ("supplier", "logistics", "fees_paid", "ads", "launch", "other_out"))
            flows.append(inflow - outflow)
    out = cashflow_from_flows(flows, initial_cash, reserve, operating_profit)
    out["horizon_weeks"] = int(weeks)
    return out


def stress_cashflow(weekly, weeks=26, sales_drop=0.20, cpc_rise=0.20,
                    return_pp=0.03, logistics_delay_weeks=2, **kw):
    """Conservative stress: payout scaled by sales drop + return drag,
    ads scaled by CPC rise, payouts delayed by logistics weeks."""
    if type(weeks) is not int or not 26<=weeks<=52:
        raise ValueError("weeks must be 26..52")
    if not (0<=sales_drop<=1 and 0<=return_pp<=1 and cpc_rise>=0 and
            type(logistics_delay_weeks) is int and 0<=logistics_delay_weeks):
        raise ValueError("压力情景假设无效")
    stressed = []
    for row in weekly or []:
        if "cashflow" in row:
            raise ValueError("压力情景需要分项现金流，不能使用净额")
        r = dict(row)
        if "payout" in r:
            r["payout"] = float(r["payout"]) * (1 - sales_drop) * (1 - return_pp)
        if "ads" in r:
            r["ads"] = float(r["ads"]) * (1 + cpc_rise)
        stressed.append(r)
    stressed.extend({} for _ in range(max(0,int(weeks)-len(stressed))))
    delay = int(logistics_delay_weeks)
    if delay > 0:
        payouts = [r.pop("payout", 0.0) for r in stressed]
        for idx, r in enumerate(stressed):
            src = idx - delay
            r["payout"] = payouts[src] if src >= 0 else 0.0
        # payouts pushed past horizon are lost inside the window (conservative)
    return simulate_cashflow(weeks=weeks, weekly=stressed, **kw)
