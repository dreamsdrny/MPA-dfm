"""Verify real CJK/Latin glyphs, including fontless Qt offscreen platforms."""
from PySide6.QtGui import QFont,QFontDatabase,QRawFont
from PySide6.QtWidgets import QApplication

PROBE='中文制作分析ABC012'
FAMILIES=('Microsoft YaHei UI','Microsoft YaHei','SimSun','SimHei','DengXian',
    'Noto Sans CJK SC','Noto Sans SC','WenQuanYi Micro Hei')


def font_has_readable_glyphs(font):
    raw=QRawFont.fromFont(font)
    glyphs=raw.glyphIndexesForString(PROBE) if raw.isValid() else []
    # The Qt offscreen dummy engine reports supportsCharacter=True for every
    # character, but maps all of them to glyph 1 (identical boxes).
    return bool(raw.isValid() and raw.familyName() and len(glyphs)==len(PROBE)
        and all(glyphs) and len(set(glyphs))>=10)


def ensure_ui_font():
    app=QApplication.instance()
    if app is None:raise ValueError('字体初始化需要QApplication')
    cached=app.property('eq_readable_font')
    if cached and font_has_readable_glyphs(QFont(cached)):
        return cached
    def choose():
        available=set(QFontDatabase.families())
        for family in (*FAMILIES,app.font().family()):
            if family in available and font_has_readable_glyphs(QFont(family)):
                font=QFont(app.font());font.setFamily(family)
                app.setFont(font);app.setProperty('eq_readable_font',family)
                return family
        return None
    family=choose()
    if family:return family
    from src.infrastructure.system_fonts import cjk_font_paths
    for path in cjk_font_paths():
        ident=QFontDatabase.addApplicationFont(path)
        if ident>=0:
            family=choose()
            if family:return family
    raise ValueError('未找到可显示中英文的界面字体，请安装微软雅黑/宋体或Noto Sans CJK后重新启动；不输出方框字验收截图')
