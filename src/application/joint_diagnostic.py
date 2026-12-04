"""Synthetic electrical acceptance callable inside the authorized frozen EXE."""


def joint_acceptance():
    from src.domain.pcb_joint import analyze_joint
    from shapely.geometry import Point, box
    from shapely.ops import unary_union
    rows = [dict(refdes="U1", pin=str(i+1), x_mm=x, y_mm=y, net=net, kind="PIN", access_layer=1)
            for i, (x, y, net) in enumerate(((0, 0, "A"), (4, 0, "B"), (0, 4, "A")))]
    checks = {}
    for name, shape, expected in (("short", box(-.5, -.5, 4.5, 4.5), "joint_net_short"),
                                  ("open", unary_union([Point(r["x_mm"], r["y_mm"]).buffer(.5) for r in rows]), "joint_net_open")):
        declaration = dict(board_id="SYNTHETIC", revision="A", source="generated acceptance", logical_complete=True)
        sources = [dict(id="odb", kind="odb", path="synthetic.zip", fingerprints=[], declaration=declaration,
                        data=dict(component_records=[dict(refdes="U1", pins=rows)], copper_layer_count=1,
                                  films=[dict(name="top", role="copper", copper_index=1, status="parsed", records=[], geometry_wkb=shape.wkb_hex)])),
                   dict(id="ipc", kind="ipc356", path="synthetic.ipc", fingerprints=[], declaration=declaration, data=dict(rows=rows, warnings=[]))]
        result = analyze_joint(sources, dict(connectivity=dict(source="fixture complete", geometry_complete=True, barrels_complete=True, net_ties_complete=True)))
        checks[name] = any(r["rule"] == expected and r["status"] == "fail" for r in result["checks"])
        checks[name+"_mapping"] = any(r["kind"] == "terminal_copper" for r in result["object_mappings"])
    from src.application.version import BUILD_ID
    checks.update(_parsed_joint_acceptance())
    return dict(valid=all(checks.values()), checks=checks, build_id=BUILD_ID,
                scope="generated joint copper/IPCs acceptance, not real-board manufacturing release")


