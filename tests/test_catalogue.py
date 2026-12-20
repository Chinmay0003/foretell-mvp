import pytest

from foretell.catalogue import CatalogueError, available_catalogues, load_catalogue


def test_loads_default_catalogue_in_order():
    cat = load_catalogue()
    assert cat.name == "iso3691_4_2023"
    assert cat.standard == "ISO 3691-4:2023"
    ids = list(cat.clauses)
    assert ids[0] == "4.1" and ids[-1] == "A"
    assert len(ids) == 20
    assert cat.clauses["4.2"].route == "sim"
    assert cat.clauses["4.3"].route == "config"
    assert cat.clauses["4.10"].topic == "Towing trailers"


def test_ancestor_resolves_subclauses():
    cat = load_catalogue()
    assert cat.ancestor("4.9") == "4.9"
    assert cat.ancestor("4.9.4") == "4.9"
    assert cat.ancestor("4.8.2.1") == "4.8"
    assert cat.ancestor("4.10") == "4.10"  # not confused with 4.1
    assert cat.ancestor("A.2") == "A"
    assert cat.ancestor("5.1") == "5.1"
    assert cat.ancestor("5.5") is None
    assert cat.ancestor("7") is None


def test_unknown_standard():
    assert "iso3691_4_2023" in available_catalogues()
    with pytest.raises(CatalogueError, match="unknown standard"):
        load_catalogue("iso9999")
    with pytest.raises(CatalogueError):
        load_catalogue("../secrets")
