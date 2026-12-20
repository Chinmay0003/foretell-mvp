"""Clause catalogue: clause ids, short paraphrased topics and evidence routes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources

import yaml

ROUTES = ("sim", "config", "hardware", "document")

# Clause ids: numeric ("4.9.4", "6") or annex ("A", "A.2").
CLAUSE_ID_RE = re.compile(r"^(?:\d+|[A-Z])(?:\.\d+)*$")
_NAME_RE = re.compile(r"^[a-z0-9_]+$")


class CatalogueError(Exception):
    pass


@dataclass(frozen=True)
class Clause:
    id: str
    topic: str
    route: str


@dataclass(frozen=True)
class Catalogue:
    name: str  # e.g. "iso3691_4_2023", as written in foretell.yaml
    standard: str  # e.g. "ISO 3691-4:2023", for display
    clauses: dict[str, Clause]  # in catalogue order

    def __contains__(self, clause_id: str) -> bool:
        return clause_id in self.clauses

    def ancestor(self, clause_id: str) -> str | None:
        """Nearest catalogue clause for an id: itself, or a parent ("4.9.4" -> "4.9")."""
        parts = clause_id.split(".")
        while parts:
            candidate = ".".join(parts)
            if candidate in self.clauses:
                return candidate
            parts.pop()
        return None


def available_catalogues() -> list[str]:
    files = resources.files("foretell") / "data"
    return sorted(p.name[:-5] for p in files.iterdir() if p.name.endswith(".yaml"))


def load_catalogue(name: str = "iso3691_4_2023") -> Catalogue:
    if not _NAME_RE.match(name) or name not in available_catalogues():
        known = ", ".join(available_catalogues())
        raise CatalogueError(f"unknown standard {name!r}; available: {known}")
    text = (resources.files("foretell") / "data" / f"{name}.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    clauses: dict[str, Clause] = {}
    for entry in data["clauses"]:
        cid, route = entry["id"], entry["route"]
        if not isinstance(cid, str) or not CLAUSE_ID_RE.match(cid):
            raise CatalogueError(f"{name}: bad clause id {cid!r}")
        if cid in clauses:
            raise CatalogueError(f"{name}: duplicate clause id {cid}")
        if route not in ROUTES:
            raise CatalogueError(f"{name}: clause {cid} has unknown route {route!r}")
        clauses[cid] = Clause(id=cid, topic=entry["topic"], route=route)
    return Catalogue(name=name, standard=data["standard"], clauses=clauses)
