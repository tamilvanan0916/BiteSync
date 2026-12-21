"""SQLAlchemy 2.x declarative base and minimal Phase 4 schema metadata."""

from sqlalchemy import String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base declarative class for BiteSync ORM models."""


class SchemaMeta(Base):
    """Minimal key-value schema metadata table for Phase 4 foundation."""

    __tablename__ = "schema_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(256), nullable=False)
