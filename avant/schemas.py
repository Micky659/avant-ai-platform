"""Typed contracts. Everything an agent returns is validated against one of these models,
and the plan a user edits in the browser is a `Plan`."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# --------------------------------------------------------------------------- plan

Stance = Literal["support", "modify", "oppose", "abstain"]


class Decision(BaseModel):
    """One method decision with its reason, shown as a card in the plan studio."""

    choice: str
    why: str = ""
    alternatives: list[str] = Field(default_factory=list)


class CouncilRole(BaseModel):
    id: str
    name: str
    perspective: str = ""
    interests: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=lambda: ["search_corpus"])
    model_class: Literal["fast", "balanced", "deep"] = "balanced"


class CouncilPlan(BaseModel):
    enabled: bool = False                # kept in step with modules["council"] by the policy
    why: str = ""
    motion: str = ""
    options: list[str] = Field(default_factory=list)
    criteria: list[str] = Field(default_factory=list)
    protocol: str = "independent_chair"
    rounds: int = 1
    roles: list[CouncilRole] = Field(default_factory=list)
    chair_brief: str = "Collect the strongest objections. Do not weigh, count or total anything."


class Guardrails(BaseModel):
    citation_policy: Literal["strict", "flag", "off"] = "strict"
    min_shared: float = 0.18            # only used without a model: share of words found in the cited passage
    injection_shield: bool = True
    max_llm_calls: int = 80
    max_minutes: int = 20               # waiting for a person does not count
    max_tokens: int = 300_000
    tool_whitelist_enforced: bool = True
    evidence_gate: bool = True
    release_gate: bool = True


class Step(BaseModel):
    id: str
    kind: str
    title: str = ""
    description: str = ""
    rationale: str = ""
    depends_on: list[str] = Field(default_factory=list)
    method: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    tools: list[str] = Field(default_factory=list)
    agent: str | None = None
    model_class: Literal["fast", "balanced", "deep"] = "balanced"
    gate: bool = False


class PolicyNote(BaseModel):
    level: Literal["info", "warning", "error"]
    message: str
    step: str | None = None
    fixed: bool = False


class CriticReview(BaseModel):
    verdict: Literal["approve", "revise"] = "approve"
    summary: str = ""
    issues: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)


class Estimates(BaseModel):
    llm_calls: int = 0
    minutes: float = 0.0
    chunks: int = 0


class Plan(BaseModel):
    id: str = ""
    project_id: str = ""
    version: int = 1
    title: str
    objective: str
    interpretation: str = ""
    audience: str = "Researchers and decision makers"
    deliverables: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    modules: dict[str, bool] = Field(default_factory=dict)
    module_reasons: dict[str, str] = Field(default_factory=dict)
    decisions: dict[str, Decision] = Field(default_factory=dict)
    council: CouncilPlan = Field(default_factory=CouncilPlan)
    guardrails: Guardrails = Field(default_factory=Guardrails)
    steps: list[Step] = Field(default_factory=list)
    critic: CriticReview | None = None
    policy: list[PolicyNote] = Field(default_factory=list)
    estimates: Estimates = Field(default_factory=Estimates)
    status: Literal["draft", "approved"] = "draft"
    planner: str = ""


# ------------------------------------------------------------------ planner output


class RoleDraft(BaseModel):
    name: str
    perspective: str = ""
    interests: list[str] = Field(default_factory=list)


class PlanDraft(BaseModel):
    """What the planner agent writes. The orchestrator expands it into a full `Plan`."""

    title: str
    interpretation: str
    audience: str = "Researchers and decision makers"
    deliverables: list[str] = Field(default_factory=list)
    questions: list[str] = Field(min_length=1, max_length=8)
    use_knowledge_graph: bool = False
    knowledge_graph_reason: str = ""
    use_council: bool = False
    council_reason: str = ""
    use_scenarios: bool = False
    scenarios_reason: str = ""
    chunking: str = "sentence"
    chunking_reason: str = ""
    retrieval: str = "hybrid"
    retrieval_reason: str = ""
    kg_method: str = "cooccurrence"
    council_protocol: str = "independent_chair"
    council_protocol_reason: str = ""
    council_motion: str = ""
    council_options: list[str] = Field(default_factory=list)
    council_criteria: list[str] = Field(default_factory=list)
    council_roles: list[RoleDraft] = Field(default_factory=list)

    @field_validator("questions")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return [q.strip() for q in v if q and q.strip()]


# -------------------------------------------------------------------- agent outputs


class Repair(BaseModel):
    n: int
    text: str = Field("", max_length=1500, description="The new sentence with its citation. Empty to drop the sentence.")


class RepairSet(BaseModel):
    repairs: list[Repair] = Field(max_length=30)


class Fit(BaseModel):
    n: int
    fits: Literal["yes", "partly", "no"]
    why: str = Field(max_length=300)


class Screening(BaseModel):
    items: list[Fit] = Field(max_length=40)


class QuerySet(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=6)


class Paragraph(BaseModel):
    text: str


class Section(BaseModel):
    heading: str
    paragraphs: list[Paragraph]


class ReportDraft(BaseModel):
    title: str
    executive_summary: str
    sections: list[Section] = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)


class OptionAssessment(BaseModel):
    option: str
    stance: Stance
    rationale: str
    conditions: list[str] = Field(default_factory=list)


class RolePosition(BaseModel):
    summary: str
    assessments: list[OptionAssessment]


class Objection(BaseModel):
    """Something a real person might say. It is a question to prepare for, never a finding."""

    option: str
    objection: str = Field(description="One sentence, as a critic would put it")
    raised_by: str = Field(description="The simulated role it came from")
    sources: list[str] = Field(default_factory=list, description="Passage ids such as S3, if any passage touches on it")
    answer_with: str = Field("", description="What evidence would answer it")


class Objections(BaseModel):
    objections: list[Objection] = Field(max_length=12)


class ToolCall(BaseModel):
    """One turn of the bounded tool loop: either a tool request or the final answer."""

    action: Literal["search_corpus", "read_source", "kg_neighbors", "final"]
    query: str = ""
    source_id: str = ""
    entity: str = ""
    note: str = ""


class Relation(BaseModel):
    subject: str
    relation: str
    object: str
    source: str


class RelationSet(BaseModel):
    relations: list[Relation] = Field(default_factory=list)


class Theme(BaseModel):
    label: str
    summary: str


class Driver(BaseModel):
    name: str
    importance: int = Field(ge=1, le=5)
    uncertainty: int = Field(ge=1, le=5)
    poles: list[str] = Field(min_length=2, max_length=2)
    evidence: str = ""


class DriverSet(BaseModel):
    drivers: list[Driver] = Field(min_length=2, max_length=8)


class Scenario(BaseModel):
    name: str
    narrative: str
    signposts: list[str] = Field(default_factory=list)


class ScenarioSet(BaseModel):
    scenarios: list[Scenario] = Field(min_length=1, max_length=5)
