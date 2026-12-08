from uuid import UUID

from sqlalchemy import select
from database.connection import SessionLocal
from database.models import UserSettings, UserProviderCredential
from database.tenant_session import tenant_session, require_user_id
from core_security import encrypt_secret


class SettingsService:
    def get(self, user_id: UUID):
        user_id = require_user_id(user_id)
        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(select(UserSettings).where(UserSettings.user_id == user_id))
            if row is None:
                return {"provider": "openai", "model": "openai/gpt-4o-mini",
                        "temperature": 0.2, "max_tokens": 4096,
                        "api_key_configured": False}
            credential = session.scalar(select(UserProviderCredential.id).where(
                UserProviderCredential.user_id == user_id,
                UserProviderCredential.provider == row.provider))
            return {"provider": row.provider, "model": row.model,
                    "temperature": row.temperature, "max_tokens": row.max_tokens,
                    "api_key_configured": credential is not None}

    def update(self, user_id: UUID, provider: str, model: str,
               temperature: float, max_tokens: int):
        user_id = require_user_id(user_id)
        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(select(UserSettings).where(UserSettings.user_id == user_id))
            if row is None:
                row = UserSettings(user_id=user_id)
                session.add(row)
            row.provider = provider.strip().lower()
            clean_model = model.strip()
            row.model = clean_model if "/" in clean_model else f"{row.provider}/{clean_model}"
            row.temperature = temperature
            row.max_tokens = max_tokens
        return self.get(user_id)

    def set_key(self, user_id: UUID, provider: str, api_key: str):
        user_id = require_user_id(user_id)
        encrypted = encrypt_secret(api_key)
        clean_provider = provider.strip().lower()
        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(select(UserProviderCredential).where(
                UserProviderCredential.user_id == user_id,
                UserProviderCredential.provider == clean_provider))
            if row is None:
                session.add(UserProviderCredential(user_id=user_id,
                    provider=clean_provider, encrypted_api_key=encrypted))
            else:
                row.encrypted_api_key = encrypted
        return {"provider": clean_provider, "api_key_configured": True}

    def delete_key(self, user_id: UUID, provider: str):
        user_id = require_user_id(user_id)
        clean_provider = provider.strip().lower()
        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(select(UserProviderCredential).where(
                UserProviderCredential.user_id == user_id,
                UserProviderCredential.provider == clean_provider))
            if row:
                session.delete(row)
