"""The think-act-observe tool loop (ReAct with native tool calling) under a step budget.

Each tool call becomes a numbered step whose result is shown to the model as
`[step N] <tool> -> <status> ...` (template `common/tool_result`). Unknown tools and invalid
arguments come back from the registry as ERROR results and count as steps. A call identical
to the previous one is not run again: the loop stops (loop detection) so the decision can be
requested.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from triagebench.application.strategies.prompting import render
from triagebench.application.strategies.session import TriageSession
from triagebench.application.strategies.untrusted import FIELD_TOKENS, TOOL_TOKENS, neutralize
from triagebench.application.strategies.views import FULL_VIEW, ResultView
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.frozen import thaw
from triagebench.domain.llm import ChatMessage, GenerationParams, ToolCall
from triagebench.ports.prompts import PromptRenderer


class StopReason(StrEnum):
    """Why a tool loop ended."""

    ANSWERED = "answered"
    STEP_BUDGET = "step_budget"
    LOOP_DETECTED = "loop_detected"


@dataclass(frozen=True, slots=True)
class LoopResult:
    """The conversation after the loop and why it stopped."""

    messages: tuple[ChatMessage, ...]
    stop_reason: StopReason


class _LoopState:
    """Mutable bookkeeping of one loop run."""

    def __init__(self, messages: Sequence[ChatMessage]) -> None:
        self.history = list(messages)
        self.executed = 0
        self.last_key = ""
        self.repeats = 0
        self.stop: StopReason | None = None


def _call_key(call: ToolCall) -> str:
    return json.dumps([call.name, thaw(call.arguments)], sort_keys=True, default=str)


class ToolLoopRunner:
    """Runs model turns and tool calls until the model answers or a limit is hit."""

    def __init__(
        self,
        renderer: PromptRenderer,
        max_identical_calls: int = 2,
        view: ResultView = FULL_VIEW,
    ) -> None:
        """`max_identical_calls` consecutive identical calls stop the loop (minimum 2).

        `view` decides how statuses and texts are shown to the model (default: unchanged;
        the coverage-blind ablation hides the negative-evidence distinction).
        """
        self._renderer = renderer
        self._max_identical = max(2, max_identical_calls)
        self._view = view

    def run(
        self,
        session: TriageSession,
        messages: Sequence[ChatMessage],
        registry: ToolRegistry,
        params: GenerationParams,
        max_steps: int,
    ) -> LoopResult:
        """Investigate with at most `max_steps` executed tool calls.

        Raises:
            ForcedEscalation: From the session, if a budget is exhausted or the model fails.
        """
        state = _LoopState(messages)
        specs = registry.specs()
        while state.executed < max_steps:
            response = session.complete(state.history, params, tools=specs)
            state.history.append(response.as_message())
            if not response.tool_calls:
                return LoopResult(tuple(state.history), StopReason.ANSWERED)
            for call in response.tool_calls:
                self._handle(session, registry, state, call, max_steps)
            if state.stop is not None:
                return LoopResult(tuple(state.history), state.stop)
        return LoopResult(tuple(state.history), StopReason.STEP_BUDGET)

    def _handle(
        self,
        session: TriageSession,
        registry: ToolRegistry,
        state: _LoopState,
        call: ToolCall,
        max_steps: int,
    ) -> None:
        key = _call_key(call)
        state.repeats = state.repeats + 1 if key == state.last_key else 1
        state.last_key = key
        if state.stop is None and state.repeats >= self._max_identical:
            state.stop = StopReason.LOOP_DETECTED
        elif state.stop is None and state.executed >= max_steps:
            state.stop = StopReason.STEP_BUDGET
        if state.stop is not None:
            self._skip(session, state, call, state.stop)
            return
        step = session.execute(registry, call)
        state.executed += 1
        result = step.result
        shown = self._view.show(result)
        text = render(
            session,
            self._renderer,
            "common/tool_result",
            {
                "step": step.number,
                "tool": result.tool,
                "status": shown.status,
                "row_count": result.row_count,
                "truncated": result.truncated,
                "text": neutralize(shown.text, TOOL_TOKENS),
                "notes": [neutralize(note, FIELD_TOKENS) for note in result.coercions],
            },
        )
        state.history.append(ChatMessage.tool(call.name, text, call.call_id))

    def _skip(
        self, session: TriageSession, state: _LoopState, call: ToolCall, reason: StopReason
    ) -> None:
        session.record_skipped_call(call, str(reason))
        text = render(
            session,
            self._renderer,
            "common/tool_skipped",
            {"tool": call.name, "reason": str(reason), "last_step": len(session.steps)},
        )
        state.history.append(ChatMessage.tool(call.name, text, call.call_id))
