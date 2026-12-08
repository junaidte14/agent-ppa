
from fastapi import APIRouter, Depends, HTTPException, Response

from api.dependencies.auth import get_current_user
from api.schemas.settings import SettingsUpdateRequest, ApiKeyRequest
from services.settings_service import SettingsService


router = APIRouter(
    prefix="/api/settings",
    tags=["User settings"],
)

service = SettingsService()


@router.get("")
def get_settings(user=Depends(get_current_user)):
    return service.get(
        user["id"],
        user["role"],
    )


@router.put("")
def update_settings(
    body: SettingsUpdateRequest,
    user=Depends(get_current_user),
):
    return service.update(
        user["id"],
        body.provider,
        body.model,
        body.temperature,
        body.max_tokens,
        user["role"],
    )


@router.put("/provider-credentials")
def set_provider_key(
    body: ApiKeyRequest,
    user=Depends(get_current_user),
):
    try:
        return service.set_key(
            user["id"],
            body.provider,
            body.api_key,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc


@router.delete(
    "/provider-credentials/{provider}",
    status_code=204,
)
def delete_provider_key(
    provider: str,
    user=Depends(get_current_user),
):
    service.delete_key(
        user["id"],
        provider,
    )

    return Response(status_code=204)
