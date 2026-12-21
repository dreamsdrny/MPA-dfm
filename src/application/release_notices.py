"""Generate current runtime attribution from the tracked notice and installed licenses.

Does not restore deleted workspace resources. Release staging owns the generated
copy; source UI can read the same text if the user removed the root notice file.
"""
import importlib.metadata

def notices_text():
    packages=('PySide6-Essentials','shiboken6','openpyxl','et-xmlfile','PyYAML','Jinja2','gerbonara','unlzw3',
              'shapely','numpy','cryptography','Pillow','defusedxml','MarkupSafe','psutil')
    parts=['MPA-DFM 0.1.1 / Third-party runtime licenses',
        'OpenPyXL / PySide6 / cryptography — license and copyright texts follow. LGPL-3.0 / Apache-2.0 and other applicable terms remain in force.',
        'Qt/PySide6 shared libraries are dynamically linked, unmodified. LGPL/GPL alternatives apply.\n'
        'Users may rebuild with compatible modified Qt libraries; debugging such modifications is not restricted.\n'
        'Qt source https://code.qt.io/cgit/qt/qtbase.git/ ; PySide source https://code.qt.io/cgit/pyside/pyside-setup.git/\n'
        'Python runtime: PSF-2.0. GEOS: LGPL-2.1-or-later. PyInstaller bootloader: GPL with bootloader exception.\n'
        'Application source/build instructions are in the repository under LICENSE; no upstream endorsement is claimed.']
    for name in packages:
        try:dist=importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:continue
        parts.append('\n=== '+name+' '+dist.version+' ===\n'+str(dist.metadata.get('License-Expression') or dist.metadata.get('License') or 'See upstream license below'))
        files=[f for f in dist.files or [] if any(token in str(f).lower() for token in ('license','copying','notice'))]
        for file in files:
            path=dist.locate_file(file)
            if path.is_file() and path.stat().st_size<2_000_000:
                try:parts.append('\n'+str(file)+'\n'+path.read_text(encoding='utf-8',errors='replace'))
                except OSError:pass
    return '\n'.join(parts)
