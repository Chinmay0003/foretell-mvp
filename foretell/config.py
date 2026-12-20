"""foretell.yaml: data model, loading and validation.

All validation errors are collected and raised together in one ConfigError,
each prefixed with its location, e.g. `clauses."4.3".evidence[0].max: ...`.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Union

import yaml

from .catalogue import CLAUSE_ID_RE, Catalogue, CatalogueError, load_catalogue

ROBOT_TYPES = ("pallet_mover", "tugger", "cart_mover", "forklift_amr", "other")
TRUST_LEVELS = ("sim_only", "analytic", "hardware_witnessed", "config")
BLOCK_ON = ("fail", "gap")
CONFIG_CHECKS = ("max_param", "speed_field_bands")
ROBOT_REF_PREFIX = "robot."
CSV_DELIMITERS = (",", ";")
# Units inferred from the name of a referenced robot.* field. Unknown -> no unit, never a guess.
_UNIT_SUFFIXES = (("_mps", "m/s"), ("_kg", "kg"), ("_m", "m"))


def infer_unit(ref: str | None) -> str | None:
    """'robot.documented_max_speed_mps.automatic' -> 'm/s'. The deepest segment with a known suffix wins."""
    if not ref or not ref.startswith(ROBOT_REF_PREFIX):
        return None
    for part in reversed(ref[len(ROBOT_REF_PREFIX):].split(".")):
        for suffix, unit in _UNIT_SUFFIXES:
            if part.endswith(suffix):
                return unit
    return None


class ConfigError(Exception):
    def __init__(self, path: str | Path, errors: list[str]):
        self.path = str(path)
        self.errors = errors
        n = len(errors)
        lines = [f"{self.path}: {n} problem{'s' if n != 1 else ''} found"]
        lines += [f"  - {e}" for e in errors]
        super().__init__("\n".join(lines))


# ---------------------------------------------------------------- data model


@dataclass(frozen=True)
class Robot:
    model: str
    type: str
    mass_kg: float | None = None
    max_payload_kg: float | None = None
    documented_max_speed_mps: dict[str, float] = field(default_factory=dict)
    source: str | None = None
    safety_scanners: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestEvidence:
    pattern: str  # glob on JUnit "classname::name"
    trust: str = "sim_only"

    __test__ = False  # keep pytest from collecting this class


@dataclass(frozen=True)
class MaxParamCheck:
    file: str
    key: str
    max: float
    max_ref: str | None = None  # "robot.documented_max_speed_mps.automatic" if referenced
    source: str | None = None
    unit: str | None = None  # explicit, or inferred from max_ref; None means show plain numbers
    trust: str = "config"


@dataclass(frozen=True)
class SpeedFieldBandsCheck:
    file: str
    speed_limit: float
    speed_limit_ref: str | None = None
    source: str | None = None
    trust: str = "analytic"


@dataclass(frozen=True)
class DocumentEvidence:
    path: str
    section: str | None = None


Evidence = Union[TestEvidence, MaxParamCheck, SpeedFieldBandsCheck, DocumentEvidence]


@dataclass(frozen=True)
class ClauseConfig:
    id: str  # as written, may be a sub-clause such as "4.9.4"
    catalogue_id: str  # nearest catalogue clause ("4.9")
    applies: bool = True
    reason: str | None = None  # required when applies is false
    exception: str | None = None  # declared exception reason
    evidence: tuple[Evidence, ...] = ()

    @property
    def is_subclause(self) -> bool:
        return self.id != self.catalogue_id


@dataclass(frozen=True)
class ProjectConfig:
    path: str
    standard: str
    robot: Robot
    results: tuple[str, ...]
    block_on: tuple[str, ...]
    clauses: dict[str, ClauseConfig]  # only clauses listed in foretell.yaml
    csv_delimiter: str = ","

    @property
    def exceptions(self) -> list[str]:
        return [c.id for c in self.clauses.values() if c.exception]


# ---------------------------------------------------------------- YAML loading


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys instead of keeping the last one."""


def _construct_mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            dup = key in seen
        except TypeError:  # unhashable key; let PyYAML report it
            dup = False
        if dup:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark
            )
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
)


def load_config(path: str | Path = "foretell.yaml", catalogue: Catalogue | None = None) -> ProjectConfig:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(path, ["file not found; run `foretell init` to create one"])
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
    except yaml.YAMLError as e:
        raise ConfigError(path, [f"not valid YAML: {e}"]) from None
    return parse_config(data, path, catalogue)


