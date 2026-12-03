"""Requests a structured reply (decision or challenge) with at most one repair retry."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from triagebench.application.strategies.prompting import render
from triagebench.application.strategies.protocol import (
    ChallengeModel,
    DecisionParser,
    ParsedDecision,
    ParseOutcome,
)
from triagebench.application.strategies.session import DecisionParseError, TriageSession
from triagebench.domain.llm import ChatMessage, GenerationParams
from triagebench.ports.prompts import PromptRenderer


@dataclass(frozen=True, slots=True)
class Reply[T]:
    """A validated reply and the conversation including it."""

    value: T
    messages: tuple[ChatMessage, ...]


class DecisionRequester:
    """Asks for JSON under a response schema; sends the validation error back once."""

    def __init__(self, renderer: PromptRenderer, parser: DecisionParser) -> None:
        """Render instructions with `renderer`; validate with `parser`."""
        self._renderer = renderer
        self._parser = parser

    def decide(
        self,
        session: TriageSession,
        messages: Sequence[ChatMessage],
        params: GenerationParams,
        instruction: str = "common/decision",
        variables: Mapping[str, object] | None = None,
    ) -> Reply[ParsedDecision]:
        """Append the decision instruction and return the validated decision.

        Raises:
            DecisionParseError: If the reply is invalid twice (recorded as PARSE_FAILURE).
        """
        prompt = render(session, self._renderer, instruction, dict(variables or {}))
        history = [*messages, ChatMessage.user(prompt)]
        return self._request(
            session, history, params, self._parser.decision_schema, self._parser.parse_decision
        )

    def challenge(
        self,
        session: TriageSession,
        messages: Sequence[ChatMessage],
        params: GenerationParams,
    ) -> Reply[ChallengeModel]:
        """Return the challenger's validated verdict for a prepared conversation.

        Raises:
            DecisionParseError: If the reply is invalid twice.
        """
        return self._request(
            session,
            list(messages),
            params,
            self._parser.challenge_schema,
            self._parser.parse_challenge,
        )

    def _request[T](
        self,
        session: TriageSession,
        history: list[ChatMessage],
        params: GenerationParams,
        schema: Mapping[str, object],
        parse: Callable[[str], ParseOutcome[T]],
    ) -> Reply[T]:
        error = ""
        for attempt in range(2):
            if attempt:
                repair = render(session, self._renderer, "common/repair", {"error": error})
                history.append(ChatMessage.user(repair))
            response = session.complete(history, params, schema=schema)
            history.append(response.as_message())
            outcome = parse(response.content)
            if outcome.value is not None:
                return Reply(outcome.value, tuple(history))
            error = outcome.error
            session.record_parse_failure(error, response.content, final=bool(attempt))
        msg = f"invalid structured reply after one repair: {error}"
        raise DecisionParseError(msg)
