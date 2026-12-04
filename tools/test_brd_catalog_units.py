"""Lazy BRD capability catalog: registration, lookup and failure isolation."""
from types import SimpleNamespace

from src.brd_analysis import catalog as catalog_module
from src.brd_analysis.catalog import _Catalog
from src.domain.brd_model import Capability


def make_cap(cap_id="cap", category="drc"):
    return Capability(cap_id, category, "name", "名称", "desc", lambda: None)


def test_catalog_aggregates_modules_and_lookup_helpers(monkeypatch):
    caps = {"brd_drc": [make_cap("a", "drc")], "brd_physical": [make_cap("b", "physical")]}

    def fake_load(dotted):
        return SimpleNamespace(CATALOG=caps.get(dotted.rsplit(".", 1)[-1], []))

    monkeypatch.setattr(catalog_module, "_load_module", fake_load)
    catalog = _Catalog()
    assert catalog.ids() == ["a", "b"]
    assert catalog.get("a").name == "name"
    assert catalog.get("missing") is None
    assert [cap.id for cap in catalog.by_category("physical")] == ["b"]
    grouped = catalog.grouped()
    assert grouped["drc"] and grouped["physical"]
    assert catalog.errors == []
    # Second access uses the cache and must not re-import.
    assert catalog.ids() == ["a", "b"]


def test_catalog_records_module_load_errors(monkeypatch):
    def fake_load(dotted):
        if dotted.endswith("brd_physical"):
            raise RuntimeError("boom")
        return SimpleNamespace(CATALOG=[make_cap(dotted.rsplit(".", 1)[-1])])

    monkeypatch.setattr(catalog_module, "_load_module", fake_load)
    catalog = _Catalog()
    assert "physical: 模块加载失败 boom" in catalog.errors
    assert catalog.ids() == ["brd_drc", "brd_electrical", "brd_manufacturing",
                             "brd_capability_reports", "brd_assembly",
                             "brd_mcad", "brd_database"]


def test_catalog_skips_categories_without_a_module(monkeypatch):
    monkeypatch.setattr(catalog_module, "CATEGORY_ORDER", ["drc", "extra"])
    monkeypatch.setattr(catalog_module, "_load_module",
                        lambda dotted: SimpleNamespace(CATALOG=[make_cap(dotted)]))
    catalog = _Catalog()
    assert catalog.ids() == ["src.domain.brd_drc"]


def test_catalog_grouped_keeps_unknown_categories(monkeypatch):
    unknown = SimpleNamespace(id="x", category="custom")
    monkeypatch.setattr(catalog_module, "_load_module",
                        lambda dotted: SimpleNamespace(CATALOG=[unknown]))
    grouped = _Catalog().grouped()
    assert grouped["custom"][0].id == "x"
    assert set(grouped) >= set(catalog_module.CATEGORY_ORDER)


def test_module_level_catalog_is_shared():
    assert catalog_module.CATALOG.ids()
    assert catalog_module.CATALOG.errors == []
