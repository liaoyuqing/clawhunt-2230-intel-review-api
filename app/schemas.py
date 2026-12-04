from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class CheckItemUpdate(BaseModel):
    result: Literal["ok", "wrong", "fixed"]
    corrected_value: str | None = None
    note: str | None = Field(default=None, max_length=500)


class SummaryUpdate(BaseModel):
    summary: str
    audience: str | None = None
    key_conditions: list[str] | None = None
    deadline: date | None = None


class TagsUpdate(BaseModel):
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)
    resolve_needs_human: bool = False
    resolution_note: str | None = None


class MatchRemove(BaseModel):
    reason: str


class RejectRequest(BaseModel):
    reason: str
