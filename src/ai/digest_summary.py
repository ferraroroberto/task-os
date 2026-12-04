"""The period digest's summary by the local model.

What the model is given is exactly what History's Copy for AI puts on the
clipboard: the versioned prompt, then the digest's Markdown (both from
:mod:`src.tasks.digest`). Nothing is stored; each press asks again.
"""

from __future__ import annotations

from src.ai.client import AIClient

# Room for a coach's four answers, and for the reasoning an open-weight model
# emits before them out of the same budget.
SUMMARY_MAX_TOKENS = 4000

CUT_OFF_NOTE = "*The summary was cut off at its length limit.*"


def summarize_digest(client: AIClient, *, prompt: str, markdown: str) -> str:
    """The model's text, or ``AIError`` — never an empty answer."""
    return client.complete(
        system=prompt, user=markdown, max_tokens=SUMMARY_MAX_TOKENS, cut_off_note=CUT_OFF_NOTE,
    )
