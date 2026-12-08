from pydantic import BaseModel, Field

class SettingsUpdateRequest(BaseModel):
    provider: str = Field(min_length=1,max_length=64)
    model: str = Field(min_length=1,max_length=160)
    temperature: float = Field(default=0.2,ge=0.0,le=2.0)
    max_tokens: int = Field(default=4096,ge=1,le=200000)

class ApiKeyRequest(BaseModel):
    provider: str = Field(min_length=1,max_length=64)
    api_key: str = Field(min_length=8,max_length=2000)
