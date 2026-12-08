from uuid import UUID
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from database.connection import SessionLocal
from database.models import User
from database.tenant import set_current_user_id, reset_current_user_id
from core_security import decode_access_token
import jwt

_bearer=HTTPBearer(auto_error=False)

async def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.", headers={"WWW-Authenticate":"Bearer"})
    try:
        payload=decode_access_token(credentials.credentials)
        user_id=UUID(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid or expired access token.", headers={"WWW-Authenticate":"Bearer"})
    with SessionLocal() as session:
        user=session.scalar(select(User).where(User.id==user_id, User.is_active.is_(True)))
        if user is None:
            raise HTTPException(status_code=401, detail="Account is unavailable.")
        # Copy only safe, immutable identity fields to request state.
        identity={"id":user.id,"email":user.email,"role":user.role,"full_name":user.full_name}
    token=set_current_user_id(identity["id"])
    request.state.user=identity
    try:
        yield identity
    finally:
        reset_current_user_id(token)

async def require_admin(user=Depends(get_current_user)):
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator permission required.")
    return user
