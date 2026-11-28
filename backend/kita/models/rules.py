from datetime import date
from decimal import Decimal

from sqlalchemy import Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, UUIDPk


class Rule(UUIDPk, Base):
    """A versioned fee or tax rule with its source. Global, not seller-scoped."""

    __tablename__ = "rules"
    __table_args__ = (UniqueConstraint("key", "effective_from"),)

    key: Mapped[str] = mapped_column(String(120))
    value: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    source_url: Mapped[str | None]
    note: Mapped[str]
    illustrative: Mapped[bool]
