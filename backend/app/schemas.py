"""Typed contracts for every stage. The API cannot emit a field it has no schema for."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, get_args, get_origin

import re

from pydantic import BaseModel, Field, model_validator


_PSEUDO_FIELD = re.compile(r"(\w+)=\s*('([^']*)'|\"([^\"]*)\"|(\[[^\]]*\]))")


def _parse_pseudo_dict(text: str) -> dict | None:
    """Some models stringify an object: "name='proposed', description='...', conditions=[]"."""
    if "=" not in text:
        return None
    found = {}
    for key, _raw, quoted, dquoted, bracketed in _PSEUDO_FIELD.findall(text):
        if quoted:
            found[key] = quoted
        elif dquoted:
            found[key] = dquoted
        elif bracketed:
            found[key] = [part.strip().strip("'\"") for part in bracketed.strip("[]").split(",") if part.strip()]
    return found or None


FIELD_ALIASES = {
    "actor": "name", "actor_name": "name", "group_name": "group", "affected_group": "group",
    "how_it_produces_effect": "description", "how_it_works": "description", "mechanism_description": "description",
    "why": "why_it_matters", "why_it_matters_here": "why_it_matters", "observable_in": "domain",
    "other_domain": "domain", "text": "statement", "statement_text": "statement", "dimension_name": "dimension",
    "case": "case_id", "id": "case_id", "source_name": "source", "mechanism": "name",
    "adaptation": "change", "adjustment": "change", "modification": "change", "proposed_change": "change",
    "reason": "rationale", "why": "rationale", "effect": "expected_effect", "addresses": "addresses_difference",
    "risk_note": "risk", "lesson": "transferable_lessons", "condition": "case_condition",
}


def _alias(item: dict, model) -> dict:
    """Map the key names models actually use onto the schema's own field names."""
    fields = getattr(model, "model_fields", {})
    out = dict(item)
    for key, target in FIELD_ALIASES.items():
        if key in out and target in fields and not out.get(target):
            out[target] = out.pop(key)
    return out


def _as_model_dict(item, model):
    """A model sometimes answers a list of sentences where a list of objects was asked for."""
    if isinstance(item, model):
        return item.model_dump()
    if isinstance(item, dict):
        return _alias(item, model)
    if isinstance(item, str):
        parsed = _parse_pseudo_dict(item)
        if parsed:
            return parsed
        fields = model.model_fields
        str_fields = [n for n, f in fields.items() if f.annotation is str]
        out = {n: "" for n in str_fields}
        list_fields = [n for n, f in fields.items() if getattr(f.annotation, "__origin__", None) is list]
        out.update({n: [] for n in list_fields})
        if str_fields:
            out[str_fields[0]] = item
        return out
    return {"value": str(item)}


def _stringify_item(item) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("statement", "text", "name", "description", "value", "note", "label"):
            if item.get(key):
                return str(item[key])[:400]
        return "; ".join(f"{k}: {v}" for k, v in item.items())[:400]
    return str(item)[:400]


def _coerce_level(value: str) -> str:
    v = value.lower()
    for key, level in (("household", "household"), ("individual", "individual"), ("family", "household"),
                       ("communit", "group"), ("group", "group"), ("organi", "organization"), ("business", "organization"),
                       ("firm", "organization"), ("institution", "institution"), ("government", "institution"),
                       ("societ", "society"), ("public", "society")):
        if key in v:
            return level
    return "group"


def _coerce_dimension(value: str) -> str:
    v = value.lower()
    for key, dim in (("psych", "psychological"), ("cultur", "cultural"), ("econ", "economic"),
                     ("material", "material_geographic"), ("geograph", "material_geographic"),
                     ("politic", "political_institutional"), ("institution", "political_institutional"),
                     ("histor", "historical")):
        if key in v:
            return dim
    return "economic"


def _coerce_likelihood(value: str) -> str:
    v = value.lower()
    for key, level in (("very_low", "very_low"), ("very low", "very_low"), ("unlikely", "low"), ("low", "low"),
                       ("moderate", "moderate"), ("medium", "moderate"), ("likely", "high"), ("high", "high"),
                       ("very_high", "very_high"), ("very high", "very_high"), ("certain", "very_high")):
        if key in v:
            return level
    return "moderate"


