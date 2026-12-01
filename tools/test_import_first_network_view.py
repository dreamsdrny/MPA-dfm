"""0.0.3s: import-first workflow and responsive source-coordinate network UI."""
from copy import deepcopy
from pathlib import Path
import inspect
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.ui.net_viewport import NetViewport


@pytest.fixture
def ui():
    from tools.test_workbench_ui import WorkbenchUI
    case = WorkbenchUI()
    case.setUp()
    try:
        yield case.dialog, case
        assert not case.errors
    finally:
        case.tearDown()


def test_default_import_never_auto_starts_analysis(ui):
    from src.ui.dfm_dialog import DFMDialog
    dialog, case = ui
    assert inspect.signature(DFMDialog).parameters["auto_process_brd"].default is False
    with patch.object(dialog, "_run") as run, patch.object(dialog.smt, "run") as smt:
        case.import_board()
        case.wait(lambda: not dialog.tasks.pending)
        assert dialog._brd_auto_job is None
        assert not dialog.bom_import_button.instate(("disabled",))
        run.assert_not_called()
        smt.assert_not_called()


def test_lightweight_import_defers_snapshot_geometry():
    from src.application.board_inputs import extract_brd_design, prepare_deferred_geometry
    from src.brd_input import content_sha256
    board = str(Path(__file__).resolve().parents[1] / "demo/DEMO_BOARD.brd")
    with patch("src.design_geometry._decode_snapshot", side_effect=AssertionError("import must defer geometry")):
        info = extract_brd_design(board)
    assert info["ok"] and info["geometry_deferred"]
    assert "pad_metrics" not in info
    design = dict(_brd_sha256=content_sha256(board), _manual_fields=["silkscreen_width"], silkscreen_width=.4)
    before = deepcopy(design)
    actual = prepare_deferred_geometry(board, design)
    assert actual["silkscreen_width"] == .4
    assert "_pad_metrics" in actual
    assert design == before


def test_bom_can_complete_while_brd_is_loading(ui, tmp_path):
    dialog, case = ui
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic")
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number\nR1,A\n", encoding="utf-8")
    release = threading.Event()
    dialog.brd_path.set(str(board))
    def read(_path):
        assert release.wait(10)
        return dict(ok=True, layer_count=2, layers=["TOP", "BOTTOM"])
    try:
        with patch("src.ui.dfm_dialog.extract_brd_design", side_effect=read), patch.object(dialog, "_run") as run:
            dialog._load_from_brd()
            assert dialog._loading
            assert not dialog.bom_import_button.instate(("disabled",))
            with patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
                dialog.bom_import_button.invoke()
            case.wait(lambda: "smt-bom-import" not in dialog.tasks.pending, timeout=10)
            assert dialog.smt.bom_path.get() == str(bom)
            assert dialog._loading
            release.set()
            case.wait(lambda: not dialog.tasks.pending and bool(dialog.brd_info), timeout=10)
            assert dialog.smt.bom_path.get() == str(bom)
            run.assert_not_called()
    finally:
        release.set()
        case.wait(lambda: not dialog.tasks.pending, timeout=10)


def test_brd_completion_does_not_discard_inflight_bom(ui, tmp_path):
    dialog, case = ui
    board = tmp_path / "board.brd"
    board.write_bytes(b"synthetic")
    bom = tmp_path / "bom.csv"
    bom.write_text("refdes,part_number\nR1,A\n", encoding="utf-8")
    from src.application.smt_bom import inspect_bom
    release = threading.Event()
    dialog.brd_path.set(str(board))
    def read_bom(path):
        assert release.wait(10)
        return inspect_bom(path)
    try:
        with patch("src.ui.dfm_dialog.extract_brd_design", return_value=dict(ok=True, layer_count=2, layers=["TOP", "BOTTOM"])):
            # _browse_bom resolves the application function inside the handler.
            with patch("src.application.smt_bom.inspect_bom", side_effect=read_bom), \
                    patch("src.ui.smt_panel.filedialog.askopenfilename", return_value=str(bom)):
                dialog._load_from_brd()
                dialog.smt._browse_bom()
                case.wait(lambda: bool(dialog.brd_info), timeout=10)
                assert "smt-bom-import" in dialog.tasks.pending
                release.set()
                case.wait(lambda: not dialog.tasks.pending, timeout=10)
        assert dialog.smt.bom_path.get() == str(bom)
    finally:
        release.set()
        case.wait(lambda: not dialog.tasks.pending, timeout=10)


