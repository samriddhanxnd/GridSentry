from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.schemas import MAX_MIN, ResponseMode

Source = Literal["bedrock", "fallback"]


class AIStatus(BaseModel):
    configured: bool
    model: str | None


class IncidentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str
    at: int = Field(default=0, ge=0, le=MAX_MIN)
    mode: ResponseMode = "none"


class Explanation(BaseModel):
    what_failed: str = Field(min_length=1)
    why: str = Field(min_length=1)
    affected: str = Field(min_length=1)
    next: str = Field(min_length=1)
    time_available: str = Field(min_length=1)
    most_critical: str = Field(min_length=1)
    actions: list[str] = Field(min_length=1, max_length=6)


class IncidentResponse(BaseModel):
    node_id: str
    at: int
    mode: ResponseMode
    explanation: Explanation
    source: Source
    notice: str | None


class BriefingResponse(BaseModel):
    node_id: str
    at: int
    mode: ResponseMode
    briefing: str
    source: Source
    notice: str | None


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    history: list[ChatTurn] = Field(default=[], max_length=20)
    at: int = Field(default=0, ge=0, le=MAX_MIN)
    mode: ResponseMode = "none"


class ChatResponse(BaseModel):
    answer: str
    at: int
    time: str
    source: Source
    notice: str | None
