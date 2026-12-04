"""Product-based delivery names; never rewrite an explicitly chosen output path."""
import re


def delivery_report_name(source="", ext=".xlsx"):
    name = str(source or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    for suffix in (".tar.gz", ".tar.bz2", ".odb++", ".xlsx", ".brd", ".tgz", ".zip", ".rar", ".tar", ".odb", ".xml"):
        if name.lower().endswith(suffix):
            name = name[:-len(suffix)]
            break
    # Remove a BRD token and its separating underscore, not letters in a product ID.
    name = re.sub(r"(?i)(^|[_\s-])BRD(?=$|[_\s-])[_\s-]?", r"\1", name)
    name = re.sub(r"_+", "_", name).strip(" _.-")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    name = re.sub(r"(?i)[_-]DFM$", "", name)
    extension = ext if ext.startswith(".") else "." + ext
    return (name or "MPA") + "-DFM" + extension


def report_source(pcb=None, smt=None):
    result = pcb or smt or {}
    return (result.get("input_brd") or result.get("input_odb") or result.get("input_gerber")
            or result.get("input_ipc2581") or result.get("source_path")
            or result.get("analyzed_design", {}).get("board_name") or "")
