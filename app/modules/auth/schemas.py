import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.utils.schemas import InModel


class RegisterIn(InModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str | None = Field(default=None, max_length=100)
    preferred_language: str = Field(default="ta", pattern="^(ta|en)$")

    model_config = ConfigDict(json_schema_extra={"example": {
        "email": "reader@example.com", "password": "Correct-Horse-9", "display_name": "வாசகர்", "preferred_language": "ta"}})


class LoginIn(InModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(InModel):
    refresh_token: str = Field(min_length=20, max_length=4096)


class ForgotPasswordIn(InModel):
    email: EmailStr


class ResetPasswordIn(InModel):
    token: str = Field(min_length=20, max_length=512)
    new_password: str = Field(min_length=10, max_length=128)


class VerifyEmailIn(InModel):
    token: str = Field(min_length=20, max_length=512)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds")


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    display_name: str = ""
    preferred_language: str = "ta"
    is_email_verified: bool
    roles: list[str]
    permissions: list[str]
