"""Local import hub: CSV + XLSX (stdlib zip/xml, read-only) for SS/ST/ABA/POE
and generic review exports. Zero IO beyond the bytes handed in, no formula
evaluation, no macros/external links, size/expansion limits enforced.


"""
from __future__ import annotations

import csv
import math
import hashlib
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from .http_guard import csv_safe_cell
from .validation import site as valid_site
from xml.etree import ElementTree as ET

__all__ = [
    "HEADER_ALIASES", "detect_encoding", "decode_bytes", "parse_csv_bytes",
    "parse_xlsx_bytes", "parse_file_bytes", "map_headers", "parse_number",
    "normalize_rows", "row_fingerprint", "batch_fingerprint",
    "import_preview", "formula_safe_cell", "rows_to_csv_safe",
    "excel_serial_to_iso",
]

MAX_BYTES = 14 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 512
MAX_CELLS = 1_000_000
MAX_ZIP_EXPANDED = 64 * 1024 * 1024

# Optional product-screening columns. Keep absent fields absent and do not infer compliance.
SCREENING_FIELDS = {
    "category_path":["category path","categoryPath","类目路径","分类路径","完整类目"],
    "top_category":["top category","topCategory","一级类目","大类"],
    "product_type":["product type","productType","产品类型","商品类型"],
    "power_source":["power source","powerSource","供电方式","电源类型","电源方式"],
    "item_form":["item form","itemForm","product form","产品形态","商品形态","物理形态"],
    "is_toy":["isToy","是否玩具","是否为玩具","玩具"],
    "is_children":["isChildren","isChildrenProduct","儿童产品","是否儿童产品","适用儿童"],
    "is_baby":["isBaby","婴童产品","婴儿用品"],
    "is_electric":["isElectric","electric","是否带电","带电","是否用电","带电产品","是否电子产品"],
    "has_battery":["hasBattery","containsBattery","batteryIncluded","batteriesIncluded","是否含电池","内含电池","含电池","带电池","是否带电池","内置电池","是否带电芯"],
    "battery_type":["batteryType","battery type","battery cell composition","batteryCellComposition","电池类型","电池种类"],
    "lithium_battery":["lithiumBattery","hasLithiumBattery","含锂电池","是否含锂电池"],
    "batteries_required":["batteriesRequired","batteryRequired","是否需要电池","需电池"],
    "wireless_device":["wirelessDevice","无线设备"],
    "is_liquid":["isLiquid","是否液体","液体","是否为液体"],
    "contains_liquid":["containsLiquid","hasLiquid","含液体","是否含液体","是否带液","含液","带液","是否含液"],
    "is_gel":["isGel","是否膏体","是否凝胶"],
    "is_aerosol":["isAerosol","气雾剂","是否喷雾"],
    "is_pressurized":["isPressurized","压力容器"],
    "has_magnet":["hasMagnet","含磁铁","是否含磁铁"],
    "is_magnetic":["isMagnetic","是否带磁","带磁"],
    "is_food":["isFood","是否食品"],
    "is_supplement":["isSupplement","是否补充剂"],
    "food_contact":["foodContact","isFoodContact","接触食品","食品接触"],
    "is_cosmetic":["isCosmetic","cosmetics","是否化妆品"],
    "is_medical":["isMedical","medicalDevice","是否医疗器械","医疗器械"],
    "is_hazmat":["isHazmat","hazmat","isDangerousGoods","危险品","是否危险品"],
    "is_chemical":["isChemical","是否化学品"],
    "flammable":["isFlammable","易燃","是否易燃"],
}
SCREENING_FIELDS = {key:[key, *aliases] for key,aliases in SCREENING_FIELDS.items()}


def screening_fields(raw):
    """Extract only allowlisted scalar facts, including explicit false values."""
    sources = [raw] + [raw.get(k) for k in ("attributes","properties") if isinstance(raw.get(k),dict)]
    result = {}
    for src in sources:
        for k,v in src.items():
            key = _SCREENING_ALIASES.get(k)
            if key and key not in result and isinstance(v,(str,int,float,bool)) and v!="":
                result[key]=v
    return result


_SCREENING_ALIASES = {alias:key for key,aliases in SCREENING_FIELDS.items() for alias in aliases}


