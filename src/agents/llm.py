"""The one interface the pipeline uses to talk to a model, live or offline."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from .schemas import Classification, Proposal

DEFAULT_MODEL = "claude-sonnet-5-6"
DEFAULT_FAST_MODEL = "claude-haiku-5-5"


@dataclass(frozen=True)
class Usage:
    model: str
    input_tokens: int
    output_tokens: int


class ModelError(Exception):
    """The model gave no usable answer. The incident goes to a person."""

    def __init__(self, message: str, usage: list | None = None):
        super().__init__(message)
        self.usage = usage or []  # tokens spent before the failure


class ToolBox(Protocol):
    specs: list[dict]

    def call(self, name: str, args: dict) -> tuple[str, bool]: ...


class ModelClient(Protocol):
    mode: str

    def classify(self, text: str) -> tuple[Classification, list[Usage]]: ...

    def investigate(self, briefing: str, tools: ToolBox) -> list[Usage]: ...

    def resolve(self, briefing: str) -> tuple[Proposal, list[Usage]]: ...


def build_model(env: Mapping[str, str]) -> ModelClient:
    from .llm_live import LiveModel
    from .llm_offline import OfflineModel

    mode = env.get("SENTINEL_LLM_MODE", "auto")
    if mode not in ("auto", "live", "offline"):
        raise ValueError(f"SENTINEL_LLM_MODE must be auto, live or offline, not {mode!r}.")
    if mode == "auto":
        mode = "live" if env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN") else "offline"
    if mode == "offline":
        return OfflineModel()
    return LiveModel(model=env.get("SENTINEL_MODEL", DEFAULT_MODEL),
                     fast_model=env.get("SENTINEL_FAST_MODEL", DEFAULT_FAST_MODEL))
