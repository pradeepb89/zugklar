from __future__ import annotations

import json
import os
from datetime import date, datetime

from sqlalchemy import (Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text, create_engine,
                        select)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import settings
from .services.validator import STATUS_LABEL


def _db_url() -> str:
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


_url = _db_url()
if _url.startswith("sqlite:///"):
    os.makedirs(os.path.dirname(_url[len("sqlite:///"):]) or ".", exist_ok=True)
engine = create_engine(_url, pool_pre_ping=True,
                       connect_args={"check_same_thread": False} if _url.startswith("sqlite") else {})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    berater_nr: Mapped[str] = mapped_column(String(20), default="")
    mandant_nr: Mapped[str] = mapped_column(String(20), default="")
    skr: Mapped[str] = mapped_column(String(10), default="SKR03")
    wj_beginn_monat: Mapped[int] = mapped_column(Integer, default=1)
    sachkontenlaenge: Mapped[int] = mapped_column(Integer, default=4)
    accounts_json: Mapped[str] = mapped_column(Text, default="{}")
    # seller defaults for the converter
    profile_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    def accounts(self) -> dict:
        return {k: v for k, v in json.loads(self.accounts_json or "{}").items() if v}

    def seller_profile(self) -> dict:
        return json.loads(self.profile_json or "{}")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    direction: Mapped[str] = mapped_column(String(3), default="in")  # in | out
    source: Mapped[str] = mapped_column(String(20), default="upload")  # upload | konverter | email
    filename: Mapped[str] = mapped_column(String(300), default="")
    original: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    xml: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="entwurf")  # gueltig|warnung|fehlerhaft|entwurf
    profile: Mapped[str] = mapped_column(String(120), default="")
    number: Mapped[str] = mapped_column(String(120), default="")
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    seller_name: Mapped[str] = mapped_column(String(300), default="")
    buyer_name: Mapped[str] = mapped_column(String(300), default="")
    net: Mapped[str] = mapped_column(String(30), default="")
    tax: Mapped[str] = mapped_column(String(30), default="")
    gross: Mapped[str] = mapped_column(String(30), default="")
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    report_json: Mapped[str] = mapped_column(Text, default="{}")
    draft_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    @property
    def status_label(self) -> str:
        return STATUS_LABEL.get(self.status, "Entwurf")

    def report(self) -> dict:
        return json.loads(self.report_json or "{}")

    def fields(self) -> dict:
        return self.report().get("fields") or {}

    def draft(self) -> dict:
        return json.loads(self.draft_json or "{}")


def init_db():
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


__all__ = ["Organization", "User", "Invoice", "SessionLocal", "init_db", "get_db", "select", "Session"]
