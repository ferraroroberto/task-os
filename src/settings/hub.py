"""The config blocks that reach the local LLM hub: voice, enrichment, AI triage, archiving.

No hub address is written here: an empty address setting asks the vendored
resolver (:mod:`src.hub_endpoint`) where the hub is on this machine, and
:func:`hub_target` adds the endpoint's own path.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from src import hub_endpoint

#: The hub's endpoint paths this app calls; the host comes from the resolver.
TRANSCRIBE_PATH = "/v1/audio/transcriptions"
CHAT_PATH = "/v1/chat/completions"
#: How every client's reason starts when the resolver cannot say where the hub is;
#: the Settings page reads it to show *unknown* rather than *not reachable*.
HUB_UNKNOWN = "hub address unknown"
#: The header that tells the hub which feature of this app sent a request.
CLIENT_ID_HEADER = "X-Client-Id"
CLIENT_ID_PREFIX = "task-os"


def client_id_headers(feature: str) -> dict[str, str]:
    """``{"X-Client-Id": "task-os/<feature>"}`` — one entry per hub caller, so the
    hub's observability ring can say which feature a request belongs to."""
    return {CLIENT_ID_HEADER: f"{CLIENT_ID_PREFIX}/{feature}"}


def hub_target(saved: str, path: str = "") -> hub_endpoint.HubEndpoint:
    """Where one address setting points, and where that answer came from.

    A saved value is used exactly as typed, since each setting holds a whole
    address and may point somewhere other than the hub. Empty means the
    machine's hub plus ``path``; when the resolver cannot say, the ``url`` stays
    empty and ``reason`` says why.
    """
    if (saved or "").strip():
        return hub_endpoint.HubEndpoint(saved.strip(), hub_endpoint.SOURCE_SAVED)
    hub = hub_endpoint.resolve()
    return replace(hub, url=f"{hub.url}{path}") if hub.url else hub


@dataclass(frozen=True)
class VoiceConfig:
    """Voice quick-add — where a recorded phrase goes to become text.

    Two endpoints, the pattern ``voice-transcriber`` already uses:

    ``transcribe_url``  empty = the **hub** (``local-llm-hub``), found by
                        :func:`hub_target`; a saved address wins. No model is
                        named in the request, so the hub applies its
                        ``roles.audio.transcribe`` chain — parakeet on the
                        Mac's ANE first, whisper behind it — and the call
                        lands in its observability ring.
    ``fallback_url``    an optional direct whisper-server, tried **only**
                        when the primary could not be reached at all (the hub
                        process is down). Blank by default — the hub owns
                        which machine runs whisper, so a direct fallback is
                        an opt-in per install, never a default path around
                        the hub.

    The app forwards the clip server-side either way, so the phone needs
    nothing but the HTTPS endpoint it already has.

    ``partial_interval_seconds`` is how often the page re-posts the take it has
    accumulated so far, so the transcript appears *while* you speak.
    Every pass transcribes the whole recording again — that is what
    ``voice-transcriber``'s rolling worker does too, and it is affordable
    because parakeet answers a short clip in a fraction of a second. ``0``
    turns partials off: one transcription on stop.
    """

    transcribe_url: str = ""
    fallback_url: str = ""
    partial_interval_seconds: float = 1.5


