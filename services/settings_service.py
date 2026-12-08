
from uuid import UUID

from sqlalchemy import select

from config import settings
from core_security import encrypt_secret
from database.connection import SessionLocal
from database.models import UserSettings, UserProviderCredential
from database.tenant_session import tenant_session, require_user_id


class SettingsService:

    def get(self, user_id: UUID, role: str = "user"):
        user_id = require_user_id(user_id)

        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(
                select(UserSettings).where(
                    UserSettings.user_id == user_id
                )
            )

            if row is None:
                model = settings.model
                provider = (
                    model.split("/", 1)[0].strip().lower()
                    if "/" in model
                    else "openai"
                )
                temperature = 0.2
                max_tokens = 4096
            else:
                provider = row.provider.strip().lower()
                model = row.model
                temperature = row.temperature
                max_tokens = row.max_tokens

            # Admin Groq credentials are managed by the server.
            if role == "admin" and provider == "groq":
                api_key_configured = bool(settings.groq_api_key)

            else:
                credential = session.scalar(
                    select(UserProviderCredential.id).where(
                        UserProviderCredential.user_id == user_id,
                        UserProviderCredential.provider == provider,
                    )
                )
                api_key_configured = credential is not None

            return {
                "provider": provider,
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "api_key_configured": api_key_configured,
            }

    def update(
        self,
        user_id: UUID,
        provider: str,
        model: str,
        temperature: float,
        max_tokens: int,
        role: str = "user",
    ):
        user_id = require_user_id(user_id)

        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(
                select(UserSettings).where(
                    UserSettings.user_id == user_id
                )
            )

            if row is None:
                row = UserSettings(user_id=user_id)
                session.add(row)

            row.provider = provider.strip().lower()

            clean_model = model.strip()
            row.model = (
                clean_model
                if "/" in clean_model
                else f"{row.provider}/{clean_model}"
            )

            row.temperature = temperature
            row.max_tokens = max_tokens

        return self.get(user_id, role)

    def set_key(
        self,
        user_id: UUID,
        provider: str,
        api_key: str,
    ):
        user_id = require_user_id(user_id)

        encrypted = encrypt_secret(api_key)
        clean_provider = provider.strip().lower()

        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(
                select(UserProviderCredential).where(
                    UserProviderCredential.user_id == user_id,
                    UserProviderCredential.provider == clean_provider,
                )
            )

            if row is None:
                session.add(
                    UserProviderCredential(
                        user_id=user_id,
                        provider=clean_provider,
                        encrypted_api_key=encrypted,
                    )
                )
            else:
                row.encrypted_api_key = encrypted

        return {
            "provider": clean_provider,
            "api_key_configured": True,
        }

    def delete_key(self, user_id: UUID, provider: str):
        user_id = require_user_id(user_id)
        clean_provider = provider.strip().lower()

        with tenant_session(SessionLocal, user_id) as session:
            row = session.scalar(
                select(UserProviderCredential).where(
                    UserProviderCredential.user_id == user_id,
                    UserProviderCredential.provider == clean_provider,
                )
            )

            if row:
                session.delete(row)
