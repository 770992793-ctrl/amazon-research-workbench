"""IP / certification / copy-redline gate. Risk prompts for human review,
never a legal determination and never a substitute for physical testing.
Incomplete gate blocks transition to 已立项.
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

__all__ = ["ip_search_links", "certification_checklist", "scan_copy",
           "compliance_gate", "transition_allowed"]


def ip_search_links(keyword="", brand="", locarno_term=""):
    """One-click official search links (open in browser; nothing is scraped)."""
    kw = " ".join(x for x in [brand, keyword] if x).strip()
    q = quote_plus(kw)
    design_q = quote_plus(" ".join(x for x in [locarno_term, keyword] if x).strip() or kw)
    return [
        {"id": "uspto_trademark", "label": "USPTO 商标检索",
         "url": f"https://tmsearch.uspto.gov/search/search-information?query={q}",
         "purpose": "品牌名/核心词是否已被注册商标"},
        {"id": "uspto_patent", "label": "USPTO Patent Public Search",
         "url": f"https://ppubs.uspto.gov/pubwebapp/external.html?q={q}",
         "purpose": "美国发明/外观专利按关键词与权利人反查"},
        {"id": "google_patents", "label": "Google Patents",
         "url": f"https://patents.google.com/?q={q}",
         "purpose": "专利全文与同族检索"},
        {"id": "wipo_design", "label": "WIPO Global Design Database",
         "url": f"https://www.wipo.int/designdb/en/index.jsp?query={design_q}",
         "purpose": "全球外观设计专利检索"},
        {"id": "google_lens", "label": "Google Lens 图片同源（手动上传主图）",
         "url": "https://lens.google.com/",
         "purpose": "图片同源检索入口提示"},
    ]


def certification_checklist(attributes=None):
    """attributes flags: is_toy/is_children, has_magnet, small_parts,
    food_contact, is_electric, lithium_battery, wireless/bluetooth,
    cosmetics, textile. Unknown attributes yield a verify item, not a pass."""
    a = attributes or {}
    items = []

    def add(item, reason, evidence="检测报告/证书编号+有效期"):
        items.append({"item": item, "reason": reason, "evidence_required": evidence,
                      "status": "pending"})

    if a.get("is_toy") or a.get("is_children"):
        add("CPC 儿童产品证书", "儿童/玩具类目")
        add("ASTM F963 玩具安全标准", "儿童/玩具类目")
        add("小零件窒息警示与年龄分级", "儿童/玩具类目")
    if a.get("has_magnet"):
        add("高强磁体安全标准核查", "含磁体：吞咽风险与磁通量要求")
    if a.get("small_parts"):
        add("小零件测试（choke tube）", "含小零件")
    if a.get("food_contact"):
        add("FDA 食品接触材料合规", "食品接触")
    if a.get("is_electric"):
        add("UL/ETL 电气安全（如适用）", "带电产品")
    if a.get("lithium_battery"):
        add("UN38.3 锂电池运输测试", "含锂电池")
        add("锂电池危险品/仓储限制核查", "含锂电池")
    if a.get("wireless") or a.get("bluetooth"):
        add("FCC 无线电合规", "无线/蓝牙")
    if a.get("cosmetics"):
        add("FDA 化妆品标签与成分合规", "化妆品/个护")
    if a.get("textile"):
        add("纺织品标签与材质适用性", "含纺织物")
    if not items:
        add("类目受限清单核查", "属性未勾选：先确认类目与属性再判定认证项")
    return items


_MEDICAL = ["adhd", "autism", "anxiety", "stress relief", "relieves stress",
            "therapy", "therapeutic", "cure", "treat", "healing", "depression",
            "insomnia", "pain relief"]
_ABSOLUTE = ["bpa-free", "bpa free", "food-grade", "food grade", "non-toxic",
             "nontoxic", "100% safe", "zero choke", "completely safe",
             "fda approved", "medical grade"]
_CHILD_TERMS = ["kids", "kid", "children", "child", "teens", "teen", "toddler",
                "baby", "ages 3", "ages 4", "ages 5", "ages 6"]
_ADULT_TERMS = ["adults only", "adult only", "not for children",
                "not intended for children", "18+"]


def scan_copy(texts):
    """texts: str | list[str] | {field: text}. Returns risk prompts only:
    a single word is not judged an absolute violation."""
    if isinstance(texts, dict):
        fields = {str(k): str(v or "") for k, v in texts.items()}
    elif isinstance(texts, (list, tuple)):
        fields = {f"text_{i}": str(t or "") for i, t in enumerate(texts)}
    else:
        fields = {"text": str(texts or "")}
    findings = []
    for field, text in fields.items():
        low = text.lower()
        for term in _MEDICAL:
            if re.search(rf"\b{re.escape(term)}\b", low):
                findings.append({"field": field, "term": term,
                                 "category": "medical_claim",
                                 "severity": "risk_prompt",
                                 "message": f"医疗/心理健康暗示词「{term}」需人工复核，"
                                            "建议改中性玩法/手感表述"})
        for term in _ABSOLUTE:
            if term in low:
                findings.append({"field": field, "term": term,
                                 "category": "absolute_material_safety_claim",
                                 "severity": "risk_prompt",
                                 "message": f"无证据材料/安全绝对声明「{term}」需证据或删除"})
    joined = " ".join(fields.values()).lower()
    positive = re.sub(r"\bnot (?:intended )?for (?:children|kids)\b","",joined)
    child_hit = [t for t in _CHILD_TERMS if re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])",positive)]
    adult_hit = [t for t in _ADULT_TERMS if re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])",joined)]
    if child_hit and adult_hit:
        findings.append({"field": "all", "term": f"{child_hit[0]} vs {adult_hit[0]}",
                         "category": "age_claim_conflict",
                         "severity": "risk_prompt",
                         "message": "年龄声明矛盾：同时出现儿童向与 Adults only 表述，"
                                    "须统一年龄分级与警示语"})
    return {"has_copy":bool(joined.strip()),"findings":findings,"finding_count":len(findings),
            "status": "review_required" if findings else "no_redline_found",
            "disclaimer": "风险提示，需人工复核；不替代实物安全检测与法律判断"}


def compliance_gate(ip_checks=None, certifications=None, copy_scan=None):
    """ip_checks: [{id, conclusion, query, checked_at, evidence_path}]
    conclusion in {'no_conflict','similar_avoid','infringing', None}.
    certifications: [{item, status in done/pending/na, evidence}].
    Returns gate status; anything incomplete blocks 已立项."""
    blockers, kills = [], []
    checks = ip_checks or []
    required_ids = {"uspto_trademark", "uspto_patent", "google_patents", "wipo_design"}
    done_ids = set()
    for c in checks:
        cid = c.get("id")
        conclusion = c.get("conclusion")
        if conclusion == "infringing":
            kills.append(f"IP_INFRINGING:{cid}")
        elif conclusion in ("no_conflict", "similar_avoid"):
            if str(c.get("evidence_path") or c.get("evidence_url") or "").strip():
                done_ids.add(cid)
            else:
                blockers.append(f"missing:ip_evidence:{cid}")
        if conclusion == "similar_avoid":
            blockers.append(f"IP_SIMILAR_NEEDS_AVOIDANCE_DESIGN:{cid}")
    for cid in sorted(required_ids - done_ids):
        if not any(k.endswith(f":{cid}") for k in kills):
            blockers.append(f"missing:ip_check:{cid}")
    if not certifications:
        blockers.append("missing:certification_checklist")
    for cert in certifications or []:
        if cert.get("status") not in ("done","na") or not str(cert.get("evidence") or "").strip():
            blockers.append(f"missing:certification:{cert.get('item')}")
    if not copy_scan or not copy_scan.get("has_copy"):
        blockers.append("missing:copy")
    elif copy_scan.get("finding_count"):
        blockers.append("copy_redline_unresolved")
    if kills:
        status = "Kill"
    elif blockers:
        status = "Hold"
    else:
        status = "Pass"
    return {"status": status, "blockers": blockers, "kill_reasons": kills,
            "can_approve": status == "Pass"}


def transition_allowed(current_status, target_status, gate):
    """已立项 (and Go) require a passing compliance gate."""
    if target_status in ("已立项", "Go", "approved"):
        if not gate or gate.get("status") != "Pass" or not gate.get("can_approve"):
            return {"allowed": False,
                    "reason": "未过专利/合规门禁，禁止流转至已立项",
                    "blockers": (gate or {}).get("blockers", ["missing:compliance_gate"]),
                    "kill_reasons": (gate or {}).get("kill_reasons", [])}
    return {"allowed": True, "reason": "ok"}
