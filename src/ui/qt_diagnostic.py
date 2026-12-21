"""Qt-only synthetic GUI/format acceptance; renders own widgets, not desktop."""
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory


def check_qt(output,context=None):
    from PySide6.QtWidgets import QApplication,QTableView,QGraphicsView
    from src.ui.qt_workbench import QtWorkbench
    from src.application.qt_deep_fixture import create_qt_fixture
    from src.application.reports import export_report
    output=Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([])
    checks,errors={},[]
    window=QtWorkbench(context)
    window._error=errors.append
    try:
        with TemporaryDirectory(prefix="mpa-qt-acceptance-") as folder:
            path=create_qt_fixture(folder)
            window.show();app.processEvents()
            def wait(predicate,timeout=120):
                end=time.monotonic()+timeout
                while not predicate() and time.monotonic()<end and not errors:
                    app.processEvents();time.sleep(.01)
                app.processEvents()
                if errors or not predicate():
                    raise ValueError("Qt验收失败："+str(errors))
            checks["five_sections"]=window.pages.count()==5
            from src.ui.qt_fonts import font_has_readable_glyphs
            checks['readable_cjk_latin_font']=all(font_has_readable_glyphs(widget.font())
                for widget in (window,window.title_label,window.run_button,window.parameter_table,window.analysis_indicator))
            checks["table_view"]=isinstance(window.parameter_table,QTableView)
            checks["graphics_view"]=isinstance(window.board.view,QGraphicsView)
            checks["requested_titles"]=window.windowTitle()=="MPA · PCB/SMT工作台" and window.title_label.text()=="MPA PCB 制作分析"
            checks["fixed_conditions_and_directory_picker"]=bool(window.output_button and window.settings_body.layout())
            checks["pcb_smt_execution_enabled"]=window.scope.currentText()=="仅 PCB" and window.scope.model().item(1).isEnabled() and window.scope.model().item(2).isEnabled()
            checks["two_route_supplement_controls"]=bool(window.supplement_button and window.view_source)
            checks["empty_viewport_message"]=window.board.view.empty_label.text()=="尚未载入版图\n请导入资料并执行分析"
            checks["brd_settings_entry"]=window.brd_settings_button.text()=="BRD 分析设置…" and window.options_toggle.text()=="分析条件"
            window.grab().save(str(output.with_name("qt_sources_empty.png")))
            window.load_source(str(path),"ipc2581")
            wait(lambda:not window.tasks.pending)
            checks["real_ipc_import_no_auto_run"]=bool(window.imported and not window.result)
            from src.ui.qt_state import Phase
            checks["import_phase_committed"]=window.state.phase is Phase.IMPORTED
            checks["manufacturing_source_no_brd_tool_required"]=not window.brd_settings_button.isEnabled()
            window.run_analysis();wait(lambda:not window.tasks.pending)
            checks["layer_widths_located"]=window.width_model.rowCount()==2 and bool(window.result["layer_measurements"][0]["min_declared_width"])
            checks["network_open_candidate"]=any(r["check_key"]=="net_open" for r in window.result["connectivity"]["findings"])
            from src.application.priority5_diagnostic import check_priority5
            checks.update(check_priority5(window.result))
            expected=context.config if context else None
            checks["p2_workbench_startup_task_limits"]=(window.tasks.pool.maxThreadCount()==(expected.max_workers if expected else 4)
                and window.tasks.max_pending==(expected.max_pending if expected else 16))
            checks["not_fabricated_full_release"]=window.result["releasable"] is False
            checks["orange_completion_indicator"]=window.analysis_indicator.state=="complete"
            checks["analysis_phase_committed"]=window.state.phase is Phase.ANALYZED
            window.pages.setCurrentIndex(0);app.processEvents()
            window.grab().save(str(output.with_name("qt_sources.png")))
            scene=window.board.view.scene()
            count=len(scene.items())
            window.pages.setCurrentIndex(3);app.processEvents()
            window.board.view.fit();app.processEvents()
            initial_center=window.board.view.mapToScene(window.board.view.viewport().rect().center())
            initial_scale=window.board.view.transform().m11()
            paints=[]
            for i in range(6):
                window.board.view.zoom(1.25 if i%2==0 else .8)
                window.board.toggle_fullscreen();app.processEvents()
                window.board.exit_fullscreen();app.processEvents()
                paints.append(window.board.view.viewport().grab().toImage())
            checks["persistent_scene_during_zoom_fullscreen"]=window.board.view.scene() is scene and len(scene.items())==count
            checks["white_buffered_viewport"]=all(image.pixelColor(2,2).lightness()>200 for image in paints)
            center=window.board.view.mapToScene(window.board.view.viewport().rect().center())
            checks["zoom_fullscreen_center_stable"]=(center-initial_center).manhattanLength()*initial_scale<12
            window.board.view.fit();app.processEvents()
            checks["fit_contains_board"]=window.board.view.mapToScene(window.board.view.viewport().rect()).boundingRect().contains(
                window.board.view._extent.adjusted(.01,.01,-.01,-.01))
            window.grab().save(str(output.with_name("qt_board.png")))
            window.pages.setCurrentIndex(1);app.processEvents()
            window.grab().save(str(output.with_name("qt_checks.png")))
            window.open_network();app.processEvents()
            wait(lambda:not window.tasks.pending)
            checks["network_window"]=bool(window.network_windows)
            network=window.network_windows[0]
            checks["p2_network_startup_task_limits"]=(network.tasks.pool.maxThreadCount()==(expected.max_workers if expected else 4)
                and network.tasks.max_pending==(expected.max_pending if expected else 16))
            from src.ui.qt_workbench import NetworkDialog
            from types import SimpleNamespace
            # Use an actual QWidget parent/context; no tasks or business parsing
            # execute under this synthetic resource-only probe.
            from PySide6.QtWidgets import QWidget
            limit_host=QWidget()
            limit_host.context=SimpleNamespace(config=SimpleNamespace(max_workers=1,max_pending=2),
                deployment=dict(license=dict(expires="2099-01-01")))
            limit_probe=NetworkDialog(dict(nets=[]),limit_host)
            try:
                checks["p2_custom_one_thread_two_pending"]=(limit_probe.tasks.pool.maxThreadCount()==1
                    and limit_probe.tasks.max_pending==2)
            finally:
                limit_probe.close();limit_host.close()
            wait(lambda:not network.tasks.pending)
            checks["network_background_geometry"]=bool(network.board.view.model and network.board.view.model.get("layers"))
            network.grab().save(str(output.with_name("qt_network.png")))
            network.close();app.processEvents()
            from uuid import uuid4
            report=output.with_name("qt_deep_report_"+uuid4().hex[:8]+".xlsx")
            export_report("pcb",report,pcb=window.result)
            from openpyxl import load_workbook
            book=load_workbook(report,read_only=True)
            checks["deep_report_sheets"]={"逐层线宽与颈宽","网络连通检查"}<=set(book.sheetnames)
            book.close()
            for mode in ("concise","detailed"):
                review=output.with_name("qt_"+mode+"_"+uuid4().hex[:8]+".xlsx")
                export_report("pcb",review,pcb=window.result,board_meta={"report_layout":mode})
                book=load_workbook(review)
                checks["review_"+mode+"_structure"]={"Main","Issue summary"}<=set(book.sheetnames) and not ({"Info","检查范围与缺口","逐项能力"}&set(book.sheetnames))
                checks["review_"+mode+"_source_pictures"]=any(sheet._images for sheet in book if sheet.title.startswith("Issue") and sheet.title!="Issue summary")
                book.close()
            checks["no_tk_loaded"]="tkinter" not in sys.modules
            checks["network_connection_ledger"]=window.net_check_model.rowCount()>0
            checks["joint_evidence_tables"]=window.joint_model.rowCount()>0 and window.capability_evidence_model.rowCount()>0
            from src.application.joint_diagnostic import joint_acceptance
            checks["joint_copper_ipc_open_short"]=joint_acceptance()["valid"]
            checks["collapsed_reason_panel"]=not window.summary.isVisible()
            window.pages.setCurrentIndex(4);app.processEvents()
            notices=window._notices_text();action=window.notices_action
            checks["third_party_notices_menu"]=(action is not None and action.isEnabled()
                and "第三方许可" in action.text()
                and action.parent() is not None and action.parent().title()=="关于"
                and window.menuBar().actions()[0].text()=="显示"
                and all(token in notices for token in ("PySide6","OpenPyXL","cryptography","LGPL-3.0","Apache-2.0")))
            options=window._report_options(window.result,None)
            try:
                content=options["content"]
                checks["report_option_checklists"]=(content.count()==9 and options["low"].count()==len(options["low_keys"]))
                content.set_all(False);all_off=not any(content.checked_states())
                content.set_all(True);all_on=all(content.checked_states())
                content.toggle_range(1,False);content.toggle_range(4,False)
                checks["report_option_batch_toggle"]=all_off and all_on and content.checked_states()==[
                    True,False,False,False,False,True,True,True,True]
            finally:options["dialog"].close()
            from src.application.report_options import filter_low_priority, low_priority_key
            sample=dict(issues=[dict(rule="低A",severity="低"),dict(rule="低B",severity="低"),
                                dict(rule="高C",severity="高")],problem_locations=[],
                        items=[],issue_summary={"低":2,"高":1,"总计":3})
            kept,_=filter_low_priority(sample,None,[low_priority_key(sample["issues"][0])])
            checks["report_low_priority_whitelist"]=(
                [row["rule"] for row in kept["issues"]]==["低A","高C"] and kept["issue_summary"]["低"]==1)
            window.grab().save(str(output.with_name("qt_reports.png")))
            window.pages.setCurrentIndex(1);app.processEvents()
            from PySide6.QtCore import Qt
            from src.ui.qt_viewer import BoardWidget
            layer_probe=BoardWidget()
            layer_probe.set_model(dict(bounds=[0,0,2,2],
                layers=[dict(name="TOP",role="copper",visible=True)],
                issues=[dict(x_mm=1,y_mm=1,layer="TOP",label="probe")]))
            layer_probe.layers.item(0).setCheckState(Qt.CheckState.Unchecked)
            checks["layer_toggle_hides_own_markers"]=(not layer_probe.view.layer_items["TOP"].isVisible()
                and not layer_probe.view.marker_items[0][1].isVisible())
            layer_probe.deleteLater()
            # Route two must work with ODB++ alone, then with BOM/placement,
            # without calling the BRD/CAD or SMT workflows.
            from src.application.pcb_routes_fixture import create_pcb_routes_fixture
            from src.application.smt_bom import inspect_bom
            from src.application.pcb_materials import import_supplement
            job,bom_path,coordinate_path=create_pcb_routes_fixture(Path(folder)/"routes")
            window.load_source(str(job),"odb");wait(lambda:not window.tasks.pending)
            window.run_analysis();wait(lambda:not window.tasks.pending)
            checks["odb_only_without_brd"]=bool(window.result and not window.result.get("input_brd") and window.model)
            bom=inspect_bom(bom_path);window.bom=dict(bom,path=str(bom_path))
            window.supplements=[import_supplement(coordinate_path,"coordinates")]
            window.run_analysis();wait(lambda:not window.tasks.pending)
            checks["odb_bom_without_brd"]=window.result.get("manufacturing_bom_analysis",{}).get("inventory_kind")=="odb_components"
            checks["coordinate_txt_identity_check"]=bool(window.result.get("placement_comparison"))
            report=output.with_name("qt_two_routes_"+uuid4().hex[:8]+".xlsx")
            export_report("pcb",report,pcb=window.result,board_meta={"report_layout":"concise","report_content":{"manufacturing_bom":True,"placement":True,"material_ledger":True}})
            book=load_workbook(report,read_only=True)
            checks["two_routes_report_sheets"]={"制造BOM核对","器件坐标核对","PCB资料清单"}<=set(book.sheetnames)
            book.close()
            window.pages.setCurrentIndex(1);app.processEvents();window.grab().save(str(output.with_name("qt_odb_bom.png")))
            from src.application.reports import delivery_report_name
            checks["product_delivery_report_name"]=delivery_report_name("S-860-000905_FAB_BRD_Rev_A.brd")=="S-860-000905_FAB_Rev_A-DFM.xlsx"
            checks["eq_icon_loaded"]=not window.windowIcon().isNull()
            from src.application.delivery_diagnostic import check_hole_report
            checks["hole_wall_measured_pair_and_images"]=check_hole_report(output.with_name("qt_hole_wall_evidence.xlsx"))
            checks["output_follows_primary_source"]=Path(window.output.text())==Path(job).resolve().parent
            from src.application.delivery_diagnostic import check_delivery_features
            checks.update(check_delivery_features(output.parent))
            from src.application.design_rules_diagnostic import check_rule_value_validation
            checks.update(check_rule_value_validation())
            window.invalidate()
            checks["invalidated_result_phase_restored"]=(window.state.phase is Phase.IMPORTED
                and window.result is None and window.check_model.rowCount()==0)
            generation=window.controller.begin_import()
            window.controller.finish_import(generation)
            checks["aborted_import_phase_restored"]=window.state.phase is Phase.IMPORTED
            window.controller.mark_analyzing()
            window.controller.finish_analysis(window.revision)
            checks["failed_analysis_phase_restored"]=window.state.phase is Phase.IMPORTED
            window.scope.setCurrentIndex(1);window.run_analysis();wait(lambda:not window.tasks.pending)
            checks['smt004_gui_combined_executes']=bool(window.result and window.smt_result and window.smt_result.get('assembly_coverage'))
            checks['smt004_current_source_no_brd_fabrication']=window.smt_result.get('source_kind')=='odb' and not window.smt_result.get('input_brd')
            window.scope.setCurrentIndex(2);window.run_analysis();wait(lambda:not window.tasks.pending)
            checks['smt004_gui_only_executes']=window.result is None and bool(window.smt_result)
            window.scope.setCurrentIndex(0)
        checks["no_gui_errors"]=not errors and not window.tasks.callback_errors
        result=dict(valid=all(checks.values()),checks=checks,synthetic_data=True,customer_board_tested=False,
            native_cad_executed=False,continuous_medial_axis_complete=False,full_ipc2581_schema_supported=False,
            screenshot_method="QWidget.grab; current widget only")
        from src.application.qt_settings import save_diagnostic
        save_diagnostic(output,result)
        return result
    finally:
        window.close();app.processEvents()
