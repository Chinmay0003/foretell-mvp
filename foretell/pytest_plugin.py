"""pytest plugin: link tests to clauses with @pytest.mark.clause(...).

    @pytest.mark.clause("4.2", "4.8")
    @pytest.mark.clause("4.9", trust="analytic")

Each linked clause becomes a JUnit property `foretell_clause`, with the value
"4.8" or "4.8;trust=analytic". Foretell validates the values when it evaluates,
so a typo shows up in the report instead of breaking the team's test run.
Loaded automatically through the pytest11 entry point once foretell is installed.
"""

from __future__ import annotations

PROPERTY = "foretell_clause"


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        'clause(*ids, trust="sim_only"): link this test to ISO 3691-4 clause ids for Foretell',
    )


def pytest_collection_modifyitems(session, config, items):
    for item in items:
        for mark in item.iter_markers("clause"):
            trust = mark.kwargs.get("trust")
            for clause_id in mark.args:
                value = str(clause_id) if trust is None else f"{clause_id};trust={trust}"
                if (PROPERTY, value) not in item.user_properties:
                    item.user_properties.append((PROPERTY, value))
