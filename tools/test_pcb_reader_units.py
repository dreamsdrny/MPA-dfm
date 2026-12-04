"""Unit coverage for the legacy text/binary BRD reader.

`src.pcb_reader` is the fallback used by the legacy CLI when the structured
design extractor is not available.  It never decides pass/fail, but the values
it reports (net count, layer count, components) feed the legacy report, so the
tests pin down what it does with missing files, unreadable bytes, text
patterns and the binary layer scan.
"""
import pytest

from src import pcb_reader


def test_missing_file_returns_error_without_reading():
    got = pcb_reader.extract_brd_info("does-not-exist.brd")
    assert got == {"error": "File not found: does-not-exist.brd"}


def test_read_error_is_reported_and_nets_stay_empty(tmp_path, monkeypatch):
    path = tmp_path / "board.brd"
    path.write_bytes(b"\x00\x01")
    monkeypatch.setattr("src.resource_limits.read_bounded",
                        lambda _path: (_ for _ in ()).throw(OSError("locked")))
    got = pcb_reader.extract_brd_info(str(path))
    assert got["nets"] == []
    assert "Read error: locked" in got["error"]
    assert got["board_name"] == "board"
    assert got["file_size_mb"] >= 0


def test_full_text_record_populates_every_section(tmp_path):
    text = "\n".join([
        "NET_NAME = 'VCC_3V3'",
        'NET_NAME = \'GND\'',
        "LAYER_NAME = 'TOP'",
        "LAYER_NAME = 'L2_GND'",
        "LAYER_NAME = 'SILKSCREEN_TOP'",
        "COMPONENT 'U1' 'MCU'",
        "COMPONENT 'R1' 'RES'",
        "DIELECTRIC 'FR4'",
        "DIELECTRIC 'FR4'",
        "DIFF_PAIR 'USB_DP' 'USB_DM_P' 'USB_DM_N'",
    ])
    path = tmp_path / "demo.brd"
    path.write_bytes(text.encode("latin-1"))
    got = pcb_reader.extract_brd_info(str(path))
    # The binary-string scan also picks up the diff-pair net names (both start
    # with `USB`), which is exactly why net counts are not used as a verdict.
    assert got["nets"] == ["GND", "USB_DM_N", "USB_DM_P", "USB_DP", "VCC_3V3"]
    assert [layer["name"] for layer in got["layers"]] == [
        "TOP", "L2_GND", "SILKSCREEN_TOP"]
    assert [layer["type"] for layer in got["layers"]] == [
        "signal", "plane", "silkscreen"]
    assert [comp["ref"] for comp in got["components"]] == ["U1", "R1"]
    assert got["stackup"]["dielectric_count"] == 2
    assert got["stackup"]["dielectrics"] == ["FR4"]
    assert got["diff_pairs"] == [
        {"name": "USB_DP", "p_net": "USB_DM_P", "n_net": "USB_DM_N"}]
    assert got["power_nets"] == ["GND", "VCC_3V3"]
    assert got["net_count"] == 5 and got["layer_count"] == 3


def test_layer_aliases_and_unknown_are_classified():
    text = "\n".join([
        "LAYER_NAME = 'BOTTOM'",
        "LAYER_NAME = 'L5_PWR'",
        "LAYER_NAME = 'ODD_LAYER'",
    ])
    layers = pcb_reader._extract_layers(text)
    assert {row["name"]: row["type"] for row in layers} == {
        "BOTTOM": "signal", "L5_PWR": "plane", "ODD_LAYER": "unknown"}


def test_repeated_layer_names_are_not_duplicated():
    text = "LAYER_NAME = 'TOP'\nLAYER_NAME = 'TOP'\n"
    assert [row["name"] for row in pcb_reader._extract_layers(text)] == ["TOP"]


def test_net_extraction_keeps_named_and_prefixed_binary_strings():
    text = "NET_NAME = 'SIG_A'\nGND_PLANE token\n0V3 noise\n.VCC noise\nUSB_CC1 data"
    nets = pcb_reader._extract_nets(text)
    assert "SIG_A" in nets
    assert "GND_PLANE" in nets
    assert "USB_CC1" in nets
    assert all(not net.startswith("0") and not net.startswith(".") for net in nets)


@pytest.mark.parametrize("name,kind", [
    ("L2_PWR", "plane"),
    ("L3_PLANE", "plane"),
    ("L4_GND", "plane"),
    ("L5_SIG", "signal"),
    ("L6_SIGNAL", "signal"),
    ("L7_INNER", "signal"),
    ("L8_MASK", "unknown"),
    ("TOP", "unknown"),
])
def test_layer_type_helper(name, kind):
    assert pcb_reader._layer_type(name) == kind


def test_components_are_capped_at_one_hundred():
    text = "\n".join(f"COMPONENT 'R{i}' 'RES'" for i in range(150))
    assert len(pcb_reader._extract_components(text)) == 100


def test_stackup_without_dielectric_stays_empty():
    assert pcb_reader._extract_stackup("no stackup here") == {
        "layers": [], "dielectric_count": 0}


def test_layers_from_raw_uses_scan_names_and_adds_outer_layers(monkeypatch):
    monkeypatch.setattr("src.brd_raw.scan_brd_raw", lambda _raw: {
        "layer_count": 4,
        "layers": {"names": ["L3_SIG", "L2_GND"]},
    })
    layers, count = pcb_reader._layers_from_raw(b"raw")
    assert [row["name"] for row in layers] == ["TOP", "L2_GND", "L3_SIG", "BOTTOM"]
    assert [row["type"] for row in layers] == ["signal", "plane", "signal", "signal"]
    assert count == 4


def test_layers_from_raw_returns_none_without_scan_evidence(monkeypatch):
    monkeypatch.setattr("src.brd_raw.scan_brd_raw", lambda _raw: {})
    assert pcb_reader._layers_from_raw(b"raw") is None


def test_layers_from_raw_returns_none_when_scan_raises(monkeypatch):
    monkeypatch.setattr("src.brd_raw.scan_brd_raw",
                        lambda _raw: (_ for _ in ()).throw(RuntimeError("boom")))
    assert pcb_reader._layers_from_raw(b"raw") is None


def test_layers_from_raw_falls_back_to_generated_names(monkeypatch):
    monkeypatch.setattr("src.brd_raw.scan_brd_raw",
                        lambda _raw: {"layer_count": 0, "layers": {"names": ["X"]}})
    layers, count = pcb_reader._layers_from_raw(b"raw")
    assert [row["name"] for row in layers] == ["X"]
    assert count == 1


def test_binary_scan_fills_layers_when_text_has_none(tmp_path, monkeypatch):
    path = tmp_path / "binary.brd"
    path.write_bytes(b"no layer records")
    monkeypatch.setattr("src.brd_raw.scan_brd_raw", lambda _raw: {
        "layer_count": 6, "layers": {"names": ["L2_GND", "L3_SIG"]}})
    got = pcb_reader.extract_brd_info(str(path))
    assert got["layer_count"] == 6
    assert got["layers"][0]["name"] == "TOP"
    assert got["layers"][-1]["name"] == "BOTTOM"


def test_power_net_filter_is_prefix_based():
    nets = ["GND", "AGND", "VCC", "USB_DP", "3V3", "12V", "SIG"]
    assert pcb_reader._extract_power_nets(nets) == ["GND", "AGND", "VCC", "3V3", "12V"]
