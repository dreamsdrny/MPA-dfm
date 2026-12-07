"""Unit tests for the explicit workbench state and its controller.

Pure logic only (no QApplication): generation tokens, BRD replacement
detection and state transitions. Window-level behaviour is covered by
test_qt_workbench_units / test_pcb_batch_import.
"""
from src.ui.qt_controller import WorkbenchController, brd_replacement_candidate
from src.ui.qt_state import Phase, WorkbenchState


def test_replacement_detects_only_a_different_brd(tmp_path):
    first=tmp_path/'first.brd';first.write_bytes(b'a')
    second=tmp_path/'second.brd';second.write_bytes(b'b')
    other=tmp_path/'job.zip';other.write_bytes(b'c')
    primary=dict(kind='brd',source=str(first))
    assert brd_replacement_candidate(primary,[str(second)])==str(second)
    assert brd_replacement_candidate(primary,[str(first)]) is None      # same board re-import
    assert brd_replacement_candidate(primary,[str(other)]) is None      # non-BRD selection
    assert brd_replacement_candidate(dict(kind='odb',source=str(first)),[str(second)]) is None
    assert brd_replacement_candidate(None,[str(second)]) is None


def test_import_generation_rejects_stale_commits():
    c=WorkbenchController()
    token=c.begin_import()
    assert not c.import_stale(token)
    newer=c.begin_import()
    assert c.import_stale(token) and not c.import_stale(newer)
    assert c.state.phase is Phase.IMPORTING


def test_commit_batch_sets_source_set_and_batch_mode():
    c=WorkbenchController()
    batch=dict(primary=dict(kind='brd',source='a.brd'),supplements=[dict(kind='odb',source='j.zip')],bom=dict(path='b.csv'))
    c.commit_batch(batch)
    assert c.state.primary['source']=='a.brd' and len(c.state.supplements)==1
    assert c.state.bom==batch['bom'] and c.state.batch_mode and c.state.phase is Phase.IMPORTED


def test_reset_clears_everything_and_bumps_both_generations():
    c=WorkbenchController()
    c.commit_batch(dict(primary=dict(kind='brd',source='a.brd'),supplements=[],bom=dict(path='b.csv')))
    c.set_stackup(dict(rows=[]));c.set_options(dict(scan_limits={}))
    c.accept_payload(dict(result=dict(items=[])))
    c.reset_source_set()
    s=c.state
    assert s.primary is None and s.supplements==[] and s.bom is None and s.stackup is None
    assert s.options=={} and not s.batch_mode and s.result is None and s.view_models==[]
    assert s.phase is Phase.EMPTY
    assert c.import_stale(0) and not c.import_stale(s.import_generation)


def test_invalidate_result_bumps_revision_and_drops_derived_views():
    c=WorkbenchController()
    c.accept_payload(dict(result=dict(items=[1]),model=dict(source='g'),models=[dict(label='x',model=dict(source='g'))]))
    before=c.state.revision
    c.invalidate_result()
    s=c.state
    assert s.revision==before+1 and s.result is None and s.smt_result is None
    assert s.model is None and s.view_models==[] and s.smt_design=={}
    assert c.analysis_stale(0)


def test_accept_payload_builds_default_view_models_from_model():
    c=WorkbenchController()
    returned=c.accept_payload(dict(result=dict(items=[]),model=dict(source='g')))
    assert returned==dict(items=[]) and c.state.phase is Phase.ANALYZED
    assert c.state.view_models==[dict(label='当前分析来源',model=dict(source='g'))]


def test_default_view_model_omitted_without_model():
    c=WorkbenchController()
    c.accept_payload(dict(smt=dict(items=[])))
    assert c.state.view_models==[] and c.state.result is None
    assert c.state.smt_result==dict(items=[])


def test_workbench_state_defaults_are_independent():
    a,b=WorkbenchState(),WorkbenchState()
    a.supplements.append(dict(kind='odb'))
    a.options['k']='v'
    assert b.supplements==[] and b.options=={}
    assert a.revision==b.revision==0 and a.import_generation==b.import_generation==0
    assert a.brd_settings==dict(editor_path='',odb_exporter='')
