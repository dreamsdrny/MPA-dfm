"""Bundled blank rule/BOM templates, saved on request and never auto-applied."""
import os
import tempfile
from pathlib import Path

from src.infrastructure.paths import resource_dir

TEMPLATES = {
    "assembly": ("assembly_rules.json", "SMT 装配补充规则"),
    "hole_process": ("hole_process_rules.json", "孔工艺规则"),
    "bom_attributes": ("smt_bom_attributes.csv", "SMT BOM 属性"),
}


def template_path(key):
    """Return the read-only bundled path; reject unknown keys instead of guessing."""
    try:
        name, _label = TEMPLATES[key]
    except KeyError as exc:
        raise ValueError(f"未知模板：{key}") from exc
    path = Path(resource_dir()) / "templates" / name
    if not path.is_file():
        raise FileNotFoundError(f"程序内缺少模板：{name}")
    return path


def save_template(key, target):
    """Copy one bundled template to a user-selected path; no analysis is changed."""
    source = template_path(key)
    target = Path(target).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".mpa-template-", dir=target.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(source.read_bytes())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target