def parse_config(data: Any, path: str | Path = "foretell.yaml", catalogue: Catalogue | None = None) -> ProjectConfig:
    v = _Validator(path)
    cfg = v.project(data, catalogue)
    if v.errors:
        raise ConfigError(path, v.errors)
    assert cfg is not None
    return cfg


# ---------------------------------------------------------------- validation


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _type_name(x: Any) -> str:
    return {str: "a string", bool: "a boolean", int: "a number", float: "a number",
            list: "a list", dict: "a mapping", type(None): "nothing"}.get(type(x), type(x).__name__)


def _fmt(x: Any) -> str:
    return f'"{x}"' if isinstance(x, str) else repr(x)


class _Validator:
    def __init__(self, path):
        self.path = path
        self.errors: list[str] = []

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}" if where else msg)

    def keys(self, where: str, obj: dict, allowed: tuple[str, ...], required: tuple[str, ...] = ()) -> None:
        for k in obj:
            if k not in allowed:
                hint = difflib.get_close_matches(str(k), allowed, n=1)
                extra = f"; did you mean {hint[0]!r}?" if hint else f"; allowed: {', '.join(allowed)}"
                self.err(where, f"unknown key {k!r}{extra}")
        for k in required:
            if k not in obj:
                self.err(where, f"missing required key {k!r}")

    def string(self, where: str, x: Any, *, required: bool = True) -> str | None:
        if x is None and not required:
            return None
        if not isinstance(x, str) or not x.strip():
            self.err(where, f"expected a non-empty string, got {_type_name(x)}")
            return None
        return x

    def positive(self, where: str, x: Any) -> float | None:
        if x is None:
            return None
        if not _is_number(x) or x <= 0:
            self.err(where, f"expected a positive number, got {_fmt(x)}")
            return None
        return float(x)

    # -- top level

    def project(self, data: Any, catalogue: Catalogue | None) -> ProjectConfig | None:
        if not isinstance(data, dict):
            self.err("", f"top level must be a mapping (standard, robot, results, block_on, clauses), got {_type_name(data)}")
            return None
        self.keys("", data, ("standard", "robot", "results", "block_on", "csv_delimiter", "clauses"),
                  required=("standard", "robot", "results"))

        standard = data.get("standard")
        if catalogue is None and isinstance(standard, str):
            try:
                catalogue = load_catalogue(standard)
            except CatalogueError as e:
                self.err("standard", str(e))
        elif standard is not None and not isinstance(standard, str):
            self.err("standard", f"expected a string such as iso3691_4_2023, got {_type_name(standard)}")
        elif catalogue is not None and standard is not None and standard != catalogue.name:
            self.err("standard", f"expected {catalogue.name!r}, got {standard!r}")

        robot_raw = data.get("robot")
        robot = self.robot(robot_raw) if "robot" in data else None
        results = self.results(data.get("results")) if "results" in data else ()
        block_on = self.block_on(data.get("block_on", ["fail"]))
        csv_delimiter = data.get("csv_delimiter", ",")
        if csv_delimiter not in CSV_DELIMITERS:
            self.err("csv_delimiter", f'expected "," or ";" (";" for Excel set to German or French), got {_fmt(csv_delimiter)}')

        clauses: dict[str, ClauseConfig] = {}
        raw_clauses = data.get("clauses", {})
        if raw_clauses is None:
            raw_clauses = {}
        if not isinstance(raw_clauses, dict):
            self.err("clauses", f"expected a mapping of clause id to settings, got {_type_name(raw_clauses)}")
        elif catalogue is not None:
            robot_dict = robot_raw if isinstance(robot_raw, dict) else {}
            for key, body in raw_clauses.items():
                c = self.clause(key, body, catalogue, robot_dict)
                if c is not None:
                    clauses[c.id] = c

        if self.errors or robot is None or catalogue is None:
            return None
        return ProjectConfig(path=str(self.path), standard=catalogue.name, robot=robot,
                             results=results, block_on=block_on, clauses=clauses, csv_delimiter=csv_delimiter)

    def results(self, x: Any) -> tuple[str, ...]:
        if not isinstance(x, list) or not x:
            self.err("results", f'expected a non-empty list of JUnit XML globs, e.g. ["build/test_results/**/*.xml"], got {_type_name(x)}')
            return ()
        out = []
        for i, g in enumerate(x):
            s = self.string(f"results[{i}]", g)
            if s:
                out.append(s)
        return tuple(out)

    def block_on(self, x: Any) -> tuple[str, ...]:
        if not isinstance(x, list):
            self.err("block_on", f"expected a list containing fail and/or gap, got {_type_name(x)}")
            return ()
        for i, item in enumerate(x):
            if item not in BLOCK_ON:
                self.err(f"block_on[{i}]", f"expected one of {', '.join(BLOCK_ON)}, got {_fmt(item)}")
        return tuple(x)

    # -- robot

    def robot(self, x: Any) -> Robot | None:
        if isinstance(x, str):
            self.err("robot", "must be a mapping describing the robot (model, type, ...), not a string; "
                     'e.g. robot: {model: "PalletRunner 600", type: pallet_mover}')
            return None
        if not isinstance(x, dict):
            self.err("robot", f"expected a mapping, got {_type_name(x)}")
            return None
        allowed = ("model", "type", "mass_kg", "max_payload_kg", "documented_max_speed_mps", "source", "safety_scanners")
        self.keys("robot", x, allowed, required=("model", "type"))
        n = len(self.errors)
        model = self.string("robot.model", x.get("model")) if "model" in x else None
        rtype = x.get("type")
        if "type" in x and rtype not in ROBOT_TYPES:
            self.err("robot.type", f"expected one of {', '.join(ROBOT_TYPES)}, got {_fmt(rtype)}")
        mass = self.positive("robot.mass_kg", x.get("mass_kg"))
        payload = self.positive("robot.max_payload_kg", x.get("max_payload_kg"))

        speeds: dict[str, float] = {}
        raw_speeds = x.get("documented_max_speed_mps")
        if raw_speeds is not None:
            if not isinstance(raw_speeds, dict) or not raw_speeds:
                self.err("robot.documented_max_speed_mps",
                         f"expected a mapping of mode to speed in m/s, e.g. {{automatic: 1.2, manual: 0.5}}, got {_type_name(raw_speeds)}")
            else:
                for mode, val in raw_speeds.items():
                    s = self.positive(f"robot.documented_max_speed_mps.{mode}", val)
                    if s is not None:
                        speeds[str(mode)] = s

        source = self.string("robot.source", x.get("source"), required=False) if "source" in x else None

        scanners: list[str] = []
        raw_sc = x.get("safety_scanners")
        if raw_sc is not None:
            if not isinstance(raw_sc, list):
                self.err("robot.safety_scanners", f"expected a list of strings, got {_type_name(raw_sc)}")
            else:
                for i, s in enumerate(raw_sc):
                    if self.string(f"robot.safety_scanners[{i}]", s):
                        scanners.append(s)

        if len(self.errors) > n or model is None:
            return None
        return Robot(model=model, type=rtype, mass_kg=mass, max_payload_kg=payload,
                     documented_max_speed_mps=speeds, source=source, safety_scanners=tuple(scanners))

    # -- clauses

    def clause(self, key: Any, body: Any, catalogue: Catalogue, robot: dict) -> ClauseConfig | None:
        if not isinstance(key, str):
            self.err(f"clauses.{key}",
                     f"clause id {key!r} was read as a number, not text. YAML reads unquoted 4.10 as 4.1. "
                     f'Quote every clause id, e.g. "4.10":')
            return None
        where = f'clauses."{key}"'
        if not CLAUSE_ID_RE.match(key):
            self.err(where, 'not a valid clause id; expected e.g. "4.2", "4.9.4", "6" or "A"')
            return None
        parent = catalogue.ancestor(key)
        if parent is None:
            hint = difflib.get_close_matches(key, list(catalogue.clauses), n=1)
            extra = f"; did you mean {hint[0]!r}?" if hint else ""
            self.err(where, f"no clause {key} (or parent clause) in {catalogue.standard}{extra} "
                     "Run `foretell catalogue` to list clauses.")
            return None
        if not isinstance(body, dict):
            self.err(where, f"expected a mapping (applies, reason, exception, evidence), got {_type_name(body)}")
            return None
        self.keys(where, body, ("applies", "reason", "exception", "evidence"))

        n = len(self.errors)
        applies = body.get("applies", True)
        if not isinstance(applies, bool):
            self.err(f"{where}.applies", f"expected true or false, got {_fmt(applies)}")
        reason = self.string(f"{where}.reason", body["reason"]) if "reason" in body else None
        exception = self.string(f"{where}.exception", body["exception"]) if "exception" in body else None

        if applies is False:
            if "reason" not in body:
                self.err(where, 'applies: false needs a reason, e.g. reason: "No towing function"')
            if "exception" in body:
                self.err(where, "use either applies: false (clause not relevant) or exception: (declared exception), not both")
        elif applies is True and "reason" in body:
            self.err(f"{where}.reason", "reason is only used with applies: false; for a declared exception use exception:")

        evidence: list[Evidence] = []
        raw_ev = body.get("evidence")
        if raw_ev is not None:
            if not isinstance(raw_ev, list):
                self.err(f"{where}.evidence", f"expected a list of evidence items, got {_type_name(raw_ev)}")
            else:
                if applies is False and raw_ev:
                    self.err(f"{where}.evidence", "a clause with applies: false cannot list evidence")
                for i, item in enumerate(raw_ev):
                    ev = self.evidence(f"{where}.evidence[{i}]", item, robot)
                    if ev is not None:
                        evidence.append(ev)

        if len(self.errors) > n:
            return None
        return ClauseConfig(id=key, catalogue_id=parent, applies=applies, reason=reason,
                            exception=exception, evidence=tuple(evidence))

    # -- evidence

    def evidence(self, where: str, item: Any, robot: dict) -> Evidence | None:
        if not isinstance(item, dict):
            self.err(where, f"expected a mapping with one of test, config_check, document; got {_type_name(item)}")
            return None
        kinds = [k for k in ("test", "config_check", "document") if k in item]
        if len(kinds) != 1:
            found = f"found {', '.join(kinds)}" if kinds else "found none"
            self.err(where, f"each evidence item needs exactly one of test, config_check, document ({found})")
            return None
        kind = kinds[0]
        n = len(self.errors)

        if kind == "test":
            self.keys(where, item, ("test", "trust"))
            pattern = self.string(f"{where}.test", item["test"])
            trust = item.get("trust", "sim_only")
            if trust not in TRUST_LEVELS:
                self.err(f"{where}.trust", f"expected one of {', '.join(TRUST_LEVELS)}, got {_fmt(trust)}")
            return TestEvidence(pattern, trust) if len(self.errors) == n else None

        if kind == "document":
            self.keys(where, item, ("document", "section"))
            doc = self.string(f"{where}.document", item["document"])
            section = self.string(f"{where}.section", item["section"]) if "section" in item else None
            return DocumentEvidence(doc, section) if len(self.errors) == n else None

        check = item["config_check"]
        if check == "max_param":
            self.keys(where, item, ("config_check", "file", "key", "max", "source", "unit"), required=("file", "key", "max"))
            file = self.string(f"{where}.file", item.get("file")) if "file" in item else None
            key = self.string(f"{where}.key", item.get("key")) if "key" in item else None
            limit, ref = self.number_or_ref(f"{where}.max", item.get("max"), robot) if "max" in item else (None, None)
            source = self._source(where, item, ref, robot)
            unit = self.string(f"{where}.unit", item["unit"]) if "unit" in item else infer_unit(ref)
            if len(self.errors) > n:
                return None
            return MaxParamCheck(file=file, key=key, max=limit, max_ref=ref, source=source, unit=unit)
        if check == "speed_field_bands":
            self.keys(where, item, ("config_check", "file", "speed_limit", "source"), required=("file", "speed_limit"))
            file = self.string(f"{where}.file", item.get("file")) if "file" in item else None
            limit, ref = (self.number_or_ref(f"{where}.speed_limit", item.get("speed_limit"), robot)
                          if "speed_limit" in item else (None, None))
            source = self._source(where, item, ref, robot)
            if len(self.errors) > n:
                return None
            return SpeedFieldBandsCheck(file=file, speed_limit=limit, speed_limit_ref=ref, source=source)

        self.err(f"{where}.config_check", f"unknown check {_fmt(check)}; built-in checks: {', '.join(CONFIG_CHECKS)}")
        return None

    def _source(self, where: str, item: dict, ref: str | None, robot: dict) -> str | None:
        if "source" in item:
            return self.string(f"{where}.source", item["source"])
        if ref is not None and isinstance(robot.get("source"), str):
            return robot["source"]
        return None

    def number_or_ref(self, where: str, x: Any, robot: dict) -> tuple[float | None, str | None]:
        if _is_number(x):
            return float(x), None
        if isinstance(x, str) and x.startswith(ROBOT_REF_PREFIX):
            node: Any = robot
            for part in x[len(ROBOT_REF_PREFIX):].split("."):
                if not isinstance(node, dict) or part not in node:
                    self.err(where, f"{x} does not exist in the robot: block")
                    return None, None
                node = node[part]
            if not _is_number(node):
                self.err(where, f"{x} must be a number in the robot: block, got {_fmt(node)}")
                return None, None
            return float(node), x
        self.err(where, f"expected a number or a robot.* reference (e.g. robot.documented_max_speed_mps.automatic), got {_fmt(x)}")
        return None, None
