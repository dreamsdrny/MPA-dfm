"""Qt controls for the authorized/source Audit15 acceptance harness."""
from PySide6.QtWidgets import QApplication
from src.ui.qt_workbench import QtWorkbench
from src.application.audit15_diagnostic import check_audit15 as run_checks


def check_audit15(context=None):
    app=QApplication.instance() or QApplication([])
    def gui_check(result,model,point):
        w=QtWorkbench(context);focused=[]
        try:
            w.result=result;w.model=model;w.issue_model.replace([point]);w._verified_focus=lambda *a:focused.append(a)
            w._locate_issue(w.issue_proxy.mapFromSource(w.issue_model.index(0,0)))
            focus=model['coordinate_frame_id']==point['coordinate_frame_id'] and len(focused)==1
            w.stack_model.replace([dict(index=1,name='OLD')]);w.material_model.replace([dict(kind='dielectric')]);w.invalidate()
            cleared=w.stack_model.rowCount()==w.material_model.rowCount()==0 and w.result is None
            return {'07_native_focus':focus,'15_stale_stackup_cleared':cleared}
        finally:w.close();app.processEvents()
    return run_checks(gui_check)