# canonical field -> header aliases (SS 卖家精灵 / ST Sorftime / ABA / POE / reviews)
HEADER_ALIASES = {
    **SCREENING_FIELDS,
    "site": ["site","站点","marketplace"],
    "asin": ["asin","子asin","child asin","商品asin","产品asin","子体asin"],
    "image": ["image","图片","图片链接","主图链接","image url"],
    "listing_days":["上架天数","streetAge"],
    "organic_ratio":["自然流量占比","自然流量 %","organic share","organic ratio","自然流量占比 (%)"],
    "cvr":["转化率","conversion rate","CVR","购买率"],
    "ad_share":["广告流量占比","付费流量占比","paid share","ad share","付费词占比"],
    "dimensions":["尺寸","包装尺寸","package dimensions"],
    "weight":["重量","包装重量","package weight"],
    "fba_fee":["FBA 配送费","FBA费用","FBA fee"],
    "commission_pct":["佣金比例","佣金率","referral fee ratio"],
    "variants":["变体数","子体数量","variant count"],
    "bsr_big":["大类排名","大类BSR","BSR"],
    "bsr_small":["小类排名","小类BSR"],
    "sales_mom":["月销量环比","月销量环比 (%)","sales MoM"],
    "parent_asin": ["parent asin", "父asin", "父体asin", "parent_asin"],
    "title": ["title", "标题", "商品标题", "product title", "listing title"],
    "brand": ["brand", "品牌"],
    "category": ["category", "类目", "分类", "node", "类目节点"],
    "price": ["price", "价格", "售价", "buy box price", "buybox价格", "buy box"],
    "monthly_units": ["monthly units", "月销量", "预计月销量", "月订单", "units",
                      "monthly sales volume","monthly sales","monthly_sales","销量"],
    "monthly_gmv": ["monthly gmv", "月销售额", "预计月销售额", "revenue", "销售额","monthly_revenue"],
    "rating": ["rating", "星级", "评分", "stars", "review rating"],
    "rating_count": ["rating count", "评分数", "评分数量", "ratings", "review count",
                     "评论数","评价数","评价数量","reviews"],
    "listed_date": ["listed date", "上架时间", "上架日期", "date first available",
                    "first available","listing_date"],
    "seller": ["seller", "卖家", "店铺", "seller name", "buy box seller"],
    "fulfillment": ["fulfillment", "配送方式", "发货方式", "fba/fbm"],
    "keyword": ["keyword", "关键词", "search term", "搜索词", "query"],
    "search_volume": ["search volume", "月搜索量", "搜索量", "monthly search volume",
                      "90天搜索量", "360天搜索量"],
    "sfr": ["sfr", "search frequency rank", "搜索频率排名", "排名"],
    "cpc": ["cpc", "ppc竞价", "竞价", "recommended cpc", "建议竞价", "ppc bid"],
    "competing_products": ["competing products", "商品数", "竞争商品数", "搜索结果数",
                           "product count"],
    "click_share_1": ["click share #1", "#1 click share", "点击份额1", "click share 1"],
    "click_share_2": ["click share #2", "#2 click share", "点击份额2", "click share 2"],
    "click_share_3": ["click share #3", "#3 click share", "点击份额3", "click share 3"],
    "asin_1": ["#1 asin","asin #1","第一名asin","asin1","top clicked product #1: asin","点击量最高的商品 #1：asin"],
    "asin_2": ["#2 asin","asin #2","第二名asin","asin2","top clicked product #2: asin"],
    "asin_3": ["#3 asin","asin #3","第三名asin","asin3","top clicked product #3: asin"],
    "conversion_share_1": ["conversion share #1", "#1 conversion share", "转化份额1"],
    "niche": ["niche", "niche name", "细分市场", "商机名称"],
    "niche_id": ["niche id", "细分市场id"],
    "return_rate": ["return rate", "退货率"],
    # reviews (SS/Shulex/generic)
    "review_title": ["review title", "评论标题", "标题"],
    "review_body": ["review body", "评论内容", "评论正文", "body", "content", "正文"],
    "review_date": ["review date", "评论日期", "日期", "date"],
    "variant": ["variant", "变体", "规格", "variation"],
    "verified_purchase": ["verified purchase", "vp", "是否vp", "verified"],
    "reviewer": ["reviewer", "评论者", "author"],
}
# review_title shares 标题 with title; dataset-aware resolution in map_headers.
_NUMERIC_FIELDS = {"price", "monthly_units", "monthly_gmv", "rating",
                   "rating_count", "search_volume", "sfr", "cpc",
                   "competing_products", "click_share_1", "click_share_2",
                   "click_share_3","conversion_share_1","return_rate","organic_ratio","ad_share","cvr",
                   "listing_days","variants","fba_fee","commission_pct","bsr_big","bsr_small","sales_mom"}
