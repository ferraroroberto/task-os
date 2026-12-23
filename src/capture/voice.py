"""Voice quick-add — a recorded phrase becomes a quick-add line, locally.

Hold the mic on the quick-add bar, say *"buy a new filter for the dehumidifier
next week"*, let go: the clip goes to the fleet's transcription service and the
transcript comes back through the ordinary ``src.capture.quick_add`` parse, so the
chips preview is the one you would have got by typing. Nothing leaves the
house — the audio's whole journey is browser → task-os → ``local-llm-hub``.

**Through the hub, not around it.** The primary endpoint is the hub's
(:func:`src.settings.hub.hub_target` says where that is); because the request names no model, the hub applies its
``roles.audio.transcribe`` chain — **parakeet** on the Mac's ANE first
(~0.2 s for a phrase), whisper behind it — and records the call in its
observability ring. The local whisper-server is the *fallback*, tried only
when the hub could not be reached at all. This is the fleet rule ("don't
duplicate hub functionality in downstream apps") and it is exactly what
``voice-transcriber`` does.

**The phone never talks to whisper.** It reaches this app over the one
Tailscale HTTPS endpoint with the cookie gate (``src.web.auth``) and could not
open ``:8090`` if it tried; ``POST /api/transcribe`` forwarding server-side is
what makes voice work off-PC at all.

**WAV in, always — verified, not assumed.** Both ends reject anything else:
whisper.cpp's ``whisper-server`` answers a bare ``400 Invalid request``, and
the hub answers ``400 audio conversion failed``. Probed live on 2026-09-07 —
``200`` for a 16 kHz WAV, ``400`` for both browser recording formats,
webm/opus (Chrome) and mp4/aac (iOS Safari), against each endpoint. So ``static/js/voice/voice.js`` decodes its own recording and
re-encodes it as 16 kHz mono PCM WAV *before* the upload, and this module is
what the issue asked for and nothing more: a plain HTTP forward, no
subprocess, no transcoding, no dependency. An endpoint that refuses the body
comes back as a 502 naming the upstream status and what was sent, never an
opaque failure.

:class:`VoiceClient` is built once in the webapp lifespan (``app.state.voice``)
and by the CLI's offline status. It has no thread and no background work —
only two things happen here:

    probe()       a TCP connect to each endpoint in turn, first answer wins,
                  cached for :data:`PROBE_TTL_S`. Port 8090 is mutex-shared
                  with ``automation/audio/transcribe_voice``, so a mic button
                  rendered on every dialog open must not hammer it.
                  "Reachable" is exactly what a connect establishes — that
                  the port answered, not that a transcription will succeed,
                  which reports its own failure on its own.
    transcribe()  one multipart POST of the clip to the first endpoint that
                  answers, returning the text — trimmed of the trailing full
                  stop the engines punctuate every dictated line with, which
                  the quick-add parse would otherwise read as part of the date
                  phrase.

``status()`` is what ``GET /api/status``'s ``voice`` key, the Settings card,
the mic button's hint and ``tasks mirror status`` all render — off always
carries its reason, never an empty result.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Mapping
from typing import Any

import requests

from src.hub_endpoint import SOURCE_SAVED
from src.pooled_http import pooled_request
from src.runtime.hub_probe import CachedProbe, connect_failure, endpoint_of
from src.settings.config import AppConfig
from src.settings.hub import HUB_UNKNOWN, TRANSCRIBE_PATH, client_id_headers, hub_target

logger = logging.getLogger(__name__)

#: A phrase is seconds of speech, but a cold model on CPU is slow to answer.
TRANSCRIBE_TIMEOUT_S = 120.0
#: 16 kHz mono PCM is 32 KB/s, so this is ~13 minutes — far past a quick-add
#: line and still small enough that a stuck recorder cannot exhaust memory.
MAX_AUDIO_BYTES = 25 * 1024 * 1024
#: What the browser is asked to send and what whisper-server can read.
AUDIO_CONTENT_TYPE = "audio/wav"
#: Trimmed into the 502's detail so a rejection says what the endpoint said.
_UPSTREAM_BODY_CHARS = 300


class VoiceError(RuntimeError):
    """A transcription that could not happen, carrying the reason to show.

    ``code`` is the JSON envelope's error code and ``http_status`` the answer
    the route gives — the two conditions are deliberately distinct: an
    endpoint that never answered (503, "not reachable") is not an endpoint
    that refused the body (502, "rejected it, and here is what it said").
    """

    def __init__(self, message: str, *, code: str, http_status: int, detail: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.detail = detail


def build_multipart(
    audio: bytes,
    *,
    filename: str,
    content_type: str,
    fields: Mapping[str, str] | None = None,
) -> tuple[bytes, str]:
    """``(body, content_type_header)`` for one ``multipart/form-data`` upload.

    Hand-rolled on purpose: the whole outbound need is one file part plus a
    couple of scalars. ``requests`` is used for the keep-alive
    session in :mod:`src.pooled_http` and could build this with ``files=``,
    but the body is built **once** and posted to each endpoint in turn, and
    the tests read these exact bytes back — so the swap would buy nothing and
    cost the assertions.
    """
    boundary = "taskos-" + uuid.uuid4().hex
    sep = f"--{boundary}\r\n".encode()
    out = bytearray()
    for name, value in (fields or {}).items():
        out += sep
        out += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        out += f"{value}\r\n".encode()
    out += sep
    out += (
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    out += audio
    out += b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


#: Whisper punctuates what it hears — a dictated line comes back as "…next
#: week." — and ``src.capture.quick_add`` reads the trailing words as a date phrase,
#: which "week." is not. So a spoken line would lose its due date to a full
#: stop nobody said. Trailing sentence punctuation is a transcription
#: artefact, not intent, and this is the one place that knows the text came
#: from speech: the quick-add grammar is left alone, so a *typed* "next week."
#: still means exactly what it says.
_TRAILING_PUNCTUATION = ".,;:!?…"


def clean_transcript(text: str) -> str:
    """The transcript as a quick-add line — trimmed, no trailing full stop."""
    stripped = (text or "").strip()
    cleaned = stripped.rstrip(_TRAILING_PUNCTUATION + " \t\r\n")
    # "?" on its own is a title, not punctuation to remove.
    return cleaned or stripped


def _text_of(payload: bytes) -> str:
    """The transcript out of whisper's answer — JSON ``{"text": …}`` or plain text."""
    body = payload.decode("utf-8", errors="replace").strip()
    try:
        parsed = json.loads(body)
    except ValueError:
        return body
    if isinstance(parsed, dict):
        return str(parsed.get("text", "")).strip()
    return body


