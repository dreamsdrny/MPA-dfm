"""BOM 合同 v1: 一行一个位号, UTF-8 CSV 或 Excel (.xlsx), 同一套列别名与校验。

合同字段见 ``FIELDS``。ERP/PLM/Cadence 导出的表头通过 ``ALIASES`` 归一化,
例如 ``Part Reference`` -> refdes, ``PCB Footprint`` -> footprint, ``IPN`` -> part_number。

Excel 会先在表头区(前 60 行)找"含位号列"的那一行, 再逐行读取 —— Cadence 的
``Bill Of Materials`` 报表前面常有修订号、页码、横线分隔行, 也能直接导入。
CSV 默认保持严格口径(数量不符/位号重复直接报错); Excel 按真实表格的容忍度处理,
把数量不符、空位号、重复位号、未展开的位号范围收进 ``warnings`` 供核对报告使用。
主工作台使用 strict="audit"：有界展开明确范围，保存数量和重复证据，不冒充已核实。
"""
import csv
import os
import re

MAX_BOM_BYTES = 32 * 1024 * 1024
MAX_BOM_ROWS = 100_000
MAX_BOM_COLUMNS = 128
MAX_BOM_CELLS = 2_000_000
MAX_CELL_CHARS = 32_000
MAX_SHEETS = 16
MAX_XLSX_EXPANDED = 128 * 1024 * 1024


def _bounded_row(cells, budget):
    from src.infrastructure.cancellation import checkpoint
    checkpoint()
    if len(cells) > MAX_BOM_COLUMNS:
        raise ValueError("BOM列数超过预算")
    budget[0] += len(cells)
    if budget[0] > MAX_BOM_CELLS:
        raise ValueError("BOM单元格总数超过预算")
    if any(isinstance(v, str) and len(v) > MAX_CELL_CHARS for v in cells):
        raise ValueError("BOM单元格文字超过预算")
    return list(cells)

FIELDS = ("refdes", "part_number", "value", "footprint", "description", "manufacturer",
          "manufacturer_part_number", "side", "dnp", "category", "height_mm", "body_length_mm", "body_width_mm",
          "global_mark", "tooling_hole", "test_point", "body_confirmed")
FIELDS += ("body_origin_centered",)
FIELDS += ("smd", "expected_pin_count")
FIELDS += ("pth", "mounting_hole", "mounting_sides", "thermal_pair_confirmed")
FIELDS += ("sourcing_role",)
FIELDS += ("object_role",)
FIELDS += ("customer_part_number",)
CONTRACT = "bom-csv-v1"

