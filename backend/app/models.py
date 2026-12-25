from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

LEGACY_USER_ID = "legacy"
LOCAL_USER_ID = "local"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Word(Base):
    __tablename__ = "words"
    __table_args__ = (UniqueConstraint("user_id", "surface", name="uq_words_user_surface"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True, default=LOCAL_USER_ID)
    surface: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    reading: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    meaning: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    pos: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    practice_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_practiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class GrammarPoint(Base):
    __tablename__ = "grammar_points"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_grammar_user_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True, default=LOCAL_USER_ID)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    pattern: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    example: Mapped[str] = mapped_column(Text, nullable=False, default="")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    practice_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_practiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AppSettings(Base):
    __tablename__ = "app_settings"
    __table_args__ = (UniqueConstraint("user_id", name="uq_app_settings_user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True, default=LOCAL_USER_ID)
    furigana_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    politeness_hint_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    grammar_hint_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    direction_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="alternating")
    politeness_style: Mapped[str] = mapped_column(String(32), nullable=False, default="mixed")
    new_words_min: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    new_words_max: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    llm_model_override: Mapped[str | None] = mapped_column(String(160))
    last_direction: Mapped[str | None] = mapped_column(String(32))
    prompt_templates: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)
    generation_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="auto")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class PracticeQueueItem(Base):
    __tablename__ = "practice_queue"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True, default=LOCAL_USER_ID)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)
    japanese: Mapped[str] = mapped_column(Text, nullable=False)
    english: Mapped[str] = mapped_column(Text, nullable=False)
    politeness: Mapped[str] = mapped_column(String(16), nullable=False)
    tokens: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    grammar_name: Mapped[str | None] = mapped_column(String(160))
    grammar_pattern: Mapped[str | None] = mapped_column(String(240))
    known_word_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    known_word_terms: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    new_words: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_rating: Mapped[str | None] = mapped_column(String(16))
    easy_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class ReviewHistory(Base):
    __tablename__ = "review_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    queue_item_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("practice_queue.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)
    politeness: Mapped[str] = mapped_column(String(16), nullable=False)
    grammar_name: Mapped[str | None] = mapped_column(String(160))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class UserApiToken(Base):
    __tablename__ = "user_api_tokens"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_user_api_tokens_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    token_prefix: Mapped[str] = mapped_column(String(24), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