#: The two endpoints, in the order they are tried, with the names every
#: surface uses for them.
HUB = "hub"
FALLBACK = "fallback"
_LABELS = {HUB: "the hub", FALLBACK: "the local whisper server"}


class VoiceClient:
    """The install's voice endpoints: which one is there, and what it heard.

    Two of them, primary first. The primary is the **hub**, which
    resolves the fleet's ``roles.audio.transcribe`` chain — parakeet on the
    Mac's ANE ahead of whisper — precisely because no model is named in the
    request; it also puts the call in the hub's observability ring. The
    fallback is the local whisper-server, and it is reached **only** when the
    primary could not be reached *at all*: an endpoint that answered and
    refused the clip has told us something, and quietly asking a different
    engine instead would turn one clear failure into two unclear ones. Same
    rule, and the same reason, as ``voice-transcriber``'s
    ``build_transcription_client``.
    """

    def __init__(self, config: AppConfig) -> None:
        hub = hub_target(config.voice.transcribe_url, TRANSCRIBE_PATH)
        self.primary = hub.url
        #: Where ``primary`` came from (``saved`` · ``machine`` · ``default`` · …).
        self.source = hub.source
        self._hub_reason = hub.reason
        self.fallback = (config.voice.fallback_url or "").strip()
        #: How often the page re-posts its growing take. Read by the
        #: browser off ``/api/status`` rather than hardcoded there, so the
        #: cadence is one install-level number and not two.
        self.partial_interval = float(config.voice.partial_interval_seconds or 0.0)
        #: cached (reachable, reason when not, serving, url)
        self._probe = CachedProbe[tuple[bool, str | None, str | None, str]]()

    # ------------------------------------------------------------- config
    @property
    def unconfigured_reason(self) -> str | None:
        """Why this install cannot do voice at all — ``None`` when it can."""
        if not self.primary:
            return f"{HUB_UNKNOWN}: {self._hub_reason}"
        if endpoint_of(self.primary) is None:
            return f"voice.transcribe_url is not an http(s) URL: {self.primary}"
        return None

    def targets(self) -> list[tuple[str, str]]:
        """``[(name, url), …]`` — the endpoints to try, in order.

        The fallback is dropped silently when it is blank or unusable: it is
        an optional second chance, not something whose absence is a failure.
        """
        out = [(HUB, self.primary)]
        if self.fallback and endpoint_of(self.fallback) is not None:
            out.append((FALLBACK, self.fallback))
        return out

    # -------------------------------------------------------------- probe
    def probe(self, *, force: bool = False) -> tuple[bool, str | None, str | None, str]:
        """``(reachable, reason, serving, url)`` — a cached connect per endpoint.

        The first endpoint that answers wins and is the one reported. Never
        raises: an unreachable port is a state to render, not an error to
        handle. ``force`` skips the cache (the one caller is a test).
        """
        reason = self.unconfigured_reason
        if reason:
            return False, reason, None, self.primary

        def compute() -> tuple[bool, str | None, str | None, str]:
            why: list[str] = []
            ok, serving, live_url = False, None, self.primary
            for name, url in self.targets():
                failure = connect_failure(url)
                if failure is None:
                    ok, serving, live_url = True, name, url
                    why = []
                    break
                why.append(f"{_LABELS[name]}: {failure}")
            return ok, (None if ok else " · ".join(why)), serving, live_url

        return self._probe.get(compute, force=force)

    def status(self) -> dict[str, Any]:
        """``/api/status``'s ``voice`` key — the mic button's hint, in JSON.

        ``serving`` names which endpoint answered (``hub`` · ``fallback``), so
        "am I getting parakeet, or the local CPU whisper?" is answerable
        without reading a log; ``url`` is that endpoint's URL, falling back to
        the configured primary when nothing answered.
        ``partial_interval_seconds`` is the live-transcript cadence the page
        should use — ``0`` means "transcribe once, on stop".
        """
        reachable, reason, serving, url = self.probe()
        return {
            "enabled": reachable,
            "reason": None if reachable else reason,
            "url": url,
            # The fallback is only ever a saved address.
            "source": SOURCE_SAVED if serving == FALLBACK else self.source,
            "serving": serving,
            "partial_interval_seconds": self.partial_interval,
            "checked_at": self._probe.checked_at,
        }

    # ---------------------------------------------------------- transcribe
    def transcribe(self, audio: bytes, *, content_type: str = AUDIO_CONTENT_TYPE) -> str:
        """The clip's transcript, or :class:`VoiceError` saying why not."""
        reason = self.unconfigured_reason
        if reason:
            raise VoiceError(reason, code="voice_disabled", http_status=409)
        if not audio:
            raise VoiceError("no audio in the request body", code="validation_error", http_status=422)
        if len(audio) > MAX_AUDIO_BYTES:
            raise VoiceError(
                f"recording is {len(audio)} bytes — the limit is {MAX_AUDIO_BYTES}",
                code="audio_too_large", http_status=413,
            )
        body, header = build_multipart(
            audio, filename="clip.wav", content_type=content_type,
            fields={"response_format": "json"},
        )
        unreachable: list[str] = []
        for name, url in self.targets():
            started = time.monotonic()
            try:
                # security-exempt: `url` is the hub or the whisper address in the owner's config file; no route writes it and no request names it
                res = pooled_request(
                    "POST", url, timeout=TRANSCRIBE_TIMEOUT_S,
                    data=body, headers={"Content-Type": header, **client_id_headers("voice")},
                )
            except requests.exceptions.RequestException as exc:
                # Never reached at all — the one case that earns a second try
                # somewhere else. `requests` collapses urllib's URLError, the
                # socket timeout and the bare OSError into this one tree, so
                # "nobody answered" stays exactly one branch.
                unreachable.append(f"{_LABELS[name]} ({url}): {exc.__class__.__name__}: {exc}")
                logger.warning("⚠️ voice: %s did not answer — %s", url, exc)
                continue
            if res.status_code >= 400:
                # It answered. Whatever it said *is* the answer — asking the
                # next endpoint instead would substitute a different engine's
                # opinion for a failure the caller needs to see.
                said = res.content.decode("utf-8", errors="replace").strip()[:_UPSTREAM_BODY_CHARS]
                logger.warning(
                    "⚠️ voice: %s refused the clip — HTTP %s %s", url, res.status_code, said
                )
                raise VoiceError(
                    f"{_LABELS[name]} rejected the recording (HTTP {res.status_code})",
                    code="voice_rejected", http_status=502,
                    detail=f"{url} answered {res.status_code}: {said or '(no body)'} "
                           f"— sent {len(audio)} bytes of {content_type}",
                )
            served = res.headers.get("x-hub-served-model")
            served_host = res.headers.get("x-hub-served-host")
            text = clean_transcript(_text_of(res.content))
            # The hub names what actually served the clip, which is the whole
            # point of going through it: this line is how "parakeet or the CPU
            # fallback?" is answered after the fact.
            logger.info(
                "ℹ️ voice: %d bytes of %s → %d chars in %.1f s via %s%s",
                len(audio), content_type, len(text), time.monotonic() - started,
                served or _LABELS[name], f"@{served_host}" if served_host else "",
            )
            return text

        self._probe.invalidate()      # every endpoint just proved itself unreachable
        raise VoiceError(
            "no transcription endpoint answered",
            code="voice_unavailable", http_status=503,
            detail=" · ".join(unreachable),
        )