# 归一化后(小写/空白合并)的表头别名 -> 合同字段
ALIASES = {
    "object role": "object_role", "对象类型": "object_role", "器件类型": "object_role",
    "sourcing role": "sourcing_role", "主副": "sourcing_role", "主次": "sourcing_role", "主副料": "sourcing_role",
    "料源": "sourcing_role", "替代标识": "sourcing_role",
    "part": "value",
    "pth": "pth", "通孔元件": "pth",
    "mounting hole": "mounting_hole", "螺丝孔": "mounting_hole", "安装孔": "mounting_hole",
    "mounting sides": "mounting_sides", "螺丝孔检查面": "mounting_sides",
    "thermal pair confirmed": "thermal_pair_confirmed", "两焊端热配对已确认": "thermal_pair_confirmed",
    "smd": "smd", "表贴": "smd", "贴装类型 smd": "smd",
    "expected pin count": "expected_pin_count", "实体引脚数": "expected_pin_count",
    "category": "category", "package category": "category", "封装类别": "category",
    "height mm": "height_mm", "height": "height_mm", "高度 mm": "height_mm", "器件高度": "height_mm",
    "body length mm": "body_length_mm", "本体长 mm": "body_length_mm",
    "body width mm": "body_width_mm", "本体宽 mm": "body_width_mm",
    "global mark": "global_mark", "全局 mark": "global_mark", "全局基准点": "global_mark",
    "tooling hole": "tooling_hole", "定位孔": "tooling_hole",
    "test point": "test_point", "测试点": "test_point",
    "body confirmed": "body_confirmed", "本体尺寸已确认": "body_confirmed",
    "body origin centered": "body_origin_centered", "原点为本体中心": "body_origin_centered",
    # 位号
    "refdes": "refdes", "ref des": "refdes", "ref": "refdes",
    "reference": "refdes", "references": "refdes",
    "reference designator": "refdes", "reference designators": "refdes",
    "designator": "refdes", "designators": "refdes",
    "part reference": "refdes", "part references": "refdes", "part ref": "refdes",
    "component": "refdes", "component name": "refdes", "symbol": "refdes",
    "位号": "refdes", "元件位号": "refdes", "元件编号": "refdes", "器件位号": "refdes",
    # 料号
    "part number": "part_number", "partnumber": "part_number", "part no": "part_number",
    "cpn": "customer_part_number", "customer part number": "customer_part_number", "客户料号": "customer_part_number",
    "pn": "part_number", "ipn": "part_number", "internal part number": "part_number",
    "item part number": "part_number",
    "料号": "part_number", "物料编码": "part_number", "物料号": "part_number",
    "内部料号": "part_number", "零件号": "part_number", "物料编号": "part_number",
    # 值
    "value": "value", "val": "value", "参数值": "value", "规格值": "value", "值": "value",
    # 封装
    "footprint": "footprint", "pcb footprint": "footprint", "package": "footprint",
    "package name": "footprint", "封装": "footprint", "封装名": "footprint",
    "pcb封装": "footprint",
    # 厂商料号
    "mpn": "manufacturer_part_number", "mfr part number": "manufacturer_part_number",
    "mfr pn": "manufacturer_part_number", "manufacturer pn": "manufacturer_part_number",
    "manufacturer part number": "manufacturer_part_number",
    "厂商料号": "manufacturer_part_number", "制造商料号": "manufacturer_part_number",
    "规格型号": "manufacturer_part_number",
    # 厂商
    "manufacturer": "manufacturer", "mfr": "manufacturer", "vendor": "manufacturer",
    "厂商": "manufacturer", "制造商": "manufacturer", "品牌": "manufacturer",
    # 描述
    "description": "description", "desc": "description", "描述": "description",
    "说明": "description", "物料描述": "description",
    # 面别
    "side": "side", "layer": "side", "board side": "side", "面别": "side", "面": "side",
    "贴装面": "side",
    # 不贴
    "dnp": "dnp", "do not populate": "dnp", "do not fit": "dnp", "not fitted": "dnp",
    "no fit": "dnp", "不贴": "dnp", "不焊接": "dnp", "不上件": "dnp",
    # 数量
    "quantity": "quantity", "qty": "quantity", "count": "quantity", "数量": "quantity",
    "用量": "quantity",
}

# 已知但不需要保留的列: 不算"未知列", 避免报告里出现一堆无关提示
IGNORED = {
    "item", "item no", "no", "序号", "schematic page", "page", "sheet", "图纸",
    "原理图页", "remark", "remarks", "备注", "unit", "单位", "rohs", "packing",
    "包装", "供货形式", "designator prefix",
}

# 一个单元格里用逗号/分号/斜杠/竖线/空白列出多个位号
_REF_SPLIT_RE = re.compile(r"[,;/|\s]+")
# R1-R4 这类范围写法: 合同不展开, 报告里提示人工确认
_REF_RANGE_RE = re.compile(r"^[A-Za-z]{1,4}\d{1,5}\s*[-~]\s*[A-Za-z]{0,4}\d{1,5}$")
_TRIM_RE = re.compile(r"[\s_\-./()（）:：]+")


def _key(raw) -> str:
    """表头归一化: 去空白/下划线/标点, 合并空格, 转小写。"""
    return _TRIM_RE.sub(" ", str(raw or "")).strip().lower()


def _cell_text(value) -> str:
    """单元格 -> 文本; Excel 里数量常是 1.0, 转成 '1' 而不是 '1.0'。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Y" if value else "N"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _normalize_side(value):
    up = str(value or "").strip().upper()
    if up in ("T", "TOP", "TOP SIDE", "TOP_LAYER", "顶面"):
        return "TOP"
    if up in ("B", "BOTTOM", "BOT SIDE", "BOTTOM_LAYER", "底面"):
        return "BOTTOM"
    return up


def _normalize_dnp(value):
    if isinstance(value, bool):
        return value
    up = str(value or "").strip().upper()
    if up in ("1", "Y", "YES", "TRUE", "DNP", "不贴", "是"):
        return True
    if up in ("0", "N", "NO", "FALSE", "", "贴", "否"):
        return False
    return up


def _parse_quantity(text):
    """数量列 -> int; 空的或不是数字返回 None (由上层决定报错还是提示)。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return int(value) if value.is_integer() and value >= 0 else None


def _split_refs(text):
    return [ref for ref in (part.strip() for part in _REF_SPLIT_RE.split(str(text or "")))
             if ref]


