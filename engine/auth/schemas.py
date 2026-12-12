"""Pydantic models for auth request/response bodies."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

# Which app is signing in, so the list of sign-ins can say "CLR app on Android".
# Browsers leave it out and are named from their User-Agent.
Client = Optional[Literal["web", "android", "ios"]]


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    client: Client = None

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    client: Client = None


class TokenResponse(BaseModel):
    """A sign-in: a short-lived access token, and the refresh token that renews it."""
    access_token: str
    token_type: str = "bearer"
    # Seconds the access token lasts.
    expires_in: int
    # Trade it at /auth/refresh for new tokens; it changes every time.
    refresh_token: str


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class SignInOut(BaseModel):
    """One place the student is signed in."""
    id: int
    label: str
    created_at: float
    last_used_at: float
    # The sign-in making this request.
    current: bool


class SignInsOut(BaseModel):
    sign_ins: List[SignInOut]


class UserOut(BaseModel):
    id: int
    email: str
    created_at: float
    # When onboarding was finished or skipped, on any device; null until then.
    onboarded_at: Optional[float] = None
    # When the email address was confirmed; null until then.
    email_verified_at: Optional[float] = None


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=1, max_length=2048)


class VerifyEmailOut(BaseModel):
    email: str
    email_verified_at: float


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class DeleteAccountRequest(BaseModel):
    """The password again, so a token alone can't delete an account."""
    password: str = Field(min_length=1, max_length=1024)


class ResetCheckRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class ResetCheckOut(BaseModel):
    """Who a reset link is for, so the form can say so."""
    email: str
    expires_at: float


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str
    client: Client = None

    @field_validator("new_password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v
