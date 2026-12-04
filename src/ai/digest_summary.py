"""The period digest's summary by the local model.

What the model is given is exactly what History's Copy for AI puts on the
clipboard: the versioned prompt, then the digest's Markdown (both from
:mod:`src.tasks.digest`). Nothing is stored; each press asks again.

The model is ``ai.summary_model``, never ``ai.model``: the digest carries a
period of task titles and folder names, which the default keeps on a model the
hub runs itself.
"""

from __future__ import annotations

from src.ai.client import AIClient
from src.config import AppConfig

# Room for a coach's four answers, and for the reasoning an open-weight model
# emits before them out of the same budget.
SUMMARY_MAX_TOKENS = 4000

CUT_OFF_NOTE = "*The summary was cut off at its length limit.*"

MODEL_KEY = "ai.summary_model"


def summary_client(config: AppConfig) -> AIClient:
    """The summary's own client: its model, its longer bound and its own
    in-flight lock, so a summary being written never refuses a triage."""
    return AIClient(
        config, model=config.ai.summary_model, model_key=MODEL_KEY,
        timeout=config.ai.summary_timeout_seconds,
    )


def offers_summary(client: AIClient) -> bool:
    """Whether History shows the button. Reachability is not asked, and an
    empty model name is not hidden: both are for a press to name."""
    return client.unconfigured_reason in (None, f"no {MODEL_KEY} in config")


def summarize_digest(client: AIClient, *, prompt: str, markdown: str) -> str:
    """The model's text, or ``AIError`` — never an empty answer."""
    return client.complete(
        system=prompt, user=markdown, max_tokens=SUMMARY_MAX_TOKENS, cut_off_note=CUT_OFF_NOTE,
    )
