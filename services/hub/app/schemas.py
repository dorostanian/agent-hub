from typing import Annotated, Literal

from pydantic import BaseModel, Field


class Command(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_-]{1,32}$")
    description: str = ""
    icon: str = ""
    text: str = ""
    action: Literal["interrupt", "compact"] | None = None
    confirm: bool = False
    args: str | None = None
    pinned: bool = False


class Commands(BaseModel):
    commands: list[Command]


class LinkIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    url: str = Field(pattern=r"^https?://\S+$", max_length=500)
    icon: str = Field("globe", max_length=32)


class Links(BaseModel):
    links: list[LinkIn] = Field(max_length=50)


class SendIn(BaseModel):
    text: str = Field(min_length=1)
    reply_to: int | None = None


class ReadIn(BaseModel):
    last_id: int


class ControlIn(BaseModel):
    action: Literal["interrupt", "compact", "stop_agent", "tell_agent", "stop_process", "raw"]
    agent_id: str | None = None
    # a background shell of the assistant session (its task id)
    process_id: str | None = Field(None, pattern=r"^[\w-]{1,64}$")
    text: str | None = None


class RunIn(BaseModel):
    args: str | None = None


class PrefsIn(BaseModel):
    voice_replies: bool | None = None


class AnswerIn(BaseModel):
    type: Literal["button", "form", "select"]
    value: str | dict | list


class RegisterIn(BaseModel):
    commands: list[Command] | None = None
    description: str | None = Field(None, max_length=300)
    # what the node can handle, e.g. ["effort"]; older nodes send nothing
    features: list[str] | None = None


EffortLevel = Literal["low", "medium", "high", "xhigh", "max"]


class EffortIn(BaseModel):
    main: EffortLevel | None = None
    agents: EffortLevel | None = None


class PeerIn(BaseModel):
    to: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=8000)
    reply_to: int | None = None


class AckIn(BaseModel):
    ids: list[int]


class StateIn(BaseModel):
    master_state: str | None = None
    activity: dict | None = None
    agents: dict | None = None


class NotifyIn(BaseModel):
    html: str = ""
    reply_to: int | None = None
    buttons: list[list[str]] | None = None
    form: dict | None = None
    select: dict | None = None


class TranscriptIn(BaseModel):
    text: str


class ReactIn(BaseModel):
    id: int
    emoji: str = Field(min_length=1, max_length=16)


class WaitingItem(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    buttons: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list, max_length=6
    )
    # optional, shown on the item's "Needs you" card: a deadline ("2026-10-31",
    # "2026-10-31T17:00" or short text like "Fri") and one short line of context
    due: str | None = Field(None, max_length=40)
    context: str | None = Field(None, max_length=200)


class StatusIn(BaseModel):
    html: str = ""
    waiting: list[WaitingItem] | None = Field(None, max_length=20)


class StatusTapIn(BaseModel):
    item: int = Field(ge=0)
    label: str = Field(min_length=1, max_length=40)
    text: str  # the item text the user saw, so a status replaced meanwhile is not misread


class StatusReplyIn(BaseModel):
    item: int = Field(ge=0)
    text: str  # the item text the user saw
    reply: str = Field(min_length=1, max_length=1000)
