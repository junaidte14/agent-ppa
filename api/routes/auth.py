from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from database.connection import SessionLocal
from database.models import User
from api.dependencies.auth import get_current_user
from api.schemas.auth import RegisterRequest,LoginRequest,TokenResponse,RefreshRequest,LogoutRequest,ForgotPasswordRequest,ResetPasswordRequest,ProfileUpdateRequest,ChangePasswordRequest
from services.auth_service import AuthService

router=APIRouter(prefix="/api/auth",tags=["Authentication"])
service=AuthService()

@router.post("/register",response_model=TokenResponse,status_code=201)
def register(body:RegisterRequest):
    try: return service.register(str(body.email),body.full_name,body.password)
    except ValueError as exc: raise HTTPException(409 if "already exists" in str(exc) else 422,detail=str(exc)) from exc

@router.post("/login",response_model=TokenResponse)
def login(body:LoginRequest):
    try: return service.login(str(body.email),body.password)
    except ValueError as exc: raise HTTPException(401,detail=str(exc),headers={"WWW-Authenticate":"Bearer"}) from exc

@router.post("/refresh",response_model=TokenResponse)
def refresh(body:RefreshRequest):
    try: return service.refresh(body.refresh_token)
    except ValueError as exc: raise HTTPException(401,detail=str(exc)) from exc

@router.post("/logout",status_code=204)
def logout(body:LogoutRequest):
    service.logout(body.refresh_token); return None

@router.post("/forgot-password",status_code=202)
def forgot_password(body:ForgotPasswordRequest):
    service.request_password_reset(str(body.email))
    return {"message":"If an account exists for that email, password-reset instructions will be sent."}

@router.post("/reset-password",status_code=204)
def reset_password(body:ResetPasswordRequest):
    try: service.reset_password(body.token,body.new_password)
    except ValueError as exc: raise HTTPException(400,detail=str(exc)) from exc
    return None

@router.get("/me")
def me(user=Depends(get_current_user)):
    return {"id":str(user["id"]),"email":user["email"],"full_name":user["full_name"],"role":user["role"]}

@router.patch("/me")
def update_me(body:ProfileUpdateRequest,user=Depends(get_current_user)):
    name=body.full_name.strip()
    if not name: raise HTTPException(422,detail="Full name is required.")
    with SessionLocal.begin() as session:
        row=session.get(User,user["id"]); row.full_name=name
    return {"id":str(user["id"]),"email":user["email"],"full_name":name,"role":user["role"]}

@router.post("/change-password",status_code=204)
def change_password(body:ChangePasswordRequest,user=Depends(get_current_user)):
    try: service.change_password(user["id"],body.current_password,body.new_password)
    except ValueError as exc: raise HTTPException(400,detail=str(exc)) from exc
    return None
