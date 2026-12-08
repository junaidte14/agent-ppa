from pydantic import BaseModel, EmailStr, Field, ConfigDict

class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1,max_length=120)
    password: str = Field(min_length=12,max_length=1024)

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1,max_length=1024)

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: dict

class RefreshRequest(BaseModel):
    refresh_token: str

class LogoutRequest(BaseModel):
    refresh_token: str

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=12,max_length=1024)

class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=1,max_length=120)

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12,max_length=1024)

class UserResponse(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id: str
    email: EmailStr
    full_name: str
    role: str
    created_at: str
