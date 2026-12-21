"""Provider-agnostic model adapter interface and deterministic scripted fake model."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field


class ToolCallRequest(BaseModel):
    """Single tool call requested by the model."""

    id: str
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class ModelTurn(BaseModel):
    """Structured output of one LLM planning step."""

    content: str = ""
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    clarification_question: str | None = None
    tokens_used: int = 0


class AgentModel(ABC):
    """Swap any tool-calling LLM provider behind this single adapter."""

    @abstractmethod
    def plan(
        self,
        *,
        system_prompt: str,
        user_request: str,
        observations: list[dict[str, Any]],
        clarifications: list[dict[str, str]],
        tools: list[StructuredTool],
    ) -> ModelTurn:
        """Return the next model turn given current observations and allowed tools."""


class ScriptedFakeModel(AgentModel):
    """Deterministic fake model used in unit tests and offline eval scenarios."""

    def __init__(self, turns: list[ModelTurn]) -> None:
        self._turns = list(turns)
        self._index = 0

    def plan(
        self,
        *,
        system_prompt: str,
        user_request: str,
        observations: list[dict[str, Any]],
        clarifications: list[dict[str, str]],
        tools: list[StructuredTool],
    ) -> ModelTurn:
        del system_prompt, user_request, observations, clarifications, tools
        if self._index >= len(self._turns):
            return ModelTurn(content="Done.", tokens_used=0)
        turn = self._turns[self._index]
        self._index += 1
        return turn
