"""Request/response models with input validation."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator


def _clean_text(value: str) -> str:
    value = " ".join(value.split())
    if any(ch in value for ch in "<>"):
        raise ValueError("must not contain < or >")
    return value


class RegisterIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=1, max_length=128)
    school: str = Field(default="", max_length=120)
    class_name: str = Field(default="", max_length=60)

    _clean = field_validator("full_name", "school", "class_name")(lambda cls, v: _clean_text(v))


LooseEmail = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
]


class LoginIn(BaseModel):
    email: LooseEmail
    password: str = Field(min_length=1, max_length=128)


class ForgotIn(BaseModel):
    email: LooseEmail


class ResetIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class DeleteAccountIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    school: str | None = Field(default=None, max_length=120)
    class_name: str | None = Field(default=None, max_length=60)

    @field_validator("full_name", "school", "class_name")
    @classmethod
    def _c(cls, v):
        return None if v is None else _clean_text(v)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    full_name: str
    role: str
    school: str
    class_name: str
    created_at: datetime
    last_login_at: datetime | None


class StudentInputs(BaseModel):
    """Same features and valid ranges as the ML package (student_performance.config)."""

    model_config = ConfigDict(extra="forbid")
    study_hours_per_week: float = Field(ge=0, le=40)
    attendance_pct: float = Field(ge=0, le=100)
    previous_score: float = Field(ge=0, le=100)
    sleep_hours: float = Field(ge=3, le=12)
    assignments_completed_pct: float = Field(ge=0, le=100)
    tutoring_sessions_per_month: float = Field(ge=0, le=12)
    parental_education: Literal["No Degree", "High School", "Bachelor's", "Master's"]
    motivation_level: Literal["Low", "Medium", "High"]
    internet_access: Literal["No", "Yes"]
    extracurricular: Literal["No", "Yes"]


class PredictionIn(StudentInputs):
    label: str = Field(default="", max_length=80)

    _clean = field_validator("label")(lambda cls, v: _clean_text(v))


class PredictionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str
    inputs: dict
    predicted_score: float
    predicted_grade: str
    pass_probability: float
    created_at: datetime


class UserAdminUpdate(BaseModel):
    is_active: bool


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registration_open: bool | None = None
    announcement: str | None = Field(default=None, max_length=300)
    allow_account_deletion: bool | None = None
    apps_android_enabled: bool | None = None
    apps_windows_enabled: bool | None = None
    apps_macos_enabled: bool | None = None
    apps_pwa_enabled: bool | None = None
    support_email: str | None = Field(default=None, max_length=254)

    @field_validator("support_email")
    @classmethod
    def _e(cls, v):
        if v is None or v.strip() == "":
            return None if v is None else ""
        from email_validator import EmailNotValidError, validate_email

        try:
            return validate_email(v.strip(), check_deliverability=False).normalized
        except EmailNotValidError as exc:
            raise ValueError(f"support email is not valid: {exc}") from exc

    @field_validator("announcement")
    @classmethod
    def _a(cls, v):
        return None if v is None else _clean_text(v)
