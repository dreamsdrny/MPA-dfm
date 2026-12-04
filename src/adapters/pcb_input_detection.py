"""Bounded, content-aware PCB input detection. Called by background import only."""
from pathlib import Path
import re

from src.infrastructure.archives import InputContainer
from src.infrastructure.isolated import isolated_call


def detect_input(path):
    return isolated_call(__name__, "_detect_input", (str(path),), timeout=120)


def _detect_input(path):
    p = Path(path).resolve()
    if not p.exists():
        raise ValueError("资料不存在：" + str(p))
    container=False
    if p.is_file():
        with p.open("rb") as stream:
            header = stream.read(65536)
        if p.suffix.lower() == ".brd":
            # Full BRD structure is verified by the real importer, not by suffix.
            return "brd"
        container = (header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"Rar!", b"\x1f\x8b"))
                     or p.suffix.lower() in (".zip", ".rar", ".tgz", ".tar", ".gz", ".odb", ".odb++"))
        if not container and re.search(rb"<(?:[\w.-]+:)?IPC-2581(?:\s|>)", header):
            return "ipc2581"
        if not container and (b"%FS" in header.upper() or b"%ADD" in header.upper()):
            return "gerber_file"
        if not container and re.search(rb"(?m)^\s*M48\s*\r?$", header):
            return "nc_file"
        if not container and re.search(rb"(?m)^P\s+UNITS\s+CUST\s+[01]\s*\r?$", header):
            return "ipc356"
        if p.suffix.lower() in (".xlsx", ".xlsm"):
            from src.adapters.bom_reader import _read_bom
            _read_bom(p, strict="audit")  # no macros or external link execution
            return "bom"
        if not container and p.suffix.lower() in (".csv", ".tsv", ".txt"):
            try:
                text = header.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = header.decode("gb18030", errors="replace")
            if (re.search(r"(?im)^\s*(?:UUNITS|UNITS)\s*=", text) and "!" in text
                    or re.search(r"(?i)\bREFDES\b", text) and re.search(r"(?i)\bX(?:_MM)?\b", text)
                    and re.search(r"(?i)\bY(?:_MM)?\b", text)):
                return "coordinates"  # importer must validate explicit units
            from src.adapters.bom_reader import _read_bom
            _read_bom(p, strict="audit")
            return "bom"
    # Containers are recognized by their structure, including RAR5 ODB jobs.
    if p.is_dir() or container:
        with InputContainer(p) as container:
            if any(n.lower().endswith(("matrix/matrix", "matrix/matrix.gz", "matrix/matrix.z")) for n in container.names):
                return "odb"
            from src.adapters.gerber_export import GERBER_EXTENSIONS
            for name in container.names:
                # Do not decode arbitrary big customer documents to guess a role.
                suffix=Path(name).suffix.lower()
                if suffix not in GERBER_EXTENSIONS | {".txt",""} and not re.fullmatch(r"\.g(?:m)?\d+",suffix):
                    continue
                data = container.read(name)[:65536].upper()
                if b"%FS" in data or b"%ADD" in data:
                    return "gerber"
        raise ValueError("归档/目录中未找到明确ODB++结构或Gerber图层：" + p.name)
    raise ValueError("无法自动识别资料内容：" + p.name + "；请使用明确格式，叠构/工艺JSON仍从专用入口导入")
