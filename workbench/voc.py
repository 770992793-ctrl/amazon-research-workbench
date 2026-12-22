"""VOC pain-point insight from locally imported / pasted reviews.

Rule-dictionary tagging only (no scraping, no fabricated persona): empty
input returns an explicit evidence-insufficient result.

"""
from __future__ import annotations

import hashlib
import re
import json
from . import validation as valid

__all__ = ["PAIN_DIMENSIONS", "parse_reviews_text", "normalize_reviews",
           "dedupe_reviews", "pain_matrix", "persona_skeleton",
           "improvement_list", "analyze_voc"]

PAIN_DIMENSIONS = {
    "quality_durability": {
        "label": "质量耐用",
        "keywords": ["broke", "broken", "break", "crack", "flimsy", "cheaply made",
                     "fell apart", "stopped working", "defect", "坏", "断裂", "不耐用", "质量差"],
        "supply_action": "加厚/换料并做跌落与寿命抽检，打样时索要质检报告",
        "bullet_response": "附图/五点展示材质与耐用测试结果（有证据才写）"},
    "size_expectation": {
        "label": "尺寸预期差",
        "keywords": ["smaller than", "too small", "too big", "size", "tiny", "huge",
                     "尺寸", "太小", "太大", "和图片不一样"],
        "supply_action": "核对包装尺寸与实物比例，必要时调整规格/装数",
        "bullet_response": "附图加尺寸标注与手持比例图，五点写清长宽高"},
    "packaging_damage": {
        "label": "包装破损",
        "keywords": ["damaged", "crushed", "packaging", "box was", "arrived broken",
                     "破损", "包装", "压坏"],
        "supply_action": "升级内衬/外箱并做运输跌落测试，控制 FBA 尺寸档",
        "bullet_response": "展示包装保护结构（不夸大防摔承诺）"},
    "smell_material": {
        "label": "气味材质",
        "keywords": ["smell", "odor", "chemical", "plastic smell", "material",
                     "气味", "味道", "材质"],
        "supply_action": "换低气味材料/增加通风晾置，要求材料成分证明",
        "bullet_response": "写清材质成分；无证据不写 non-toxic/BPA-free"},
    "usability_instructions": {
        "label": "易用性与说明书",
        "keywords": ["hard to use", "instructions", "confusing", "difficult",
                     "说明书", "难用", "不会用", "安装"],
        "supply_action": "简化结构/增加图示说明书与二维码视频（按平台规则）",
        "bullet_response": "五点用步骤图回应上手难度"},
    "missing_parts": {
        "label": "配件缺失",
        "keywords": ["missing", "didn't include", "not included", "no instructions",
                     "缺失", "少了", "没有配件"],
        "supply_action": "出厂清单核对+称重防漏，配件单独袋装",
        "bullet_response": "附图清单列明包含/不包含"},
    "child_safety": {
        "label": "儿童安全",
        "keywords": ["choking", "small parts", "swallow", "unsafe for", "magnet",
                     "窒息", "小零件", "磁体", "危险"],
        "supply_action": "走合规门禁：年龄分级/小零件与磁体标准核查后再打样",
        "bullet_response": "年龄与警示语与实测一致，不写绝对安全声明"},
    "value_price": {
        "label": "性价比",
        "keywords": ["overpriced", "not worth", "expensive", "waste of money",
                     "不值", "太贵", "性价比"],
        "supply_action": "复核规格/装数与成本，回到利润模型重算售价带",
        "bullet_response": "用装数/单位价与可验证差异回应，不贬低竞品"},
}

_PERSONA_HINTS = {
    "who": ["my kid", "my son", "my daughter", "toddler", "for my husband",
            "for my wife", "teacher", "student", "office", "孩子", "儿子", "女儿", "学生"],
    "where_when": ["travel", "car", "plane", "school", "office", "home", "kitchen",
                   "bathroom", "旅行", "车上", "学校", "家里", "厨房"],
    "job": ["gift", "birthday", "christmas", "stocking", "organize", "storage",
            "礼物", "生日", "收纳", "整理"],
    "emotion": ["disappointed", "frustrated", "love", "great", "terrible",
                "失望", "喜欢", "糟糕"],
}


