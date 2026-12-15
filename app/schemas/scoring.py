"""Lead scoring API models (stage 11.1)."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

NicheValue = Literal["HIGH", "MEDIUM", "LOW"]
MAX_NICHE_VALUES = 5000


class FactorWeights(BaseModel):
    """Positive factors. The score is the share of their total that a lead earns."""

    website: int = Field(default=35, ge=0, le=100)
    reachability: int = Field(default=20, ge=0, le=100)
    online: int = Field(default=10, ge=0, le=100)
    active: int = Field(default=10, ge=0, le=100)
    niche: int = Field(default=15, ge=0, le=100)
    response: int = Field(default=10, ge=0, le=100)


class Penalties(BaseModel):
    """Points taken from the 0-100 score."""

    closed: int = Field(default=50, ge=0, le=100)
    rejected: int = Field(default=30, ge=0, le=100)


class Thresholds(BaseModel):
    hot: int = Field(default=70, ge=1, le=100)
    warm: int = Field(default=40, ge=0, le=99)

    @model_validator(mode="after")
    def _order(self):
        if self.warm >= self.hot:
            raise ValueError("Поріг «теплий» має бути меншим за поріг «гарячий»")
        return self


class ScoringRulesIn(BaseModel):
    weights: FactorWeights = Field(default_factory=FactorWeights)
    penalties: Penalties = Field(default_factory=Penalties)
    thresholds: Thresholds = Field(default_factory=Thresholds)
    # category id (as text) -> value of the niche for the user's services
    niche_values: dict[str, NicheValue] = Field(default_factory=dict)

    @field_validator("niche_values")
    @classmethod
    def _check_niches(cls, values: dict) -> dict:
        if len(values) > MAX_NICHE_VALUES:
            raise ValueError("Забагато категорій")
        for key in values:
            if not key.isdigit() or int(key) < 1:
                raise ValueError("Невідома категорія")
        return values

    @model_validator(mode="after")
    def _some_weight(self):
        if sum(self.weights.model_dump().values()) <= 0:
            raise ValueError("Хоча б один фактор має мати вагу більше 0")
        return self


class ScoringRules(ScoringRulesIn):
    revision: int = 0
    version: str = ""
    updated_at: Optional[datetime] = None


class FactorOut(BaseModel):
    key: str
    label: str
    kind: Literal["factor", "penalty"] = "factor"
    weight: int
    # most points the factor can give on the 0-100 scale (weight / total of weights)
    max_points: float = 0
    known: bool
    # 0..1 share of the weight that is earned (factors); None when unknown
    fraction: Optional[float] = None
    points: float = 0
    detail: str
    hint: Optional[str] = None  # verify_website | add_contact | set_niche | log_interaction


class ScoreOut(BaseModel):
    business_id: int
    score: int
    tier: str
    tier_label: str
    completeness: int
    excluded_reason: Optional[str] = None
    factors: list[FactorOut]
    penalties: list[FactorOut]
    rules_version: str
    computed_at: Optional[datetime] = None
    fresh: bool = True


class ScoringStatus(BaseModel):
    ready: bool
    total: int = 0
    scored: int = 0
    stale: int = 0
    running: bool = False
    background: bool = False
    rules_version: str = ""
    last_run_at: Optional[datetime] = None
    tiers: dict[str, int] = Field(default_factory=dict)


class FactorInfo(BaseModel):
    key: str
    label: str
    help: str


class NicheCategory(BaseModel):
    id: int
    name: str
    is_active: bool = True
    value: Optional[NicheValue] = None
    leads: int = 0


class ScoringRulesResponse(BaseModel):
    rules: ScoringRules
    factors: list[FactorInfo]
    penalties: list[FactorInfo]
    categories: list[NicheCategory]
    status: ScoringStatus
