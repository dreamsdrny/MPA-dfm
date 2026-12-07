"""Reproducible Excel/YAML completeness and rule implementation matrix."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import openpyxl
    from src.dfm_engine import load_capability_db,capability_fingerprint
    from src.domain.capability_inspection import rules_for
    from tools.convert_hongban_survey import convert
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook",type=Path)
    parser.add_argument("--out",type=Path,default=ROOT/"output/hongban/audit")
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    source_before=hashlib.sha256(args.workbook.read_bytes()).hexdigest()
    db=load_capability_db()
    rebuilt=convert(args.workbook,db)
    assert rebuilt==db,"YAML differs from deterministic transcription of original workbook"
    wb=openpyxl.Workbook();ws=wb.active;ws.title="硬板逐行覆盖"
    ws.append(["等级","工作表","原表行","分类","原表项","YAML路径","原表能力值","检查方式","待板厂确认参考值","数值分支数","所需输入字段","条件字段","说明"])
    counts={}
    for level in ("standard","automotive","extreme"):
        rules=db["board_types"]["rigid"][level]["inspection_rules"]
        counts[level]=dict(total=len(rules),numeric=sum(r["mode"]=="numeric" for r in rules.values()),
            evidence=sum(r["mode"]=="evidence" for r in rules.values()),reference=sum(r["reference_only"] for r in rules.values()))
        for path,rule in rules.items():
            criteria=rule["criteria"]
            fields=list(dict.fromkeys(s["field"]+"/"+s["unit"] for s in criteria))
            conditions=list(dict.fromkeys([k for s in criteria for k in s.get("when",{})]+list(rule.get("selector",{}))))
            ws.append([level,rule["source_sheet"],rule["source_row"],rule["category"],rule["label"],path,str(rule["source_value"]),
                "数值/枚举/条件自动比较" if rule["mode"]=="numeric" else "报告/协议证据核查（需人工复核）",
                "是" if rule["reference_only"] else "否",len(criteria),"；".join(fields),"；".join(conditions),rule.get("note","")])
    ws.freeze_panes="A2";ws.auto_filter.ref=ws.dimensions
    for col in ws.columns:ws.column_dimensions[col[0].column_letter].width=24
    sheet=wb.create_sheet("软板既有项")
    sheet.append(["等级","路径","检查方式","字段/单位","说明"])
    for level in ("standard","extreme"):
        for path,rule in rules_for(db["board_types"]["flex"][level]).items():
            sheet.append([level,path,rule["mode"],str(rule["criteria"]),rule["required_data"]])
    wb.save(args.out/"红板Excel_YAML_软件覆盖核查.xlsx");wb.close()
    assert hashlib.sha256(args.workbook.read_bytes()).hexdigest()==source_before
    # Empty templates deliberately contain no invented production measurements.
    from src.domain.capability_inspection import rules_for
    templates={}
    for level in ("standard","automotive","extreme"):
        entries=[]
        for path,rule in db["board_types"]["rigid"][level]["inspection_rules"].items():
            values={s["field"]:dict(value=None,unit=s["unit"]) for s in rule["criteria"]}
            row=dict(capability_path=path,confirmed=False,source="",scope="",values=values,context={},
                _label=rule["label"],_criteria=deepcopy(rule["criteria"]),_selector=deepcopy(rule.get("selector",{})),
                _note=rule.get("note", ""))
            if rule["mode"]=="evidence":row["assessment"]=dict(conforms=None,acceptance_criteria="",report_id="")
            if rule["reference_only"]:row.update(supplier_confirmed=False,approval_source="")
            entries.append(row)
        templates[level]=dict(capability_inputs=entries,_instructions="仅保留本板实际提供的项；填写真实值及依据并confirmed:true。空模板不可直接当实测导入。")
        (args.out/f"capability_inputs_{level}.template.json").write_text(json.dumps(templates[level],ensure_ascii=False,indent=2),encoding="utf-8")
    output=dict(valid=True,source=str(args.workbook),source_sha256=source_before,rule_sha256=capability_fingerprint(),
        exact_workbook_transcription=True,counts=counts,main_sheet_rows=209,quick_checklist_rows=21,
        anomalies=["Excel时间01:01、12:01、18:01待确认比值及定义","5%%/3%%/2%%未猜百分比或千分比", "新增/补充项是参考而非已确认板厂能力", "双85%不是完整温循/CAF测试合同", "快速核对表和主表冲突保留出处不互相覆盖"],
        scope="数值检查与证据核查全部有入口；证据真伪、SI/PI仿真、制造实测不能由BRD/Gerber证明")
    (args.out/"audit.json").write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(output,ensure_ascii=False,indent=2))


if __name__=="__main__":main()
