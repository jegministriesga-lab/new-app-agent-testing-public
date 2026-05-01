"""SQLite + SQLAlchemy schema for the fixture app."""

from __future__ import annotations

from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship


class Base(DeclarativeBase):
    pass


class Request(Base):
    __tablename__ = "requests"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False)
    title = Column(String, nullable=False)
    body = Column(String, nullable=False)
    status = Column(String, nullable=False, default="pending")
    is_test = Column(Boolean, nullable=False, default=False)
    test_run_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    request_id = Column(Integer, ForeignKey("requests.id"), nullable=False)
    actor_user_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    is_test = Column(Boolean, nullable=False, default=False)
    test_run_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


def make_engine(url: str = "sqlite:///./fixture_app.db"):
    eng = create_engine(url, future=True)
    Base.metadata.create_all(eng)
    return eng
