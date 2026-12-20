import re
from pathlib import Path

import pytest
import yaml

from foretell.catalogue import CatalogueError, available_catalogues, load_catalogue


def test_loads_default_catalogue_in_order():
    cat = load_catalogue()
    assert cat.name == "iso3691_4_2023"
    assert cat.standard == "ISO 3691-4:2023"
    ids = list(cat.clauses)
    assert ids[0] == "4.1" and ids[-1] == "E"
    assert len(ids) == 24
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
    assert cat.ancestor("6.3") == "6"
    assert cat.ancestor("5.1") == "5.1"
    assert cat.ancestor("5.5") is None
    assert cat.ancestor("7") is None


def test_unknown_standard():
    assert "iso3691_4_2023" in available_catalogues()
    with pytest.raises(CatalogueError, match="unknown standard"):
        load_catalogue("iso9999")
    with pytest.raises(CatalogueError):
        load_catalogue("../secrets")


def test_package_catalogue_matches_spec_section_1():
    spec = (Path(__file__).parent.parent / "docs" / "SPEC.md").read_text(encoding="utf-8")
    block = re.search(r"## 1\. Clause catalogue.*?```yaml\n(.*?)```", spec, re.S).group(1)
    data_file = Path(__file__).parent.parent / "foretell" / "data" / "iso3691_4_2023.yaml"
    assert yaml.safe_load(block) == yaml.safe_load(data_file.read_text(encoding="utf-8"))
