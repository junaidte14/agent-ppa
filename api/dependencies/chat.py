
from fastapi import Depends

from litellm_adapter import LiteLLMAdapter
from llm_interface import LLMClient

from tools.policy import DEFAULT_TOOL_POLICY, ToolPolicy
from tools.registry import TOOL_REGISTRY

from services.agent_execution_service import AgentExecutionService


def get_llm() -> LLMClient:
    return LiteLLMAdapter()


def get_agent_execution_service(
    llm: LLMClient = Depends(get_llm),
) -> AgentExecutionService:
    return AgentExecutionService(
        llm=llm,
        policy=DEFAULT_TOOL_POLICY,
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
