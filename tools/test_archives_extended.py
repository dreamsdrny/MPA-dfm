"""Archive container safety and budget tests.

Manufacturing archives are untrusted input.  The contract is: never extract to
disk, reject traversal/links/duplicates, stop at the configured byte budget, and
decompress `.gz`/`Z` members only inside that budget.
"""
import gzip
import io
import tarfile
import warnings
import zipfile
from unittest.mock import patch

import pytest

from src.infrastructure.archives import InputContainer, safe_name


def test_safe_name_normalizes_separators_and_rejects_traversal():
    assert safe_name("a/b/c.gbr") == "a/b/c.gbr"
    assert safe_name("a\\b\\c.gbr") == "a/b/c.gbr"
    assert safe_name("./a/./b") == "a/b"
    for bad in ("../a", "a/../../b", "/etc/passwd", "C:/Windows/x", "\\\\server\\share"):
        with pytest.raises(ValueError, match="非法路径"):
            safe_name(bad)


def test_directory_container_reads_and_finds_members(tmp_path):
    root = tmp_path / "gerber"
    (root / "sub").mkdir(parents=True)
    (root / "top.gbr").write_text("TOP", encoding="utf-8")
    (root / "sub" / "bottom.gbr").write_text("BOTTOM", encoding="utf-8")
    with InputContainer(root) as container:
        assert container.mode == "directory"
        assert container.names == ["sub/bottom.gbr", "top.gbr"]
        assert container.text("top.gbr") == "TOP"
        assert container.find("TOP.GBR") == "top.gbr"
        assert container.find("missing.gbr") is None


def test_zip_container_reads_members_without_extracting(tmp_path):
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("gerber/top.gbr", "G04 TOP*")
        bundle.writestr("gerber/empty/", "")
    with InputContainer(archive) as container:
        assert container.mode == "zip"
        assert container.names == ["gerber/top.gbr"]
        assert container.read("gerber/top.gbr") == b"G04 TOP*"


def test_zip_rejects_duplicate_and_traversal_paths(tmp_path):
    duplicate = tmp_path / "duplicate.zip"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(duplicate, "w") as bundle:
            bundle.writestr("same.gbr", "one")
            bundle.writestr("same.gbr", "two")
    with pytest.raises(ValueError, match="重复路径"):
        with InputContainer(duplicate):
            pass

    traversal = tmp_path / "traversal.zip"
    with zipfile.ZipFile(traversal, "w") as bundle:
        bundle.writestr("../evil.gbr", "x")
    with pytest.raises(ValueError, match="非法路径"):
        with InputContainer(traversal):
            pass


def test_zip_rejects_symbolic_link_members(tmp_path):
    archive = tmp_path / "link.zip"
    info = zipfile.ZipInfo("link.gbr")
    info.external_attr = (0o120777 << 16)
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(info, "target")
    with pytest.raises(ValueError, match="符号链接"):
        with InputContainer(archive):
            pass


def test_tar_container_reads_files_and_rejects_links(tmp_path):
    archive = tmp_path / "bundle.tar"
    with tarfile.open(archive, "w") as bundle:
        data = b"outline"
        info = tarfile.TarInfo("board/outline.gbr")
        info.size = len(data)
        bundle.addfile(info, io.BytesIO(data))
    with InputContainer(archive) as container:
        assert container.mode == "tar"
        assert container.read("board/outline.gbr") == b"outline"

    linked = tmp_path / "linked.tar"
    with tarfile.open(linked, "w") as bundle:
        info = tarfile.TarInfo("link.gbr")
        info.type = tarfile.SYMTYPE
        info.linkname = "target.gbr"
        bundle.addfile(info)
    with pytest.raises(ValueError, match="链接"):
        with InputContainer(linked):
            pass


def test_container_rejects_unknown_format(tmp_path):
    plain = tmp_path / "plain.gbr"
    plain.write_text("not an archive", encoding="utf-8")
    with pytest.raises(ValueError, match="目录、ZIP、TAR"):
        with InputContainer(plain):
            pass


