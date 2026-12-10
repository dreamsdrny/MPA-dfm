"""Authorized Qt-only desktop entry. Legacy Tk entry remains for compatibility."""
import sys

QT_DIAGNOSTICS = frozenset({
    "--check-qt", "--check-deployment", "--check-joint", "--check-bom",
    "--check-design-rules", "--check-hongban", "--check-bom-caf",
    "--check-stackup-summary", "--check-audit15", "--check-boundary5",
    "--check-pcba-reference",
})


def main(argv=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    import argparse
    parser=argparse.ArgumentParser(description="MPA-DFM Qt离线制造分析工作台")
    parser.add_argument("source",nargs="?")
    parser.add_argument("--kind",choices=("brd","ipc2581","gerber","odb"))
    parser.add_argument("--step")
    parser.add_argument("--license")
    parser.add_argument("--check-qt")
    parser.add_argument("--check-deployment")
    parser.add_argument("--check-joint")
    parser.add_argument("--check-bom")
    parser.add_argument("--check-design-rules")
    parser.add_argument("--check-hongban")
    parser.add_argument("--check-bom-caf")
    parser.add_argument("--check-stackup-summary")
    parser.add_argument("--check-audit15")
    parser.add_argument("--check-boundary5")
    parser.add_argument("--check-pcba-reference")
    parser.add_argument("--analysis-snapshot")
    parser.add_argument("--reference-gerber")
    parser.add_argument("--bom")
    parser.add_argument("--native-snapshot")
    parser.add_argument("--odb-inventory")
    args=parser.parse_args(argv)
    from PySide6.QtWidgets import QApplication,QMessageBox
    app=QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("MPA · PCB/SMT工作台")
    app.setApplicationDisplayName("MPA · PCB/SMT工作台")
    from src.bootstrap import prepare_startup
    try:
        from src.ui.qt_fonts import ensure_ui_font
        ensure_ui_font()
        context=prepare_startup(license_path=args.license,ui_backend="qt")
    except (OSError,ValueError) as exc:
        if args.check_qt or args.check_deployment or args.check_joint or args.check_bom or args.check_design_rules or args.check_hongban or args.check_bom_caf or args.check_stackup_summary or args.check_audit15 or args.check_boundary5 or args.check_pcba_reference:
            from src.application.qt_settings import save_diagnostic
            from pathlib import Path
            output=Path(args.check_qt or args.check_deployment or args.check_joint or args.check_bom or args.check_design_rules or args.check_hongban or args.check_bom_caf or args.check_stackup_summary or args.check_audit15 or args.check_boundary5 or args.check_pcba_reference)
            output.parent.mkdir(parents=True,exist_ok=True)
            save_diagnostic(output,dict(valid=False,error=str(exc)))
            return 1
        QMessageBox.critical(None,"启动检查失败",str(exc))
        return 1
    if args.check_deployment:
        from pathlib import Path
        from src.application.qt_settings import save_diagnostic
        output=Path(args.check_deployment)
        output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,dict(valid=True,app_id=context.deployment["license"].get("app_id"),
            starts=context.deployment["license"]["starts"],expires=context.deployment["license"]["expires"],
            dependencies=context.dependencies,ui_backend="qt"))
        return 0
    if args.check_qt:
        from src.ui.qt_diagnostic import check_qt
        result=check_qt(args.check_qt,context)
        return 0 if result["valid"] else 1
    if args.check_pcba_reference:
        from src.application.pcba_reference_diagnostic import check_pcba_reference
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=check_pcba_reference()
        output=Path(args.check_pcba_reference);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    if args.check_audit15:
        from src.ui.qt_audit15_diagnostic import check_audit15
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=check_audit15(context)
        output=Path(args.check_audit15);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result['valid'] else 1
    if args.check_boundary5:
        from src.application.boundary5_diagnostic import check_boundary5
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=check_boundary5()
        output=Path(args.check_boundary5);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result['valid'] else 1
    if args.check_joint:
        from src.application.joint_diagnostic import joint_acceptance
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=joint_acceptance()
        output=Path(args.check_joint);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    if args.check_bom:
        from src.application.bom_link_diagnostic import check_bom_links
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=check_bom_links(bom_path=args.bom or "",native_snapshot=args.native_snapshot or "",
                               odb_path=args.odb_inventory or "",step=args.step)
        output=Path(args.check_bom);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    if args.check_stackup_summary:
        from src.application.stackup_summary_diagnostic import check_stackup_summary
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        output=Path(args.check_stackup_summary);output.parent.mkdir(parents=True,exist_ok=True)
        result=check_stackup_summary(output_dir=output.parent, analysis_snapshot=args.analysis_snapshot or "", gerber_path=args.reference_gerber or "")
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    if args.check_bom_caf:
        from src.application.bom_caf_diagnostic import check_bom_caf
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        output=Path(args.check_bom_caf);output.parent.mkdir(parents=True,exist_ok=True)
        result=check_bom_caf(bom_path=args.bom or "", native_snapshot=args.native_snapshot or "", output_dir=output.parent)
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    if args.check_hongban:
        from src.application.hongban_diagnostic import check_hongban
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=check_hongban()
        output=Path(args.check_hongban);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    if args.check_design_rules:
        from src.application.design_rules_diagnostic import check_design_rules
        from src.application.qt_settings import save_diagnostic
        from pathlib import Path
        result=check_design_rules()
        output=Path(args.check_design_rules);output.parent.mkdir(parents=True,exist_ok=True)
        save_diagnostic(output,result)
        return 0 if result["valid"] else 1
    from src.ui.qt_workbench import QtWorkbench
    window=QtWorkbench(context)
    window.show()
    if args.source:
        from pathlib import Path
        path=args.source
        kind=args.kind or ("brd" if Path(path).suffix.lower()==".brd" else "ipc2581" if Path(path).suffix.lower() in (".xml",".cvg",".ipc") else "gerber")
        window.load_source(path,kind,args.step)
    return app.exec()


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
