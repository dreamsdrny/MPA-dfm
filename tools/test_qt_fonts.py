"""Prevent a successful UI acceptance containing only missing-glyph boxes."""
import os
import subprocess
import sys

import pytest


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_real_chinese_and_latin_glyphs_are_distinct(app):
    from src.ui.qt_fonts import ensure_ui_font,font_has_readable_glyphs
    from PySide6.QtGui import QFont,QRawFont
    family=ensure_ui_font()
    assert family and font_has_readable_glyphs(app.font())
    raw=QRawFont.fromFont(QFont(family))
    assert len(set(raw.glyphIndexesForString('中文ABC123')))==8
    assert ensure_ui_font()==family


def test_workbench_widgets_and_rendered_labels_use_real_fonts(app):
    from src.ui.qt_workbench import QtWorkbench
    from src.ui.qt_fonts import font_has_readable_glyphs
    from PySide6.QtWidgets import QLabel
    w=QtWorkbench()
    a,b=QLabel('中国ABC'),QLabel('制作123')
    try:
        w.show();app.processEvents()
        assert all(font_has_readable_glyphs(widget.font()) for widget in
            (w,w.title_label,w.run_button,w.parameter_table,w.analysis_indicator))
        for label in (a,b):label.resize(150,35);label.show()
        app.processEvents()
        assert a.grab().toImage()!=b.grab().toImage()
    finally:
        w.close();a.close();b.close();app.processEvents()


def test_offscreen_font_database_is_recovered_in_fresh_process():
    code="""
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QRawFont
from src.ui.qt_fonts import ensure_ui_font,font_has_readable_glyphs
app=QApplication([])
family=ensure_ui_font()
assert font_has_readable_glyphs(app.font())
assert len(set(QRawFont.fromFont(app.font()).glyphIndexesForString('中文ABC123')))==8
print(family)
"""
    proc=subprocess.run([sys.executable,'-X','utf8','-c',code],env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),
        capture_output=True,text=True,encoding='utf-8',timeout=30)
    assert proc.returncode==0,proc.stdout+proc.stderr


def test_dummy_font_engine_is_rejected(monkeypatch,app):
    from src.ui import qt_fonts
    class Dummy:
        def isValid(self):return True
        def familyName(self):return ''
        def glyphIndexesForString(self,text):return [1]*len(text)
    monkeypatch.setattr(qt_fonts.QRawFont,'fromFont',lambda font:Dummy())
    assert not qt_fonts.font_has_readable_glyphs(app.font())