def _audit_refs(text):
    """Expand only unambiguous ascending same-prefix ranges, with a hard cap."""
    text = re.sub(r"([A-Za-z]{1,4}\d{1,5})\s*([-~])\s*([A-Za-z]{0,4}\d{1,5})", r"\1\2\3", text)
    refs = []
    for token in _split_refs(text):
        match = re.fullmatch(r"([A-Za-z]{1,4})(\d{1,5})[-~]([A-Za-z]{0,4})(\d{1,5})", token)
        if match:
            prefix, first, other, last = match.groups()
            start, end = int(first), int(last)
            if other and other.upper() != prefix.upper() or end < start:
                raise ValueError("BOM位号范围必须同前缀且升序："+token)
            if end-start+1 > 10000 or len(refs)+end-start+1 > MAX_BOM_ROWS:
                raise ValueError("BOM位号范围展开超过预算")
            width = len(first) if first.startswith("0") else 0
            refs.extend(prefix+str(i).zfill(width) for i in range(start, end+1))
        else:
            refs.append(token)
    return refs


def _column_map(header_cells):
    """表头 -> ({列序号: 字段}, [未识别列原文], {原文: 字段})。"""
    mapping, unknown, columns = {}, [], {}
    for index, raw in enumerate(header_cells):
        text = _cell_text(raw)
        if not text:
            continue
        name = ALIASES.get(_key(text))
        if name is None:
            if _key(text) not in IGNORED:
                unknown.append(text)
            continue
        columns[text] = name
        if name in mapping.values():
            raise ValueError("BOM同义表头重复/歧义："+text+" → "+name)
        mapping[index] = name
    return mapping, unknown, columns


def _detect_header(matrix, scan=60, min_score=1):
    """在表头区找最像表头的一行: 必须含位号列, 取识别字段最多的一行。"""
    best = None
    for index, cells in enumerate(matrix[:scan]):
        if not cells:
            continue
        # Ordinary data rows can contain words that are column aliases. Only
        # candidate headers should trigger the duplicate-column contract.
        if not any(ALIASES.get(_key(_cell_text(cell)))=="refdes" for cell in cells):
            continue
        mapping, unknown, columns = _column_map(cells)
        fields = set(mapping.values())
        if "refdes" not in fields or len(fields) < min_score:
            continue
        if best is None or len(fields) > len(best[1]):
            best = (index, mapping, unknown, columns)
    return best


def _cell(matrix, row_index, col_index):
    row = matrix[row_index]
    return _cell_text(row[col_index]) if col_index < len(row) else ""