def test_container_enforces_per_file_and_total_budgets(tmp_path):
    archive = tmp_path / "budget.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("big.gbr", "0123456789")
    with patch("src.infrastructure.archives.MAX_FILE_BYTES", 4):
        with pytest.raises(ValueError, match="文件大小/数量预算"):
            with InputContainer(archive):
                pass

    pair = tmp_path / "pair.zip"
    with zipfile.ZipFile(pair, "w") as bundle:
        bundle.writestr("a.gbr", "1234")
        bundle.writestr("b.gbr", "1234")
    with patch("src.infrastructure.archives.MAX_TOTAL_BYTES", 5):
        with InputContainer(pair) as container:
            assert container.read("a.gbr") == b"1234"
            with pytest.raises(ValueError, match="解压超出预算"):
                container.read("b.gbr")


def test_read_decompresses_gzip_members(tmp_path):
    archive = tmp_path / "gzip.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("layer.gbr.gz", gzip.compress(b"G04 GZIP*"))
    with InputContainer(archive) as container:
        assert container.read("layer.gbr.gz") == b"G04 GZIP*"


def test_read_rejects_invalid_unix_compress_member(tmp_path):
    archive = tmp_path / "compress.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("layer.gbr.Z", b"not-compressed")
    with InputContainer(archive) as container:
        with pytest.raises(ValueError, match="不是 Unix compress"):
            container.read("layer.gbr.Z")


def test_find_is_case_insensitive_and_rejects_ambiguous_mapping(tmp_path):
    archive = tmp_path / "case.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("Layer.gbr", "one")
        bundle.writestr("layer.gbr", "two")
    with InputContainer(archive) as container:
        with pytest.raises(ValueError, match="不唯一"):
            container.find("layer.gbr")


def test_container_context_always_closes_underlying_archive(tmp_path):
    archive = tmp_path / "open.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("a.gbr", "a")
    with InputContainer(archive) as container:
        handle = container.archive
        assert handle.fp is not None
    with pytest.raises(ValueError):
        handle.open("a.gbr")


def test_empty_member_name_is_ignored(tmp_path):
    archive = tmp_path / "empty-name.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(".", "")
        bundle.writestr("real.gbr", "gbr")
    with InputContainer(archive) as container:
        assert container.names == ["real.gbr"]


def test_read_detects_budget_change_after_open(tmp_path):
    root = tmp_path / "grow"
    root.mkdir()
    (root / "grow.gbr").write_bytes(b"abcdef")
    with InputContainer(root) as container:
        with patch("src.infrastructure.archives.MAX_FILE_BYTES", 2):
            with pytest.raises(ValueError, match="读取超出预算"):
                container.read("grow.gbr")


def test_unix_compress_member_uses_bounded_decoder(tmp_path):
    archive = tmp_path / "compress.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("layer.gbr.Z", b"\x1f\x9d\x90payload")
    with InputContainer(archive) as container:
        with patch("src.infrastructure.bounded_lzw.decompress", return_value=b"DECODED"):
            assert container.read("layer.gbr.Z") == b"DECODED"
        with patch("src.infrastructure.bounded_lzw.decompress",
                   side_effect=ValueError("超限")):
            with pytest.raises(ValueError, match="安全限量解压失败"):
                container.read("layer.gbr.Z")


def test_directory_symlink_is_rejected(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "linked"
    root.mkdir()
    (root / "link.gbr").write_text("x", encoding="utf-8")
    original = Path.is_symlink

    def fake_is_symlink(self):
        # Windows without developer mode cannot create a real symlink; simulate
        # the flagged entry so the guard itself is covered on every platform.
        return self.name == "link.gbr" or original(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)
    with pytest.raises(ValueError, match="符号链接"):
        with InputContainer(root):
            pass