def _fingerprint(review):
    raw = json.dumps([re.sub(r"\s+"," ",str(review.get(k) or "").strip().casefold())
                      for k in ("site","asin","title","body","date","variant","rating")],ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def normalize_reviews(rows, default_asin=None, site=None):
    out = []
    for r in rows or []:
        if isinstance(r, str):
            r = {"body": r}
        if not isinstance(r,dict):
            raise ValueError("评论必须是正文或字段对象")
        rating = r.get("rating",r.get("stars"))
        if isinstance(rating,str):
            rating = re.sub(r"\s*(?:stars?|星|out of 5(?: stars?)?)\s*$","",rating.strip(),flags=re.I)
        rating = valid.number(rating,"星级",1,5)
        review = {
            "site":valid.site(site or r.get("site")),
            "asin":valid.asin(r.get("asin") or default_asin,optional=True) or None,
            "rating": rating,
            "title": valid.text(r.get("title") or r.get("review_title"),"评论标题",2048),
            "body": valid.text(r.get("body") or r.get("review_body"),"评论正文",65536),
            "date": valid.text(r.get("date") or r.get("review_date"),"评论日期",64) or None,
            "variant": valid.text(r.get("variant"),"变体",512) or None,
            "verified_purchase": r.get("verified_purchase"),
        }
        if review["body"] or review["title"]:
            review["fingerprint"] = _fingerprint(review)
            out.append(review)
    return out


def dedupe_reviews(reviews):
    seen, out, dup = set(), [], 0
    for r in reviews or []:
        fp = _fingerprint(r)
        if fp in seen:
            dup += 1
            continue
        seen.add(fp)
        out.append(r)
    return out, dup


_STAR_RE = re.compile(r"^\s*([1-4](?:\.\d+)?|5(?:\.0+)?)\s*(?:out of 5(?: stars?)?|stars?|星)\s*$",re.I|re.M)
_STAR_HEADER = re.compile(r"^([1-4](?:\.\d+)?|5(?:\.0+)?)\s*(?:out of 5 stars?\b|stars?(?=\s*[:：|—-])|星(?=\s*[:：|—-]))",re.I)


def parse_reviews_text(text, asin=None):
    """Paste parser: blocks split by blank lines / --- ; star line optional.
    A block with no star keeps rating=None (never invented)."""
    if not text or not str(text).strip():
        return []
    text = str(text).strip().replace("\r\n","\n").replace("\r","\n")
    blocks = re.split(r"\n[ \t]*(?:-{3,}|\*{3,})?[ \t]*\n+",text)
    reviews = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        m = _STAR_HEADER.match(block) or _STAR_RE.search(block)
        rating = valid.number(m.group(1),"星级",1,5) if m else None
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()
                 and not _STAR_RE.fullmatch(ln.strip())]
        if not lines:
            raise ValueError("星级后缺少评论正文")
        title = lines[0] if len(lines) > 1 else ""
        body = "\n".join(lines[1:]) if len(lines) > 1 else lines[0]
        reviews.append({"asin": asin, "rating": rating, "title": title,
                        "body": body, "date": None, "variant": None})
    return normalize_reviews(reviews, default_asin=asin)


def pain_matrix(reviews, dimensions=None, low_star_only=True, max_quotes=3):
    """Frequency/share/quotes per pain dimension. Denominator is stated;
    share is of eligible reviews in this sample only."""
    reviews = list(reviews or [])
    eligible = [r for r in reviews
                if not low_star_only or (r.get("rating") is not None and r["rating"] <= 3)]
    dims = dimensions or PAIN_DIMENSIONS
    matrix = []
    for key, spec in dims.items():
        keywords = spec["keywords"] if isinstance(spec, dict) else spec
        hits = []
        for r in eligible:
            text = f"{r.get('title','')} {r.get('body','')}".lower()
            if any(kw.lower() in text for kw in keywords):
                hits.append(r)
        matrix.append({
            "dimension": key,
            "label": spec.get("label", key) if isinstance(spec, dict) else key,
            "frequency": len(hits),
            "share": round(len(hits) / len(eligible), 6) if eligible else None,
            "quotes": [{"rating": r.get("rating"), "variant": r.get("variant"),
                        "asin": r.get("asin"),
                        "quote": (r.get("body") or r.get("title") or "")[:240]}
                       for r in hits[:max_quotes]],
        })
    matrix.sort(key=lambda x: -x["frequency"])
    return {"eligible_reviews": len(eligible), "total_reviews": len(reviews),
            "low_star_only": low_star_only, "matrix": matrix}


def persona_skeleton(reviews):
    """Four-dimension skeleton with evidence counts; unknown stays unknown."""
    reviews = list(reviews or [])
    out = {}
    for dim, hints in _PERSONA_HINTS.items():
        evidence = []
        for r in reviews:
            text = f"{r.get('title','')} {r.get('body','')}".lower()
            matched = [h for h in hints if h in text]
            if matched:
                evidence.append({"hints": matched,
                                 "quote": (r.get("body") or "")[:160]})
        out[dim] = {"evidence_count": len(evidence),
                    "status": "evidence" if evidence else "unknown",
                    "examples": evidence[:3]}
    return {"who": out["who"], "where_when": out["where_when"],
            "job_to_be_done": out["job"], "emotion_expectation_gap": out["emotion"],
            "note": "skeleton from sampled reviews only; confirm before use"}