def _parsed_joint_acceptance():
    """Exercise actual ODB/Gerber/BOM/IPC readers and the application use case."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from zipfile import ZipFile
    from gerbonara.ipc356 import Netlist, TestRecord, PadType
    from gerbonara.cam import FileSettings
    from gerbonara.utils import MM
    from src.application.pcb_import_plan import plan_inputs, import_plan
    from src.application.qt_workbench import analyze_source
    from src.infrastructure.snapshots import capture_sources
    with TemporaryDirectory(prefix="eq-joint-acceptance-") as temporary:
        root = Path(temporary)
        inputs = root/"inputs";inputs.mkdir()
        odb = inputs/"board.zip"
        points = [(0,0,"A"),(4,0,"B"),(0,4,"A")]
        matrix = "STEP {\nNAME=pcb\n}\n"+"".join(f"LAYER {{\nROW={i}\nCONTEXT=BOARD\nTYPE={kind}\nNAME={name}\nPOLARITY=POSITIVE\nSIDE=TOP\n}}\n" for i,(kind,name) in enumerate((("COMPONENT","comp_+_top"),("SIGNAL","top"),("SIGNAL","bottom")),1))
        eda = "UNITS=MM\nLYR top\nNET A\nSNT TOP T 0 0\nFID C 0 0\nSNT TOP T 2 0\nFID C 0 2\nNET B\nSNT TOP T 1 0\nFID C 0 1\nPKG CHIP 0 0 0 1 1\n"
        components = "U MM\n"+"".join(f"CMP 0 {x} {y} 0 N R{i+1} PART\nTOP 0 {x} {y} 0 N {0 if net == 'A' else 1} 0 1\n" for i,(x,y,net) in enumerate(points))
        features = "U MM\nF 3\n$0 r1000\n"+"".join(f"P {x} {y} 0 P 0 8 0\n" for x,y,_ in points)
        with ZipFile(odb,"w") as archive:
            for name,content in {"job/matrix/matrix":matrix,"job/misc/info":"ODB_VERSION_MAJOR=8\n", "job/steps/pcb/eda/data":eda,
                "job/steps/pcb/layers/comp_+_top/components":components,"job/steps/pcb/layers/top/features":features,
                "job/steps/pcb/layers/bottom/features":features}.items():
                archive.writestr(name,content)
        gerber = inputs/"films.zip"
        with ZipFile(gerber,"w") as archive:
            for index in (1,2):
                content = f"%FSLAX46Y46*%\n%MOMM*%\n%TF.FileFunction,Copper,L{index},{'Top' if index == 1 else 'Bot'}*%\n%ADD10C,1.0*%\nD10*\n"+"".join(f"X{int(x*1000000)}Y{int(y*1000000)}D03*\n" for x,y,_ in points)+"M02*\n"
                archive.writestr("top.gbr" if index == 1 else "bottom.gbr",content)
        bom = inputs/"bom.csv"
        bom.write_text("refdes,footprint,part_number,side\n"+"".join(f"R{i+1},CHIP,PN,TOP\n" for i in range(3)),encoding="utf-8")
        ipc = inputs/"netlist.ipc"
        doc = Netlist(test_records=[TestRecord(pad_type=PadType.SMD_PAD,net_name=net,ref_des="R"+str(i+1),pin_num="1",x=x,y=y,w=1,h=1,access_layer=1,unit=MM) for i,(x,y,net) in enumerate(points)])
        for row in doc.test_records:
            row.leftover = ""  # upstream writer dataclass spelling
        doc.save(ipc,settings=FileSettings(unit=MM))
        with ipc.open("a") as stream:
            stream.write("\n999\n")
        before = capture_sources([odb,gerber,bom,ipc])
        batch = import_plan(plan_inputs([odb,gerber,bom,ipc]))
        declarations = []
        for snapshot in before:
            entry = dict(path=snapshot["path"],sha256=snapshot["sha256"],board_id="SYNTHETIC",revision="A",source="generated acceptance")
            if Path(snapshot["path"]) == odb:
                entry["step"] = "pcb"
            if Path(snapshot["path"]) == gerber:
                entry["control_points"] = [dict(id=str(i),x_mm=x,y_mm=y,target_x_mm=x,target_y_mm=y) for i,(x,y,_) in enumerate(points)]
            if Path(snapshot["path"]) == ipc:
                entry["logical_complete"] = True
            declarations.append(entry)
        settings = dict(factory="hongban",board_type="rigid",level="standard",design=dict(copper_um=None),
                        options=dict(joint_analysis=dict(schema_version=1,sources=declarations)),
                        output_dir=str(root/"output"),supplements=batch["supplements"],multi_source=True,
                        bom_sources=batch["bom"]["input_fingerprints"])
        payload = analyze_source(batch["primary"],settings,str(bom))
        joint = payload["result"]["joint_analysis"]
        from src.application.reports import export_report
        from openpyxl import load_workbook
        report = root/"joint_acceptance.xlsx"
        export_report("pcb",report,pcb=payload["result"],board_meta=dict(report_layout="concise",report_style="delivery_v3"))
        book = load_workbook(report,read_only=True)
        try:
            report_ok = {"联合来源身份","联合来源配准","联合分析核对","跨文件对象映射","联合厂商能力"} <= set(book.sheetnames)
        finally:
            book.close()
        return dict(parsed_four_format_sources=len(joint["sources"]) == 4,
                    parsed_rigid_registration=all(r["status"] == "verified" and r["product_status"] == "verified" for r in joint["registrations"]),
                    parsed_copper_equivalence=bool(joint["copper_comparisons"]) and all(r["status"] == "pass" for r in joint["copper_comparisons"]),
                    parsed_ipc_two_copper_runs=len(joint["electrical"]) == 2,
                    parsed_open_candidates=any(c["rule"] == "joint_net_open" for c in joint["checks"]),
                    parsed_report_evidence=report_ok,
                    parsed_originals_unchanged=before == capture_sources([odb,gerber,bom,ipc]))
