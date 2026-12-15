"""Lead scoring (stage 11.1): the stored 0-100 score of each lead and its explanation.

One row per live business. The row is a cache of a pure calculation over the lead's
own data (website status, contacts, CRM status, interactions, OSM tags, niche value);
it never changes those data, the manual priority or the website status. rules_version
says which rules produced it ("<engine>:<settings revision>"): a row with another
version is recalculated. A missing row means "not calculated yet" and is shown as such.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import utcnow


class ScoreTier:
    HOT = "HOT"
    WARM = "WARM"
    COLD = "COLD"
    # DO_NOT_CONTACT / CLIENT: not ranked for "whom to contact first" (score 0).
    EXCLUDED = "EXCLUDED"

    ALL = (HOT, WARM, COLD, EXCLUDED)
    LABELS = {HOT: "Гарячий", WARM: "Теплий", COLD: "Холодний", EXCLUDED: "Виключено"}
    # Filter value: leads that have no score row yet.
    NONE = "NONE"


class LeadScore(Base):
    __tablename__ = "lead_scores"
    __table_args__ = (
        Index("ix_lead_scores_score", "score"),
        Index("ix_lead_scores_tier_score", "tier", "score"),
    )

    business_id: Mapped[int] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True
    )
    score: Mapped[int] = mapped_column(Integer)
    tier: Mapped[str] = mapped_column(String(10))
    # Share (0-100 %) of the positive weight whose data is known.
    completeness: Mapped[int] = mapped_column(Integer)
    breakdown: Mapped[Any] = mapped_column(JSON)
    rules_version: Mapped[str] = mapped_column(String(20))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
