from datetime import datetime
from uuid import UUID
from sqlalchemy import DateTime, ForeignKey, Float, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column
from database.base import Base

class UserSettings(Base):
    __tablename__ = "user_settings"
    __table_args__ = (UniqueConstraint("user_id", name="uq_user_settings_user_id"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'openai'"))
    model: Mapped[str] = mapped_column(String(160), nullable=False, server_default=text("'openai/gpt-4o-mini'"))
    temperature: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("0.2"))
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("4096"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