@dataclass(frozen=True)
class EnrichConfig:
    """Turning a spoken sentence into title + description.

    ``url``    an OpenAI-shape chat endpoint; empty = the hub's, found by
               :func:`hub_target`. Without a reachable one the transcript still
               lands and still gets the deterministic quick-add parse.
    ``model``  named on purpose, unlike transcription. ``agentic_light`` and
               ``agentic_light_nothink`` are the same llama-server here and
               both reject schema-constrained decoding (their template injects
               a ``<think>`` prefix the grammar cannot accommodate), so the
               JSON is asked for in the prompt and validated in
               :mod:`src.capture.enrich` instead.
    """

    url: str = ""
    model: str = "agentic_light_nothink"
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class AIConfig:
    """The local LLM hub's AI features: Inbox triage and the period summary.

    ``enabled`` is the explicit off switch. ``base_url`` is the hub root used
    by the Anthropic SDK, empty = the one :func:`hub_target` finds; ``model`` is deliberately configuration, never a
    client constant, because the hub's model catalogue changes independently
    of task-os. ``summary_timeout_seconds`` is the period summary's own bound:
    it writes a long answer, far past a triage's ``timeout_seconds``.

    ``summary_model`` is the period summary's own model, never ``model``: the
    summary reads a whole period of task titles and folder names, so its default
    is an open-weight model the hub runs itself. Measured on synthetic periods,
    ``gemma4_e4b`` answers in 9–24 s, a first load included, and its 16k context
    takes a digest with every list full (about 8.4k tokens), which the 8k
    context of ``agentic_heavy`` refuses; the 4B ``agentic_light`` models
    misread the data or spend the whole budget reasoning.
    """

    enabled: bool = True
    base_url: str = ""
    model: str = "claude_haiku"
    timeout_seconds: float = 30.0
    summary_model: str = "gemma4_e4b"
    summary_timeout_seconds: float = 180.0


@dataclass(frozen=True)
class ArchiveConfig:
    """Batch archiving of the Outlook Inbox through folder-explorer's v1 archive API.

    task-os never imports the archiver and never spawns it: it calls
    ``POST /api/v1/archive/<verb>`` at ``search.folder_explorer_url`` (the one
    folder-explorer address this install names) and reads back one JSON
    document, so a hung Outlook COM call is a typed ``timeout`` answer from
    folder-explorer rather than a blocked webapp.

    ``candidates``            ranked folders ``plan`` reports per mail.
    ``confidence_threshold``  a mail whose best candidate scores below this
                 stays in the Inbox as *needs you* (the archiver blends its
                 score into [0, 1]).
    ``timeout_seconds``       how long one archive call is waited for; a full-Inbox
                 ``plan`` walks every mail over COM, so this is minutes, not
                 seconds. It stays above folder-explorer's own 600 s budget
                 per verb so a stuck Outlook returns as its typed ``timeout``
                 answer instead of this side giving up first.
    ``enabled``  the explicit off switch, and **false in the committed
                 sample**: no checkout without its own config — a fresh clone,
                 a worktree, the disposable e2e instance — may drive the real
                 Outlook. On with no ``search.folder_explorer_url`` reads as off,
                 with that as the visible reason.
    ``renumber`` ask the archiver to re-sequence every folder an ``apply`` or a
                 ``revert`` disturbed, so its ``NNN`` prefixes stay contiguous
                 and in sent-date order. On by default: the
                 renaming is the archiver's own repair of a folder *this* app's
                 filing broke, and every path it renames is healed here from
                 the map it returns (:func:`~src.archive.archive_renumber.apply_renumber_map`).
                 Off leaves both verbs behaving exactly as they did.

    The ranking reaches the same hub ``ai.base_url`` names, with its own
    model: ``model`` is deliberately not ``ai.model``, because triage and
    archiving are different jobs and may want different models — and a second
    :class:`~src.ai.client.AIClient` bound to it means the triage lock and this
    one never serialise each other. ``batch_size`` is the mails per hub
    request, ``examples`` the stored corrections carried as few-shot lines.
    ``ai_timeout_seconds`` is that request's own bound: ranking a batch is
    minutes-scale work next to a triage (measured 29–64 s for 7 mails), so the
    30 s of ``ai.timeout_seconds`` would classify a working model as a dead hub.

    The default model is ``claude_haiku`` on measurement, not on taste: over
    three live runs of the same 7-mail Inbox it answered validly 3/3 (29–60 s),
    while ``agentic_light_nothink`` answered 2/3 — an open-weight model emits
    its reasoning as output tokens and sometimes never reaches the JSON — and
    plain ``agentic_light`` never finished reasoning inside any sane budget.
    Both remain one config edit away for an install that wants to stay
    entirely local.
    """

    enabled: bool = False
    candidates: int = 10
    confidence_threshold: float = 0.7
    timeout_seconds: float = 660.0
    model: str = "claude_haiku"
    batch_size: int = 8
    examples: int = 20
    ai_timeout_seconds: float = 180.0
    renumber: bool = True