def _extract_rows(matrix, header_index, mapping, strict, warnings, stats):
    """按表头映射把数据行展开成"一行一个位号"。"""
    audit = strict == "audit"
    by_field = {}
    for index, name in mapping.items():
        by_field.setdefault(name, index)
    rows, seen = [], {}
    range_seen = []
    for offset in range(header_index + 1, len(matrix)):
        cells = matrix[offset]
        if not cells or not any(_cell_text(cell) for cell in cells):
            stats["skipped_empty"] += 1
            continue
        values = {field: _cell(matrix, offset, index)
                  for field, index in by_field.items()}
        # Some engineering BOMs put 主/次/副 in unheaded trailing columns.
        # These describe alternate SOURCING, not board side or DNP.
        roles={"主":"primary","主料":"primary","主供":"primary","primary":"primary",
               "次":"alternate","副":"alternate","次料":"alternate","副料":"alternate","alternate":"alternate"}
        candidates=[(by_field["sourcing_role"],values.get("sourcing_role",""))] if "sourcing_role" in by_field else []
        candidates += [(i,_cell_text(v)) for i,v in enumerate(cells) if i>max(mapping,default=-1) and i not in mapping]
        marked=[(i,v,roles[v.lower()]) for i,v in candidates if v.lower() in roles]
        if len({role for _,_,role in marked})>1:
            raise ValueError(f"BOM 第{offset+1}行主副标识冲突")
        if marked:
            index,marker,role=marked[0]
            values["sourcing_role"]=role

        ref_cell = values.get("refdes", "")
        from src.domain.bom_scope import nonplacement_reason
        scope = nonplacement_reason(values)
        refs = _audit_refs(ref_cell) if audit else _split_refs(ref_cell)
        if not refs:
            if scope:
                stats.setdefault("nonplacement_rows", []).append(dict(values, source_row=offset+1,
                    placement_applicable=False, scope_reason=scope, location_status="无板上位置，不适用"))
                continue
            stats["skipped_no_refdes"] += 1
            if ref_cell or audit:
                warnings.append(f"第 {offset + 1} 行位号为空, 已跳过")
            continue
        if not audit and any(_REF_RANGE_RE.match(ref) for ref in refs):
            range_seen.extend(ref for ref in refs if _REF_RANGE_RE.match(ref))
        quantity = _parse_quantity(values.get("quantity", ""))
        if audit:
            raw_qty = values.get("quantity", "")
            quantity_state = "not_applicable" if scope else "missing" if not raw_qty else "invalid" if quantity is None else "conflict" if quantity != len(refs) else "confirmed"
            stats.setdefault("quantity_checks", []).append(dict(source_row=offset+1, refdes_text=ref_cell,
                declared=quantity, raw_quantity=raw_qty, expanded_count=len(refs), status=quantity_state))
            if quantity_state == "invalid":
                warnings.append(f"第 {offset+1} 行数量无效：{raw_qty}")
        if not scope and quantity is not None and quantity != len(refs):
            message = f"第 {offset + 1} 行数量 {quantity} 与位号数 {len(refs)} 不一致"
            if strict and not audit:
                raise ValueError("BOM " + message + " (" + ref_cell + ")")
            warnings.append(message + ", 按位号列展开")
        for ref in refs:
            from src.infrastructure.cancellation import checkpoint
            checkpoint()
            if len(rows) >= MAX_BOM_ROWS:
                raise ValueError("BOM展开位号数量超过预算")
            row = {key: (ref if key == "refdes" else values.get(key, "")) for key in FIELDS}
            row["side"] = _normalize_side(row["side"])
            row["dnp"] = _normalize_dnp(row["dnp"])
            row["dnp_explicit"] = "dnp" in by_field and bool(str(values.get("dnp", "")).strip())
            if audit:
                row.update(source_row=offset+1, quantity=quantity, quantity_state=quantity_state, quantity_column_present="quantity" in by_field)
            if marked:
                row.update(sourcing_marker=marker,sourcing_marker_column=index+1,source_row=offset+1)
            if ref.upper() in seen:
                previous=seen[ref.upper()]
                prior_role=previous.get("sourcing_role")
                current_role=row.get("sourcing_role")
                if {prior_role,current_role}=={"primary","alternate"}:
                    primary,alternative=(previous,row) if prior_role=="primary" else (row,previous)
                    if primary is row:
                        rows[rows.index(previous)]=row
                        seen[ref.upper()]=row
                    primary.setdefault("alternatives",[]).append(alternative)
                    stats["alternate_records"]=stats.get("alternate_records",0)+1
                    continue
                message = f"第 {offset + 1} 行位号重复: {ref}"
                if strict and not audit:
                    raise ValueError("BOM 位号重复: " + ref)
                warnings.append(message + ", 已保留首次出现")
                stats.setdefault("duplicate_refdes", []).append(ref)
                if audit:
                    previous["duplicate_refdes"] = True
                    previous.setdefault("duplicate_records", []).append(dict(row))
                    stats.setdefault("duplicate_records", []).append(dict(row))
                continue
            seen[ref.upper()]=row
            rows.append(row)
    unresolved=[r["refdes"] for r in rows if r.get("sourcing_role")=="alternate"]
    if unresolved:
        raise ValueError("BOM 只有副/次料而没有明确主料："+", ".join(unresolved[:20]))
    if range_seen:
        warnings.append("位号范围写法未展开(按单个位号处理): " + "、".join(range_seen[:5]))
    stats["refdes_count"] = len(rows)
    return rows


