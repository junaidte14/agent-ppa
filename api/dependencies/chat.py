from fastapi import Depends
from api.dependencies.auth import get_current_user
from sqlalchemy import select
from database.connection import SessionLocal
from database.models import UserSettings, UserProviderCredential
from database.tenant_session import tenant_session
from core_security import decrypt_secret
from litellm_adapter import LiteLLMAdapter
from llm_interface import LLMClient
from tools.policy import DEFAULT_TOOL_POLICY, ToolPolicy
from tools.registry import TOOL_REGISTRY
from services.agent_execution_service import AgentExecutionService

def get_llm(current_user: dict = Depends(get_current_user)) -> LLMClient:
    user_id = current_user["id"]
    with tenant_session(SessionLocal, user_id) as session:
        preference = session.scalar(
            select(UserSettings).where(UserSettings.user_id == user_id)
        )
        if preference is None:
            return LiteLLMAdapter()
        credential = session.scalar(
            select(UserProviderCredential).where(
                UserProviderCredential.user_id == user_id,
                UserProviderCredential.provider == preference.provider,
            )
        )
        api_key = decrypt_secret(credential.encrypted_api_key) if credential else None
        return LiteLLMAdapter(
            model=preference.model,
            api_key=api_key,
            temperature=preference.temperature,
            max_tokens=preference.max_tokens,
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

APPROVAL_REQUIRED_PERMISSIONS=frozenset(tool.required_permission for tool in TOOL_REGISTRY.values() if tool.requires_approval)
WEB_TOOL_POLICY=ToolPolicy(allowed_permissions=frozenset(permission for permission in DEFAULT_TOOL_POLICY.allowed_permissions if permission not in APPROVAL_REQUIRED_PERMISSIONS))
