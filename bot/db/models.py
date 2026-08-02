import enum
from sqlalchemy import (
    Column, Integer, BigInteger, String, DateTime, Boolean, Text,
    ForeignKey, Enum as SAEnum, func, Index
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class UserRole(str, enum.Enum):
    client = "client"
    coach = "coach"
    admin = "admin"


class CoachStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    suspended = "suspended"


class SessionStatus(str, enum.Enum):
    active = "active"
    closed = "closed"


class SenderRole(str, enum.Enum):
    client = "client"
    coach = "coach"


class LedgerReason(str, enum.Enum):
    purchase = "purchase"
    message = "message"
    refund = "refund"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    telegram_id = Column(BigInteger, unique=True, nullable=False)
    role = Column(SAEnum(UserRole, native_enum=False), nullable=False)
    username = Column(String, nullable=True)
    display_name = Column(String, nullable=False)
    email = Column(String, nullable=True)
    phone_number = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Coach(Base):
    __tablename__ = "coaches"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String, nullable=False)
    bio = Column(String, nullable=False)
    photo_file_id = Column(String, nullable=True)
    tokens_per_message = Column(Integer, nullable=False)
    status = Column(SAEnum(CoachStatus, native_enum=False), default=CoachStatus.pending, nullable=False)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_ai = Column(Boolean, default=False, nullable=False)
    ai_persona = Column(Text, nullable=True)
    voice_id = Column(String, nullable=True)


class TokenBalance(Base):
    __tablename__ = "token_balance"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    balance = Column(Integer, default=0, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TokenLedger(Base):
    __tablename__ = "token_ledger"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    delta = Column(Integer, nullable=False)
    reason = Column(SAEnum(LedgerReason, native_enum=False), nullable=False)
    ref_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# Purchases must not be double-credited for the same Culqi order_id (ref_id).
# Scoped to reason == 'purchase' only — message billing (bot/proxy.py) legitimately
# reuses the same ref_id (the session id) across many per-message ledger rows.
Index(
    "uq_token_ledger_purchase_ref_id",
    TokenLedger.ref_id,
    unique=True,
    sqlite_where=TokenLedger.reason == LedgerReason.purchase,
    postgresql_where=TokenLedger.reason == LedgerReason.purchase,
)


class Session(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    coach_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    status = Column(SAEnum(SessionStatus, native_enum=False), default=SessionStatus.active, nullable=False)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    closed_at = Column(DateTime(timezone=True), nullable=True)


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    sender_role = Column(SAEnum(SenderRole, native_enum=False), nullable=False)
    telegram_message_id = Column(Integer, nullable=False)
    tokens_charged = Column(Integer, default=0, nullable=False)
    text = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class WebAuthSession(Base):
    __tablename__ = "web_auth_sessions"
    id = Column(Integer, primary_key=True)
    token = Column(String, unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