def test_running_analysis_blocks_both_bom_routes(ui):
    dialog, _case = ui
    dialog.tasks.pending["pcb-analysis"] = (None, None, None)
    try:
        dialog._refresh_action_states()
        assert dialog.bom_import_button.instate(("disabled",))
        assert dialog.smt.bom_button.instate(("disabled",))
        with patch("src.ui.smt_panel.filedialog.askopenfilename") as picker:
            dialog.smt._browse_bom()
            picker.assert_not_called()
    finally:
        dialog.tasks.pending.pop("pcb-analysis")


def test_viewport_cursor_zoom_inverse_and_fit_preserve_coordinates():
    view = NetViewport()
    view.configure((-2, -3, 8, 7), 600, 400)
    anchor = (110, 160)
    before = view.world(*anchor)
    view.zoom_by(1.25, anchor)
    assert view.world(*anchor) == pytest.approx(before)
    point = (-1, 4)
    assert view.world(*view.screen(*point)) == pytest.approx(point)
    view.pan_by(20, -30)
    assert view.world(*view.screen(*point)) == pytest.approx(point)
    for _ in range(100):
        view.zoom_by(2)
    assert view.zoom == 64
    view.reset()
    assert view.zoom == 1 and view.pan_x == view.pan_y == 0


def test_network_controls_visible_and_preview_not_below_coordinates(ui):
    from src.adapters.net_inventory import native_inventory
    from src.ui.net_locate_dialog import open_net_locate
    dialog, case = ui
    inv = native_inventory(dict(objects=dict(pins=[dict(net="GND", x_mm=1, y_mm=2)],
        traces=[dict(net="GND", layer="TOP", points=[[1, 2], [40, 20]], width_mm=.1)])))
    before = deepcopy(inv)
    network = open_net_locate(dialog.win, inventory=inv)
    try:
        for width, height in ((1000, 700), (1260, 800)):
            network.win.geometry(f"{width}x{height}+0+0")
            network.win.update()
            network.win.update_idletasks()
            case.wait(lambda: network.selected is not None and network.viewport.width == network.canvas.winfo_width()
                      and network.viewport.height == network.canvas.winfo_height())
            network.fit_button.invoke()
            bounds = network.canvas.coords("net-bounds")
            assert len(bounds) == 4 and min(bounds) >= 0
            assert max(bounds[0], bounds[2]) <= network.canvas.winfo_width()
            assert max(bounds[1], bounds[3]) <= network.canvas.winfo_height()
            assert network.canvas.winfo_height() >= 200
            assert str(network.detail_tabs.select()) == str(network.preview_tab)
            for button in (network.zoom_in_button, network.zoom_out_button, network.fit_button, network.fullscreen_button):
                assert button.winfo_ismapped()
                assert button.winfo_rootx()+button.winfo_width() <= network.win.winfo_rootx()+network.win.winfo_width()
            assert network.left_panel.winfo_width() >= 280
        network.zoom_in_button.invoke()
        assert network.viewport.zoom == pytest.approx(1.25)
        network.zoom_out_button.invoke()
        assert network.viewport.zoom == pytest.approx(1)
        network._pan_start(SimpleNamespace(x=10, y=20))
        network._pan_move(SimpleNamespace(x=30, y=50))
        assert network.viewport.pan_x == 20
        network.fit_button.invoke()
        assert network.viewport.pan_x == 0
        network.fullscreen_button.invoke()
        assert network._fullscreen and bool(network.win.attributes("-fullscreen"))
        network._exit_fullscreen()
        assert not network._fullscreen
        assert inv == before
        assert dialog.network_locate_button.master.master is dialog.layout_page
    finally:
        network._close()
