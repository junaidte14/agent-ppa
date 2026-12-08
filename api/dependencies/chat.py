
from fastapi import Depends, HTTPException
from sqlalchemy import select

from api.dependencies.auth import get_current_user
from config import settings
from core_security import decrypt_secret
from database.connection import SessionLocal
from database.models import UserSettings, UserProviderCredential
from database.tenant_session import tenant_session
from litellm_adapter import LiteLLMAdapter
from llm_interface import LLMClient
from tools.policy import DEFAULT_TOOL_POLICY, ToolPolicy
from tools.registry import TOOL_REGISTRY
from services.agent_execution_service import AgentExecutionService


def get_llm(current_user: dict = Depends(get_current_user)) -> LLMClient:
    user_id = current_user["id"]
    role = current_user["role"]

    with tenant_session(SessionLocal, user_id) as session:
        preference = session.scalar(
            select(UserSettings).where(
                UserSettings.user_id == user_id
            )
        )

        # Use the configured default model when the user has not
        # saved individual model preferences.
        model = preference.model if preference else settings.model

        # Determine the provider from the saved preference, or infer
        # it from the default model configuration.
        if preference:
            provider = preference.provider.strip().lower()
        else:
            provider = (
                model.split("/", 1)[0].strip().lower()
                if "/" in model
                else "openai"
            )

        api_key = None

        # Admin accounts use the server-managed Groq credential.
        if role == "admin" and provider == "groq":
            api_key = settings.groq_api_key

            if not api_key:
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "The server-managed Groq API key is not configured. "
                        "Please contact the administrator."
                    ),
                )

        else:
            # Regular users must use their own stored credential.
            # Admins selecting a non-Groq provider also retain the
            # existing provider-specific credential behavior.
            credential = session.scalar(
                select(UserProviderCredential).where(
                    UserProviderCredential.user_id == user_id,
                    UserProviderCredential.provider == provider,
                )
            )

            if credential is None:
                raise HTTPException(
                    status_code=503,
                    detail=(
                        f"No API key is configured for provider '{provider}'. "
                        "Please configure your API key in settings."
                    ),
                )

            api_key = decrypt_secret(
                credential.encrypted_api_key
            )

        return LiteLLMAdapter(
            model=model,
            api_key=api_key,
            temperature=(
                preference.temperature if preference else None
            ),
            max_tokens=(
                preference.max_tokens if preference else None
            ),
        )

def get_agent_execution_service(
    llm: LLMClient = Depends(get_llm),
    current_user: dict = Depends(get_current_user),
) -> AgentExecutionService:
    return AgentExecutionService(
        llm=llm,
        policy=DEFAULT_TOOL_POLICY,
        user_id=current_user["id"],
    )


APPROVAL_REQUIRED_PERMISSIONS = frozenset(
    tool.required_permission
    for tool in TOOL_REGISTRY.values()
    if tool.requires_approval
)

WEB_TOOL_POLICY = ToolPolicy(
    allowed_permissions=frozenset(
        permission
        for permission in DEFAULT_TOOL_POLICY.allowed_permissions
        if permission not in APPROVAL_REQUIRED_PERMISSIONS
    )
)