class Loose(BaseModel):
    """Tolerant input: models drift from the schema in predictable ways, and none of those
    are worth failing a run over. Everything here is coercion, never invention."""

    @model_validator(mode="before")
    @classmethod
    def _loosen(cls, data):
        if not isinstance(data, dict):
            return data
        for name, field in cls.model_fields.items():
            ann = field.annotation
            origin = getattr(ann, "__origin__", None)
            args = getattr(ann, "__args__", ())
            value = data.get(name)
            if value is None:
                continue
            item_type = args[0] if args else None
            if origin is list and isinstance(value, str):
                data[name] = [value]
            elif origin is list and isinstance(value, dict):
                if hasattr(item_type, "model_fields") and "name" in getattr(item_type, "model_fields", {}) \
                        and all(isinstance(v, dict) for v in value.values()):
                    data[name] = [{"name": k, **v} for k, v in value.items()]
                elif hasattr(item_type, "model_fields") and "statement" in getattr(item_type, "model_fields", {}) \
                        and value and all(isinstance(v, str) for v in value.values()):
                    # {"economic": "...", "cultural": "..."} -> one circumstance per dimension
                    data[name] = [{"dimension": k, "statement": v} for k, v in value.items()]
                else:
                    data[name] = [value]
            elif ann is str and isinstance(value, list):
                data[name] = " ".join(_stringify_item(item) for item in value)
            elif origin is list and isinstance(value, list):
                if item_type is str:
                    data[name] = [_stringify_item(item) for item in value]
                elif hasattr(item_type, "model_fields") and any(not isinstance(item, (dict, item_type)) for item in value):
                    data[name] = [_as_model_dict(item, item_type) for item in value]
                elif hasattr(item_type, "model_fields"):
                    data[name] = [_alias(item, item_type) if isinstance(item, dict) else item for item in value]
            elif isinstance(value, str) and name == "level":
                data[name] = _coerce_level(value)
            elif isinstance(value, str) and name == "dimension":
                data[name] = _coerce_dimension(value)
            elif isinstance(value, str) and name == "likelihood":
                data[name] = _coerce_likelihood(value)
            elif isinstance(value, str) and name == "net_direction":
                # models answer "net negative", "Net Negative", "negative" and "leaning positive"
                cleaned = value.strip().lower().replace("-", " ").replace("_", " ").split()
                if "positive" in cleaned:
                    data[name] = "net_positive"
                elif "negative" in cleaned:
                    data[name] = "net_negative"
                else:
                    data[name] = "mixed"
        # Literal fields (direction, branch name) have no enum class to default from, and a model that
        # omits or paraphrases them would fail validation outright. Coerce them here.
        for name, field in cls.model_fields.items():
            ann = field.annotation
            if get_origin(ann) is not Literal:
                continue
            allowed = [str(a) for a in get_args(ann)]
            if not allowed:
                continue
            value = data.get(name)
            lowered = str(value).strip().lower() if value is not None else ""
            if not lowered:
                data[name] = "neutral" if "neutral" in allowed else allowed[0]
            elif lowered in allowed:
                data[name] = lowered
            else:
                synonyms = {"favours": ("favour", "support", "help", "strengthen", "reinforce"),
                            "undermines": ("undermin", "weak", "hurt", "erode", "against", "harm"),
                            "neutral": ("neutral", "mixed", "unclear", "none")}
                match = next((a for a in allowed if a in lowered), None)
                if not match:
                    match = next((target for target, words in synonyms.items()
                                  if target in allowed and any(w in lowered for w in words)), None)
                data[name] = match or ("neutral" if "neutral" in allowed else allowed[0])

        for name, field in cls.model_fields.items():
            if name in data:
                continue
            ann = field.annotation
            if ann is str:
                data[name] = ""
            elif getattr(ann, "__origin__", None) is list:
                data[name] = []
            elif isinstance(ann, type) and issubclass(ann, Enum):
                data[name] = _enum_default(name, data)
        return data


def _enum_default(name: str, data: dict) -> str:
    if name == "level":
        return _coerce_level(str(data.get("group", "")))
    if name == "likelihood":
        return "moderate"
    if name == "dimension":
        return _coerce_dimension(str(data.get("case_condition", "")))
    if name == "direction":
        return "neutral"
    if name == "label":
        return "inference"
    if name == "net_direction":
        return "mixed"
    return "inference"


class EvidenceLabel(str, Enum):
    VERIFIED = "verified"          # documented in a cited source
    USER_CLAIM = "user_claim"      # asserted by the person using the app, not verified
    HYPOTHETICAL = "hypothetical"  # a scenario assumption for this analysis only
    HYPOTHESIS = "hypothesis"      # the system's own proposed explanation
    INFERENCE = "inference"        # derived from the above by reasoning


class Dimension(str, Enum):
    PSYCHOLOGICAL = "psychological"
    CULTURAL = "cultural"
    ECONOMIC = "economic"
    MATERIAL_GEOGRAPHIC = "material_geographic"
    POLITICAL_INSTITUTIONAL = "political_institutional"
    HISTORICAL = "historical"


