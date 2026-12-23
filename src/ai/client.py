"""One bounded Anthropic-SDK client for task-os AI features.

The endpoint is local-llm-hub, never a provider URL or an inline CLI process.
Configuration decides whether AI is enabled and which live hub model alias to
use. A reachability probe is deliberately separate from generation: status can
say *disabled* versus *hub unavailable*, while a real request remains the only
proof that a model produced usable text.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from src.runtime.hub_probe import CachedProbe, connect_failure, endpoint_of
from src.settings.config import AppConfig
from src.settings.hub import HUB_UNKNOWN, client_id_headers, hub_target

if TYPE_CHECKING:
    import anthropic

logger = logging.getLogger(__name__)


class AIError(RuntimeError):
    """A classified AI failure safe to turn into the standard API envelope."""

    def __init__(self, code: str, message: str, *, http_status: int, detail: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.detail = detail


class AIClient:
    """Configured local-hub client with cached status and one-shot generation.

    ``model`` and ``timeout`` override ``ai.model`` / ``ai.timeout_seconds`` for
    a feature that needs its own (archive ranking uses ``archive.model``
    and ``archive.ai_timeout_seconds``: a batch of mails is a far longer request
    than one triage, because an open-weight model emits its reasoning before the
    answer). Only ``model=None`` means ``ai.model``: an empty one is
    unconfigured, named after ``model_key``. Each instance carries its own in-flight lock, so two features never
    serialise each other on the hub; the endpoint and the enabled switch stay
    one setting for the whole app. ``feature`` names the caller in the
    ``X-Client-Id`` header every request carries (triage unless a feature says
    otherwise).
    """

    def __init__(
        self, config: AppConfig, *, model: str | None = None, model_key: str = "ai.model",
        timeout: float | None = None, feature: str = "triage",
    ) -> None:
        self.feature = feature
        self.configured_enabled = bool(config.ai.enabled)
        hub = hub_target(config.ai.base_url)
        self.base_url = hub.url.rstrip("/")
        self.source = hub.source
        self._hub_reason = hub.reason
        self.model = ((config.ai.model if model is None else model) or "").strip()
        self.model_key = model_key
        self.timeout = float(timeout if timeout else config.ai.timeout_seconds)
        self._probe = CachedProbe[tuple[bool, str | None]]()
        self._client: anthropic.Anthropic | None = None
        self._request_lock = threading.Lock()

    @property
    def unconfigured_reason(self) -> str | None:
        """Stable public reason when configuration itself prevents AI use."""
        if not self.configured_enabled:
            return "disabled in config"
        if not self.base_url:
            return f"{HUB_UNKNOWN}: {self._hub_reason}"
        if endpoint_of(self.base_url) is None:
            return "ai.base_url is not a valid HTTP address"
        if not self.model:
            return f"no {self.model_key} in config"
        return None

    def probe(self, *, force: bool = False) -> tuple[bool, str | None]:
        """Return ``(reachable, public_reason)`` without sending task content."""
        reason = self.unconfigured_reason
        if reason:
            return False, reason

        def compute() -> tuple[bool, str | None]:
            # The shared connect (timeout vs refusal told apart): its
            # sentence is the diagnostic for the log; the public reason stays
            # generic.
            detail = connect_failure(self.base_url)
            if detail:
                logger.info("ℹ️ ai: reachability check failed — %s", detail)
            return detail is None, (None if detail is None else "local AI hub unavailable")

        return self._probe.get(compute, force=force)

    def status(self) -> dict[str, Any]:
        """Status shape used by the Board, Settings, CLI and ``/api/status``."""
        reachable, reason = self.probe()
        return {
            "enabled": self.configured_enabled and reachable,
            "configured": self.configured_enabled and self.unconfigured_reason is None,
            "reachable": reachable,
            "reason": reason,
            "url": self.base_url,
            "source": self.source,
            "model": self.model or None,
            "checked_at": self._probe.checked_at,
        }

    def complete(self, *, system: str, user: str, max_tokens: int, cut_off_note: str = "") -> str:
        """Make one non-streaming request; refuse concurrent AI work.

        ``cut_off_note`` is appended to an answer the token budget cut short, so
        a caller that shows prose never passes half of it off as the whole.
        """
        if not self._request_lock.acquire(blocking=False):
            raise AIError(
                "ai_in_flight", "another local AI request is already in progress", http_status=409,
            )
        try:
            return self._complete_once(
                system=system, user=user, max_tokens=max_tokens, cut_off_note=cut_off_note,
            )
        finally:
            self._request_lock.release()

    def _complete_once(self, *, system: str, user: str, max_tokens: int, cut_off_note: str) -> str:
        """The single SDK call behind :meth:`complete`."""
        # Imported here, not at module level: the SDK is ~1.5 s of import and every
        # process that imports this module (the server, the CLI, every disposable
        # test instance) used to pay it at start although most never make a call.
        import anthropic

        reason = self.unconfigured_reason
        if reason:
            raise AIError("ai_disabled", reason, http_status=409)
        if self._client is None:
            self._client = anthropic.Anthropic(
                api_key="local-dummy",
                base_url=self.base_url,
                default_headers=client_id_headers(self.feature),
                timeout=self.timeout,
                max_retries=0,
            )
        started = time.monotonic()
        try:
            message = self._client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.APITimeoutError as exc:
            logger.warning("⚠️ ai: hub request timed out after %.1f s", time.monotonic() - started)
            raise AIError(
                "ai_timeout", "local AI hub did not finish in time", http_status=504,
                detail=exc.__class__.__name__,
            ) from exc
        except anthropic.APIConnectionError as exc:
            self._probe.invalidate()
            logger.warning("⚠️ ai: hub connection failed — %s", exc)
            raise AIError(
                "ai_unavailable", "local AI hub unavailable", http_status=503,
                detail=exc.__class__.__name__,
            ) from exc
        except anthropic.APIStatusError as exc:
            logger.warning("⚠️ ai: hub refused the request — HTTP %d", exc.status_code)
            raise AIError(
                "ai_refused", "local AI hub refused the request", http_status=502,
                detail=f"HTTP {exc.status_code}",
            ) from exc
        except anthropic.AnthropicError as exc:
            logger.warning("⚠️ ai: hub request failed — %s", exc)
            raise AIError(
                "ai_failed", "local AI request failed", http_status=502,
                detail=exc.__class__.__name__,
            ) from exc

        text = "\n".join(
            str(block.text) for block in message.content
            if getattr(block, "type", None) == "text" and getattr(block, "text", "").strip()
        ).strip()
        elapsed = time.monotonic() - started
        logger.info(
            "ℹ️ ai: %d input chars → %d output chars in %.1f s via %s",
            len(user), len(text), elapsed, getattr(message, "model", None) or self.model,
        )
        if not text:
            raise AIError(
                "ai_empty_response", "local AI returned an empty answer", http_status=502,
                detail=f"stop_reason={getattr(message, 'stop_reason', None)}",
            )
        if cut_off_note and getattr(message, "stop_reason", None) == "max_tokens":
            logger.warning("⚠️ ai: the answer was cut off at %d tokens", max_tokens)
            return f"{text}\n\n{cut_off_note}"
        return text