def improvement_list(matrix_result, top_n=5):
    items = []
    for row in (matrix_result.get("matrix") or [])[:top_n]:
        if row["frequency"] == 0:
            continue
        spec = PAIN_DIMENSIONS.get(row["dimension"], {})
        items.append({"dimension": row["dimension"], "label": row["label"],
                      "frequency": row["frequency"], "share": row["share"],
                      "supply_action": spec.get("supply_action", "人工评估改款"),
                      "estimated_cost": None,  # needs supplier quote, not invented
                      "bullet_response": spec.get("bullet_response", "")})
    return items


def analyze_voc(reviews, low_star_only=True):
    reviews, dup = dedupe_reviews(normalize_reviews(reviews))
    if not reviews:
        return {"status": "evidence_insufficient",
                "note": "无评论数据：请导入卖家精灵/Shulex 评论表或粘贴文本，不编造画像",
                "total_reviews": 0, "duplicate_count": dup}
    rated = [r for r in reviews if r.get("rating") is not None]
    low = [r for r in rated if r["rating"] <= 3]
    matrix = pain_matrix(reviews, low_star_only=low_star_only)
    return {"status":"ok","total_reviews":len(reviews),"rated_count":len(rated),"unrated_count":len(reviews)-len(rated),
            "duplicate_count": dup,
            "asins": sorted({r["asin"] for r in reviews if r.get("asin")}),
            "low_star_count": len(low),
            "low_star_share": round(len(low) / len(rated), 6) if rated else None,
            "pain_matrix": matrix,
            "persona": persona_skeleton(reviews),
            "improvements": improvement_list(matrix)}


def sorftime_reviews(data, asin):
    """Normalize a single page. Never count Customers Say as independent reviews."""
    if isinstance(data,dict):
        data=next((data[k] for k in ("reviews","list","items","records","rows","data") if k in data),[data])
    result=[]
    for item in valid.rows(data,"评论页",100):
        if isinstance(item,str):
            item={"body":item}
        if not isinstance(item,dict) or valid.asin(item.get("asin") or asin)!=asin:
            raise ValueError("评论 ASIN 与请求不符")
        body=item.get("body") or item.get("review_body") or item.get("content") or item.get("review_content")
        title=item.get("title") or item.get("review_title")
        if not body and not title:
            raise ValueError("未识别评论正文字段")
        rating=None
        for field in ("star_rating","rating","star","stars","score","review_star"):
            value=item.get(field)
            match=re.fullmatch(r"([1-4](?:\.\d+)?|5(?:\.0+)?)\s*(?:out of 5(?: stars?)?|stars?|星)?",
                               str(value).strip(),re.I)
            if match:
                rating=float(match[1])
                break
        date=str(item.get("review_date") or item.get("date") or "")
        if re.fullmatch(r"\d{8}",date):
            date=date[:4]+"-"+date[4:6]+"-"+date[6:]
        result.append(dict(asin=asin,body=body,title=title,rating=rating,date=date,
                           variant=item.get("variant_attribute") or item.get("variant"),
                           variant_asin=item.get("variant_asin"),verified_purchase=item.get("is_vp"),
                           helpful=item.get("helpful")))
    return result


def legacy_key(review):
    return (review["site"],review["asin"],review["title"],review["body"],
            (review["date"] or "").replace("-",""))


def repair_identity(conn, review, multiple=False):
    """Match the pre-3.2 Sorftime date and absent variant only when unambiguous."""
    candidates = list(conn.execute("""
        SELECT fingerprint,variant,review_date FROM voc_reviews
        WHERE source='sorftime' AND site=? AND asin=? AND title=? AND body=?
        AND replace(coalesce(review_date,''),'-','')=?""",
        (review["site"], review["asin"], review["title"], review["body"],
         (review["date"] or "").replace("-",""))))
    exact = [row for row in candidates if (row["variant"] or "")==(review["variant"] or "")]
    matches = exact or [row for row in candidates if not row["variant"]]
    if (len(matches)>1 or (matches and not exact and (len(candidates)>1 or multiple))
            or (not review["variant"] and candidates and (len(candidates)>1 or not exact))
            or any(not row["fingerprint"] for row in matches)):

        return False
    if matches:
        review["fingerprint"]=matches[0]["fingerprint"]
    else:
        review["fingerprint"]=_fingerprint(dict(review,rating=None))
    return True