class Level(str, Enum):
    INDIVIDUAL = "individual"
    HOUSEHOLD = "household"
    GROUP = "group"
    ORGANIZATION = "organization"
    INSTITUTION = "institution"
    SOCIETY = "society"


class NetDirection(str, Enum):
    """Which way the effect on this group leans, said out loud instead of hedged in two lists."""
    NET_POSITIVE = "net_positive"
    NET_NEGATIVE = "net_negative"
    MIXED = "mixed"


class Likelihood(str, Enum):
    VERY_LOW = "very_low"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


class Transferability(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Circumstance(Loose):
    dimension: Dimension
    statement: str
    label: EvidenceLabel = EvidenceLabel.USER_CLAIM
    confidence: float = Field(0.5, ge=0, le=1)
    source: str | None = None


class Actor(Loose):
    name: str
    level: Level
    interests: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class Situation(Loose):
    summary: str
    # Which party the decision actually lands on. Named separately because the actor list tends to fill up
    # with the decision-maker and the institutions, and the party that bears the effect is the one that goes
    # missing (customers in a mis-selling case, investors in a collapse).
    main_effect_bearer: str = ""
    actors: list[Actor] = Field(default_factory=list)
    circumstances: list[Circumstance] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class Decision(Loose):
    title: str
    description: str
    objective: str
    decision_maker: str
    alternatives_considered: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class Mechanism(Loose):
    name: str
    description: str
    domain: str
    why_it_matters: str


class CaseSource(Loose):
    title: str
    publisher: str
    year: int | None = None
    url: str | None = None


class Case(Loose):
    case_id: str
    title: str
    location: str
    period: str
    domain: str
    context: str
    circumstances: dict[str, str]
    groups: list[str]
    decision: str
    objectives: list[str]
    documented_outcomes: list[str]
    success_factors: list[str]
    failure_factors: list[str]
    transferable_mechanisms: list[str]
    contextual_limitations: list[str]
    mechanisms: list[str] = Field(default_factory=list)  # short mechanism keys for retrieval
    sources: list[CaseSource]
    evidence_quality: Literal["high", "medium", "low"]
    evidence_note: str
    tags: list[str] = Field(default_factory=list)


class CaseMatch(Loose):
    case_id: str
    title: str
    domain: str
    score: float
    score_breakdown: dict[str, float | str] = Field(default_factory=dict)
    retrieval_reasons: list[str] = Field(default_factory=list)
    shared_mechanisms: list[str] = Field(default_factory=list)
    transferability: Transferability = Transferability.MEDIUM
    transferability_note: str = ""
    evidence_quality: str = "medium"


class CaseAnalysis(Loose):
    case_id: str
    why_succeeded: list[str] = Field(default_factory=list)
    why_failed: list[str] = Field(default_factory=list)
    essential_conditions: list[str] = Field(default_factory=list)
    incidental_conditions: list[str] = Field(default_factory=list)
    transferable_lessons: list[str] = Field(default_factory=list)
    non_transferable: list[str] = Field(default_factory=list)


class ContextDifference(Loose):
    dimension: Dimension
    case_condition: str
    current_condition: str
    direction: Literal["favours", "undermines", "neutral"]
    note: str
    affects: list[str] = Field(default_factory=list)


class Adaptation(Loose):
    change: str
    rationale: str
    addresses_difference: str
    expected_effect: str
    risk: str


class ImpactItem(Loose):
    group: str
    level: Level
    # a benefit list and a disadvantage list with no verdict is a hedge: the reader cannot tell which way
    # the group is expected to end up, and a mechanical scorer cannot either
    net_direction: NetDirection = NetDirection.MIXED
    net_reason: str = ""
    benefits: list[str] = Field(default_factory=list)
    disadvantages: list[str] = Field(default_factory=list)
    direct: list[str] = Field(default_factory=list)
    indirect: list[str] = Field(default_factory=list)
    short_term: list[str] = Field(default_factory=list)
    long_term: list[str] = Field(default_factory=list)
    behavioural_responses: list[str] = Field(default_factory=list)
    adaptation_possibilities: list[str] = Field(default_factory=list)
    likelihood: Likelihood = Likelihood.MODERATE
    label: EvidenceLabel = EvidenceLabel.INFERENCE


class ScenarioBranch(Loose):
    name: Literal["proposed", "adapted", "optimistic", "adverse", "unintended"]
    description: str
    conditions: list[str] = Field(default_factory=list)
    likelihood: Likelihood = Likelihood.MODERATE
    key_risks: list[str] = Field(default_factory=list)


class Prediction(Loose):
    behavioural_response: str
    affected_groups: list[str] = Field(default_factory=list)
    impacts: list[ImpactItem] = Field(default_factory=list)
    branches: list[ScenarioBranch] = Field(default_factory=list)
    confidence: float = Field(0.5, ge=0, le=1)
    confidence_note: str = ""
    confidence_components: dict[str, float] = Field(default_factory=dict)
    confidence_baseline: float | None = None  # the same score with no comparable case
    uncertainty_notes: list[str] = Field(default_factory=list)
    what_would_change: list[str] = Field(default_factory=list)


class MemoryRef(Loose):
    memory_id: str
    backend: Literal["hindsight", "dev"]
    kind: str = "memory"
    text: str
    score: float = 0.0
    source: str = ""
    metadata: dict[str, str] = Field(default_factory=dict)


class MemoryAttribution(Loose):
    memory_id: str
    text: str
    source: str
    changed: list[str] = Field(default_factory=list)   # analysis elements this memory moved
    note: str = ""


class NewInformation(Loose):
    text: str
    label: EvidenceLabel = EvidenceLabel.HYPOTHETICAL
    affects_dimensions: list[Dimension] = Field(default_factory=list)


class Revision(Loose):
    from_version: int
    to_version: int
    new_information: list[NewInformation] = Field(default_factory=list)
    changed_assumptions: list[str] = Field(default_factory=list)
    dereanked_cases: list[str] = Field(default_factory=list)
    promoted_cases: list[str] = Field(default_factory=list)
    likelihood_shifts: list[dict[str, str]] = Field(default_factory=list)
    groups_affected_differently: list[str] = Field(default_factory=list)
    recommendation_status: Literal["holds", "needs_adaptation", "reversed"] = "holds"
    recommendation_note: str = ""
    memory_attributions: list[MemoryAttribution] = Field(default_factory=list)
    what_did_not_change: list[str] = Field(default_factory=list)
    narrative: str = ""


class StageTrace(Loose):
    stage: str
    label: str
    status: Literal["ok", "error", "skipped", "degraded"] = "ok"
    latency_ms: int = 0
    retries: int = 0
    provider: str = ""   # which provider actually answered this stage
    model: str = ""
    detail: str = ""


class Analysis(Loose):
    ablation: str = ""  # "" for a normal run, "memory-off" for the ablation
    analysis_id: str
    scenario_id: str
    version: int
    created_at: datetime
    # true only for a run replayed from the bundled recording; the UI labels it
    recorded: bool = False
    situation: Situation
    decision: Decision
    mechanisms: list[Mechanism] = Field(default_factory=list)
    cases: list[CaseMatch] = Field(default_factory=list)
    case_analyses: list[CaseAnalysis] = Field(default_factory=list)
    context_differences: list[ContextDifference] = Field(default_factory=list)
    adaptations: list[Adaptation] = Field(default_factory=list)
    prediction: Prediction
    memory_refs: list[MemoryRef] = Field(default_factory=list)
    memory_notes: list[str] = Field(default_factory=list)
    # Hindsight's reflection over recorded outcomes: an instruction, not a retrieved passage
    guidance: str = ""
    assumptions: list[str] = Field(default_factory=list)
    evidence_summary: dict[str, int] = Field(default_factory=dict)
    revision: Revision | None = None
    provider: str = ""
    model: str = ""
    is_stub: bool = False
    latency_ms: int = 0
    stages: list[StageTrace] = Field(default_factory=list)


class Scenario(Loose):
    scenario_id: str
    title: str
    decision: str
    context: str
    created_at: datetime
    updated_at: datetime


class ScenarioCreate(Loose):
    title: str = Field(min_length=3, max_length=200)
    decision: str = Field(min_length=10, max_length=4000)
    context: str = Field(min_length=10, max_length=8000)


class ReviseRequest(Loose):
    new_information: str = Field(min_length=3, max_length=4000)
    label: EvidenceLabel = EvidenceLabel.HYPOTHETICAL


class OutcomeReport(Loose):
    """What actually happened, where that can be checked, and whether it is verified."""

    outcome: str = Field(min_length=10, max_length=4000)
    source: str = Field(min_length=3, max_length=500)
    verified: bool = False
    observed_at: str | None = None

    @model_validator(mode="after")
    def _verified_needs_source(self):
        if self.verified and not self.source.strip():
            raise ValueError("a verified outcome needs a source that can be checked")
        if self.verified and len(self.source.strip()) < 3:
            raise ValueError("a verified outcome needs a real source, not a placeholder")
        return self
