"""Installed font candidates only; never redistribute proprietary OS fonts."""
import os
from pathlib import Path


def cjk_font_paths():
    roots=[]
    if os.name=='nt':
        roots.append(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts')
        if os.environ.get('LOCALAPPDATA'):
            roots.append(Path(os.environ['LOCALAPPDATA'])/'Microsoft/Windows/Fonts')
    names=('msyh.ttc','msyhbd.ttc','simsun.ttc','simhei.ttf','Deng.ttf',
        'NotoSansCJK-Regular.ttc','NotoSansSC-Regular.ttf','NotoSansSC-Regular.otf')
    return [str(root/name) for root in roots for name in names if (root/name).is_file()]