_RATIOS = {"organic_ratio","commission_pct","ad_share","cvr","click_share_1","click_share_2",
           "click_share_3","conversion_share_1","return_rate"}
_INTEGERS = {"listing_days","rating_count","sfr","bsr_big","bsr_small","variants","competing_products"}
_ASIN_RE = re.compile(r"^[A-Z0-9]{10}$")


def detect_encoding(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "gb18030"


def decode_bytes(data: bytes):
    enc = detect_encoding(data)
    try:
        text = data.decode(enc)
        if "\x00" in text:
            raise ValueError("含无效空字符，请另存为 UTF-8 CSV")
        return text, enc
    except UnicodeError as exc:
        raise ValueError("文件编码无法识别，请另存为 UTF-8 CSV") from exc


def _table(grid):
    headers, rows, numbers = [], [], []
    total_cells = total_chars = 0
    for lineno,values in grid:
        if not values or not any(s.strip() for s in values):
            continue
        if len(values)>MAX_COLUMNS:
            raise ValueError("列数超过 512，请删除空列或拆分文件")
        if not headers:
            seen = set()
            for i,cell in enumerate(values,1):
                h = cell.strip() or f"未命名列{i}"
                if len(h)>512:
                    raise ValueError("表头过长，请确保首行为列名")
                if _norm_header(h) in seen:
                    raise ValueError(f"表头重复：{h[:50]}，请改名后重试")
                headers.append(h)
                seen.add(_norm_header(h))
            continue
        total_cells += len(headers)
        total_chars += sum(map(len,values))
        if len(rows)>=MAX_ROWS or total_cells>MAX_CELLS or total_chars>32*1024*1024:
            raise ValueError("表格超过 10 万行、100 万格或 32 Mi 字符，请按批次拆分")
        if len(values)>len(headers) and any(s.strip() for s in values[len(headers):]):
            raise ValueError(f"第 {lineno} 行多出非空列，请核对分隔符和表头")
        if any(len(s)>65536 for s in values):
            raise ValueError(f"第 {lineno} 行单格过长")
        rows.append(dict(zip(headers,values)))
        numbers.append(lineno)
    return {"headers":headers,"rows":rows,"row_numbers":numbers}


def parse_csv_bytes(data: bytes):
    if len(data)>MAX_BYTES:
        raise ValueError("单文件上限 14 MiB")
    text, enc = decode_bytes(data)
    sample = text[:8192]
    try:
        delimiter = csv.Sniffer().sniff(sample,delimiters=",\t;|").delimiter
    except csv.Error:
        header = sample.strip().split("\n")[0]
        delimiter = max(",\t;|",key=header.count)
    reader = csv.reader(io.StringIO(text,newline=""),delimiter=delimiter,strict=True)
    try:
        table = _table((reader.line_num,row) for row in reader)
    except csv.Error as exc:
        raise ValueError(f"第 {reader.line_num} 行 CSV 引号或列格式不正确") from exc
    return {**table,"encoding":enc,"delimiter":delimiter}


_NS = {"m":"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r":"http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
_M = "{"+_NS["m"]+"}"


def _col_index(ref):
    match = re.fullmatch(r"([A-Z]{1,3})[1-9]\d{0,6}",ref)
    if not match:
        raise ValueError("无效 XLSX 单元格地址")
    idx = 0
    for ch in match[1]:
        idx = idx*26+ord(ch)-64
    if idx>MAX_COLUMNS:
        raise ValueError("XLSX 超过 512 列，请删除空白列后重试")
    return idx-1


def _xml_bytes(zf,name,limit):
    if zf.getinfo(name).file_size>limit:
        raise ValueError("工作簿 XML 过大，请拆分文件")
    data = zf.read(name)
    if b"\x00" in data or re.search(br"<!\s*(DOCTYPE|ENTITY)\b",data,re.I):
        raise ValueError("不支持包含 DTD、外部实体或非 UTF-8 XML 的工作簿")
    return data


def _percent_styles(xml):
    """Excel stores 12% as 0.12. An explicit percentage style beats a '%' header."""
    root = ET.fromstring(xml)
    ids = {"9","10"}
    for fmt in root.findall("m:numFmts/m:numFmt",_NS):
        # Quoted and escaped percent signs in a format are literals.
        code = re.sub(r'"[^"]*"|\\.|_.|\*.', "", fmt.get("formatCode",""))
        if "%" in code and fmt.get("numFmtId"):
            ids.add(fmt.get("numFmtId"))
    return {str(i) for i,xf in enumerate(root.findall("m:cellXfs/m:xf",_NS))
            if xf.get("numFmtId") in ids}


def _xlsx_table(xml, shared, percent_styles=()):
    warnings = {}
    def generate():
        rows = 0
        for _,row in ET.iterparse(io.BytesIO(xml),events=("end",)):
            if row.tag!=_M+"row":
                continue
            rows += 1
            cells, idx = {}, -1
            for cell in row.findall("m:c",_NS):
                idx = _col_index(cell.get("r")) if cell.get("r") else idx+1
                if idx in cells or idx>=MAX_COLUMNS:
                    raise ValueError("工作表存在重复或超限的列")
                kind = cell.get("t")
                value = cell.findtext("m:v","",_NS) or ""
                if kind=="e" or (cell.find("m:f",_NS) is not None and not value):
                    pos = int(row.get("r",rows))
                    ref = cell.get("r") or f"行 {pos} 列 {idx+1}"
                    warnings.setdefault(pos,[]).append(f"{ref} 公式错误或没有缓存值，已留空")
                    value = ""
                elif kind=="s":
                    if not value.isdecimal() or int(value)>=len(shared):
                        raise ValueError("XLSX 共享字符串索引无效")
                    value = shared[int(value)]
                elif kind=="inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(_M+"t"))
                elif kind in (None,"n") and cell.get("s","0") in percent_styles and value:
                    n = parse_number(value)
                    if n is not None:
                        value = format(n*100,".15g")+"%"
                cells[idx] = value
            if cells:
                yield int(row.get("r",rows)),[cells.get(i,"") for i in range(max(cells)+1)]
            row.clear()
    table = _table(generate())
    if warnings and not table["rows"]:
        raise ValueError("工作表没有可用缓存值，请先重算或粘贴为值")
    if warnings:
        table["_parse_warnings"] = warnings
        table["sheet_warning"] = f"{sum(map(len,warnings.values()))} 个公式格无效，已留空"
    return table


def parse_xlsx_bytes(data: bytes, sheet=None, selected_only=False):
    """Read only cached values; do not run macros, formulas or external links."""
    if len(data)>MAX_BYTES:
        raise ValueError("单文件上限 14 MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if (len(names)!=len(zf.infolist()) or len(names)>1024 or
                    sum(f.file_size for f in zf.infolist())>MAX_ZIP_EXPANDED):
                raise ValueError("XLSX 内部文件重复、过多或展开超过 64 MiB")
            wb = ET.fromstring(_xml_bytes(zf,"xl/workbook.xml",2**20))
            rels = ET.fromstring(_xml_bytes(zf,"xl/_rels/workbook.xml.rels",2**20))
            relmap = {rel.get("Id"):rel.get("Target","") for rel in rels if rel.get("TargetMode")!="External"}
            date1904 = any(x.get("date1904","").lower() in ("1","true") for x in wb.iter(_M+"workbookPr"))
            paths = {}
            for item in wb.iter(_M+"sheet"):
                if item.get("state","visible")!="visible":
                    continue
                rid = item.get("{"+_NS["r"]+"}id")
                path = relmap.get(rid,"")
                path = path.lstrip("/") if path.startswith("/") else "xl/"+path.removeprefix("./")
                if not path.startswith("xl/worksheets/") or path not in names or ".." in path:
                    continue
                name = item.get("name") or "Sheet"
                if name in paths or len(paths)>=64:
                    raise ValueError("工作表名称重复或超过 64 张")
                paths[name]=path
            if not paths:
                raise ValueError("没有找到可读取的可见工作表")
            if sheet and sheet not in paths:
                raise ValueError("所选工作表已变化，请重新选择")
            percent_styles = (_percent_styles(_xml_bytes(zf,"xl/styles.xml",4*2**20))
                              if "xl/styles.xml" in names else set())
            shared = []
            if "xl/sharedStrings.xml" in names:
                xml = _xml_bytes(zf,"xl/sharedStrings.xml",32*2**20)
                for _,entry in ET.iterparse(io.BytesIO(xml),events=("end",)):
                    if entry.tag!=_M+"si":
                        continue
                    if len(shared)>=MAX_CELLS:
                        raise ValueError("工作簿共享字符串过多")
                    shared.append("".join(t.text or "" for t in entry.iter(_M+"t")))
                    entry.clear()
            sheets, selected, total = {}, sheet or next(iter(paths)), 0
            for name,path in paths.items():
                if selected_only and name!=selected:
                    sheets[name] = {"headers":[],"rows":[],"date1904":date1904}
                    continue
                try:
                    table = _xlsx_table(_xml_bytes(zf,path,MAX_ZIP_EXPANDED),shared,percent_styles)
                except ValueError as err:
                    if not selected_only or sheet or len(paths)==1:
                        raise
                    # A cover sheet need not be a valid table. Let the operator choose another.
                    table = {"headers":[],"rows":[],"sheet_warning":str(err)[:256]}
                total += len(table["headers"])*len(table["rows"])
                if total>MAX_CELLS:
                    raise ValueError("工作簿单元格过多，请拆分")
                sheets[name] = {**table,"date1904":date1904}
            return sheets
    except (zipfile.BadZipFile,ET.ParseError,KeyError,RuntimeError,NotImplementedError,EOFError,OverflowError,OSError) as exc:
        raise ValueError("工作簿损坏、已加密或格式不受支持，请另存为 XLSX 或 CSV") from exc


def parse_file_bytes(filename, data: bytes, sheet=None, selected_only=False):
    lower = (filename or "").lower()
    if lower.endswith(".xls") and not lower.endswith(".xlsx"):
        raise ValueError("旧版 XLS 不支持，请另存为 XLSX 或 CSV")
    if lower.endswith(".xlsx") or data[:2] == b"PK":
        sheets = parse_xlsx_bytes(data,sheet,selected_only)
        first = sheets[sheet] if sheet else next(iter(sheets.values()))
        return {"format": "xlsx", "encoding": None, "sheets": sheets,
                "headers": first["headers"], "rows": first["rows"]}
    parsed = parse_csv_bytes(data)
    return {"format":"csv","sheets":{"csv":parsed},**parsed}


# ---------------------------------------------------------------- mapping
def _norm_header(h):
    return re.sub(r"\s+", " ", str(h or "").strip().lower())


def map_headers(headers, dataset_kind=None):
    """Return {original_header: canonical_field}, unmapped list, duplicates.
    Review datasets prefer review_title/review_body for 标题/正文."""
    alias_to_field = {}
    for field, aliases in HEADER_ALIASES.items():
        for alias in [field,*aliases]:
            alias_to_field.setdefault(_norm_header(alias), field)
    if dataset_kind and "review" in str(dataset_kind):
        alias_to_field[_norm_header("标题")] = "review_title"
        alias_to_field["title"] = "review_title"
        alias_to_field[_norm_header("星级")] = "rating"
    mapping, unmapped, seen, duplicates = {}, [], {}, []
    for h in headers or []:
        field = alias_to_field.get(_norm_header(h))
        if field is None:
            unmapped.append(h)
        elif field in seen:
            duplicates.append({"header": h, "field": field, "kept": seen[field]})
        else:
            mapping[h] = field
            seen[field] = h
    return {"mapping": mapping, "unmapped": unmapped, "duplicates": duplicates}


def parse_number(value):
    """'1,234' / '$9.99' / '12.5%' -> float (percent as fraction). '' -> None.
    Explicit 0 stays 0.0; unparseable -> None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value,bool):
        return None
    s = re.sub(r"^[\$¥￥€£]\s*","",str(value).strip())
    pct = s.endswith(("%","％"))
    if pct:
        s = s[:-1].strip()
    if not re.fullmatch(r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d{1,3})?",s):
        return None
    try:
        v = float(s.replace(",",""))
    except (ValueError,OverflowError):
        return None
    if not math.isfinite(v) or abs(v)>1e12:
        return None
    return v/100 if pct else v


def excel_serial_to_iso(serial, date1904=False):
    try:
        days = int(float(serial))
        if days<0 or (not date1904 and days in (0,60)):
            return None
        base = date(1904,1,1) if date1904 else date(1899,12,31 if days<60 else 30)
        return (base+timedelta(days=days)).isoformat()
    except (ValueError,TypeError,OverflowError):
        return None


def _date_value(value, date1904, is_xlsx):
    if is_xlsx and re.fullmatch(r"\d{1,7}(?:\.\d+)?",value):
        return excel_serial_to_iso(value,date1904)
    for fmt in ("%Y-%m-%d","%Y/%m/%d","%Y%m%d","%Y年%m月%d日","%m/%d/%Y"):
        try:
            return datetime.strptime(re.split(r"[T ]",value)[0],fmt).date().isoformat()
        except ValueError:
            pass
    return None


def row_fingerprint(row, fields=None):
    items = sorted((k, str(v).strip()) for k, v in (row or {}).items()
                   if fields is None or k in fields)
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def batch_fingerprint(provider=None, dataset_kind=None, file_bytes=None,
                      map_version=1, site=None, scope=None):
    """UNIQUE(provider,dataset,file_sha256,map_version,site,scope) identity."""
    file_sha = hashlib.sha256(file_bytes or b"").hexdigest()
    raw = json.dumps({"provider": provider, "dataset_kind": dataset_kind,
                      "file_sha256": file_sha, "map_version": map_version,
                      "site": site, "scope": scope}, sort_keys=True)
    return {"fingerprint": hashlib.sha256(raw.encode()).hexdigest(),
            "file_sha256": file_sha}


def normalize_rows(rows, mapping, dataset_kind=None, site=None, date1904=False, is_xlsx=False, row_numbers=None):
    """Never coerce invalid metrics to zero. Quarantine bad identifiers and cross-site rows."""
    valid,rejected,seen = [],[],{}
    duplicates = 0
    for offset,raw in enumerate(rows or []):
        idx = row_numbers[offset] if row_numbers else offset+2
        row, reasons = {}, []
        for header,field in mapping.items():
            value = str(raw.get(header) if raw.get(header) is not None else "").strip()
            if not value:
                continue
            if field in _NUMERIC_FIELDS:
                n = parse_number(value)
                # Exported headers such as 自然流量占比 (%) are explicitly in
                # percentage points: 1 is 1%, not a bare ratio of 1.0 (=100%).
                if n is not None and not value.endswith(("%","％")):
                    if field in _RATIOS|{"sales_mom"} and re.search(r"[%％]",header):
                        n /= 100
                    elif field=="sales_mom" and abs(n)>1:
                        row.setdefault("_parse_warnings",[]).append("sales_mom 无 % 且绝对值大于 1，单位不明，已留空")
                        continue
                    elif field in _RATIOS and 1<n<=100:
                        n /= 100
                if (n is None or (field!="sales_mom" and n<0) or (field in _INTEGERS and not n.is_integer())
                   or (field in _RATIOS and n>1) or (field=="rating" and n>5) or (field=="sales_mom" and n< -1)
                   or (field not in _RATIOS|{"sales_mom"} and value.endswith(("%","％")))):
                    row.setdefault("_parse_warnings",[]).append(f"{field}：无法识别或超范围，已留空")
                    if field=="rating" and dataset_kind in ("review","reviews"):
                        reasons.append("评论星级无效")
                else:
                    row[field]=n
            elif field in ("listed_date","review_date"):
                iso = _date_value(value,date1904,is_xlsx)
                if iso:
                    row[field]=iso
                else:
                    row.setdefault("_parse_warnings",[]).append(f"{field}：日期无法识别，已留空")
            elif field in ("asin","parent_asin","asin_1","asin_2","asin_3"):
                if not _ASIN_RE.fullmatch(value.upper()):
                    reasons.append(f"{field} 格式无效")
                row[field]=value.upper()
            elif field=="site":
                if site and value.upper()!=site:
                    reasons.append("行内站点与所选站点不符")
                row["site"]=value.upper()
            else:
                row[field]=value
        asin = row.get("asin")
        if dataset_kind in ("product","products","market") and not asin:
            reasons.append("缺少 ASIN")
        if dataset_kind in ("keyword","keywords","aba") and not row.get("keyword"):
            reasons.append("缺少关键词")
        if dataset_kind in ("review","reviews") and not row.get("review_body"):
            reasons.append("缺少评论正文")
        if dataset_kind=="poe" and not row.get("niche") and not row.get("keyword"):
            reasons.append("缺少细分市场或搜索词")
        if not dataset_kind and not any(row.get(k) for k in ("asin","keyword","niche","review_body")):
            reasons.append("未找到商品、关键词、细分市场或评论正文")
        if reasons:
            rejected.append({"source_row":idx,"reasons":reasons})
            continue
        if site:
            row["site"] = str(site).upper()
        fp = row_fingerprint({k: v for k, v in row.items()
                              if not k.startswith("_")})
        row["_fingerprint"] = fp
        row["_source_row"] = idx
        if fp in seen:
            duplicates += 1
            continue
        seen[fp] = idx
        valid.append(row)
    return {"rows": valid, "rejected": rejected, "duplicate_count": duplicates}


def import_preview(filename, data: bytes, provider=None, dataset_kind=None,
                   site=None, map_version=3, sheet=None):
    """Parse + map + dedupe preview. Same bytes+provider+dataset+site ->
    same batch fingerprint, so re-import is idempotent at the caller."""
    site = valid_site(site)
    if dataset_kind not in (None,"product","products","market","keyword","keywords","aba","poe","reviews","review"):
        raise ValueError("不支持的数据类型")
    parsed = parse_file_bytes(filename,data,sheet,selected_only=True)
    sheets = parsed["sheets"]
    if sheet and sheet not in sheets:
        raise ValueError("工作表已变化，请重新预览")
    chosen = sheet or next(iter(sheets),None)
    part = sheets.get(chosen, {"headers": [], "rows": []})
    mapped = map_headers(part["headers"], dataset_kind)
    fields = set(mapped["mapping"].values())
    if not dataset_kind:
        dataset_kind = ("poe" if "niche" in fields and "asin" not in fields else
                        "keyword" if "keyword" in fields else "product")
    normalized = normalize_rows(part["rows"],mapped["mapping"],dataset_kind,site,
                                part.get("date1904",False),parsed["format"]=="xlsx",part.get("row_numbers"))
    for row in normalized["rows"]:
        issues = part.get("_parse_warnings",{}).get(row["_source_row"])
        if issues:
            row.setdefault("_parse_warnings",[]).extend(issues)
    # Re-importing a legacy file with previously ignored risk columns must recover those values.
    if any(field in SCREENING_FIELDS for field in mapped["mapping"].values()):
        map_version = str(map_version) + "-screen1"
    batch = batch_fingerprint(provider, dataset_kind, data, map_version, site,
                              scope=chosen)
    return {"format": parsed["format"], "encoding": parsed.get("encoding"),
            "sheet":chosen,"sheet_names":list(sheets),"sheet_warning":part.get("sheet_warning"),"dataset_kind":dataset_kind,
            "warning_rows":sum(bool(r.get("_parse_warnings")) for r in normalized["rows"]),
            "headers": part["headers"], "mapping": mapped["mapping"],
            "unmapped_headers": mapped["unmapped"],
            "duplicate_headers": mapped["duplicates"],
            "rows": normalized["rows"], "rejected": normalized["rejected"],
            "total_rows": len(part["rows"]),
            "valid_rows": len(normalized["rows"]),
            "rejected_rows": len(normalized["rejected"]),
            "duplicate_rows": normalized["duplicate_count"],
            "preview_rows": normalized["rows"][:20], **batch}


# ---------------------------------------------------------------- export safety
def formula_safe_cell(value):
    return "" if value is None else csv_safe_cell(value)


def rows_to_csv_safe(rows, fields=None):
    rows = list(rows or [])
    fields = fields or (list(rows[0].keys()) if rows else [])
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([formula_safe_cell(f) for f in fields])
    for row in rows:
        writer.writerow([formula_safe_cell(row.get(f, "")) for f in fields])
    return buf.getvalue()