def _xlsx_matrix(path):
    """读 Excel 的所有工作表, 返回 [(工作表名, 矩阵)]。"""
    import zipfile
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 4096 or sum(r.file_size for r in entries) > MAX_XLSX_EXPANDED or any(r.file_size > MAX_XLSX_EXPANDED // 2 for r in entries):
                raise ValueError("BOM Excel解压内容超过预算")
    except zipfile.BadZipFile as exc:
        raise ValueError("无法打开 Excel：BOM文件不是有效工作簿") from exc
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - 打包版已内置 openpyxl
        raise ValueError("读取 .xlsx 需要 openpyxl 库: " + str(exc)) from exc
    try:
        workbook = openpyxl.load_workbook(path, data_only=True, read_only=True, keep_links=False)
    except Exception as exc:  # 坏文件/加密/非 zip 都归为可读的错误信息
        raise ValueError(f"无法打开 Excel ({os.path.basename(os.fspath(path))}): {exc}") from exc
    sheets = []
    budget = [0]
    try:
        if len(workbook.worksheets) > MAX_SHEETS:
            raise ValueError("BOM工作表数量超过预算")
        for sheet in workbook.worksheets:
            if (sheet.max_row or 0) > MAX_BOM_ROWS or (sheet.max_column or 0) > MAX_BOM_COLUMNS:
                raise ValueError("BOM Excel行列维度超过预算")
            matrix = []
            for row in sheet.iter_rows(values_only=True):
                if len(matrix) >= MAX_BOM_ROWS:
                    raise ValueError("BOM行数超过预算")
                matrix.append(_bounded_row(row, budget))
            sheets.append((sheet.title, matrix))
    finally:
        workbook.close()
    return sheets


def _csv_matrix(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        sample = handle.read(4096)
        handle.seek(0)
        delimiter = "\t" if sample.count("\t") > sample.count(",") else (
            "," if sample.count(",") >= sample.count(";") else ";")
        rows, budget = [], [0]
        for row in csv.reader(handle, delimiter=delimiter):
            if len(rows) >= MAX_BOM_ROWS:
                raise ValueError("BOM行数超过预算")
            rows.append(_bounded_row(row, budget))
        return rows


def read_bom(path, strict=None):
    from src.infrastructure.isolated import isolated_call
    return isolated_call(__name__, "_read_bom", (path, strict))


def _read_bom(path, strict=None):
    """读 BOM, 返回行、表头识别结果与数据质量提示。

    返回 ``{"contract", "format", "sheet", "header_row", "rows", "warnings",
    "columns", "unmapped", "stats", "part_numbers"}``;
    完全读不出位号时抛 ``ValueError``。``strict`` 为 None 时按格式取默认口径:
    CSV 严格(数量不符/位号重复报错), Excel 宽容(收进 warnings), 因为真实 Excel
    BOM 常带分隔行、汇总行和少量笔误, 这些正是核对要报告的内容。
    """
    target = os.fspath(path)
    if os.path.getsize(target) > MAX_BOM_BYTES:
        raise ValueError("BOM文件超过32MiB预算")
    suffix = os.path.splitext(target)[1].lower()
    warnings, stats = [], {"skipped_empty": 0, "skipped_no_refdes": 0,
                           "refdes_count": 0, "header_row": None}
    best = None
    if suffix in (".xlsx", ".xlsm"):
        for sheet_name, matrix in _xlsx_matrix(target):
            found = _detect_header(matrix, min_score=2)
            if found and (best is None or len(found[1]) > len(best[1][1])):
                best = (found, matrix, "xlsx", sheet_name)
    elif suffix in (".csv", ".tsv", ".txt"):
        matrix = _csv_matrix(target)
        found = _detect_header(matrix, min_score=1)
        if found:
            best = (found, matrix, "csv", "")
    else:
        raise ValueError("不支持的 BOM 格式: " + (suffix or target) + " (支持 .csv / .xlsx)")

    if not best:
        raise ValueError("BOM 必须包含 refdes/Reference/Designator/Part Reference/位号列")
    (header_index, mapping, unknown, columns), matrix, fmt, sheet = best
    stats["header_row"] = header_index + 1
    strict = (fmt == "csv") if strict is None else strict if strict == "audit" else bool(strict)
    rows = _extract_rows(matrix, header_index, mapping, strict, warnings, stats)
    if not rows and not stats.get("nonplacement_rows"):
        raise ValueError("BOM 没有读到任何位号 (表头行 " + str(header_index + 1) + ")")
    part_numbers = sorted({str(row.get("part_number") or "").strip().upper()
                           for row in rows if str(row.get("part_number") or "").strip()})
    return {
        "contract": CONTRACT, "format": fmt, "sheet": sheet,
        "header_row": header_index + 1, "rows": rows, "warnings": warnings,
        "columns": columns, "unmapped": unknown, "stats": stats,
        "nonplacement_rows": stats.get("nonplacement_rows", []),
        "part_numbers": part_numbers,
    }


def import_bom(path, strict=None):
    """读取 BOM 行 (兼容旧接口); 需要质量提示时用 ``read_bom``。"""
    return read_bom(path, strict=strict)["rows"]


def export_bom(path, rows, *, spreadsheet_safe=True):
    rows = list(rows)
    seen = set()
    for row in rows:
        ref = str(row.get("refdes") or "").strip()
        if not ref or "," in ref or ";" in ref:
            raise ValueError("导出 BOM 的每行必须包含且仅包含一个位号")
        if ref.upper() in seen:
            raise ValueError("BOM 位号重复: " + ref)
        seen.add(ref.upper())
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        from src.csv_safety import SafeDictWriter
        writer_type = SafeDictWriter if spreadsheet_safe else csv.DictWriter
        writer = writer_type(f, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row,dnp="" if row.get("dnp_explicit") is False else row.get("dnp", "")))
            for alt in row.get("alternatives",[]):
                writer.writerow(dict(alt,sourcing_role="alternate",dnp="" if alt.get("dnp_explicit") is False else alt.get("dnp","")))
