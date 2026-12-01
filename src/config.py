"""Project configuration — ``config/config.json`` with a committed sample twin.

The real file is gitignored (it carries this machine's paths); the committed
``config/config.sample.json`` documents every key. Loading is defensive: a
missing real file falls back to the sample so a fresh clone boots — with the
markdown mirror and the backup **off** (the sample's placeholders resolve to
a real synced folder; a checkout without its own config must never write
into it) — and every key has a code-level default so a partial file
never crashes startup.

``TASKOS_CONFIG_PATH`` overrides the file location — the e2e harness points a
disposable instance at a temp copy so the gate never reads (or writes) the
real config.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src import password
from src.features import features_block, off_keys, on_keys
from src.members.people import IMPLICIT_PERSON, Person, resolve_you
from src.runtime import files as runtime_files
from src.runtime.checkout import is_linked_worktree
from src.sharing.settings import NetworkSharingConfig, TeamSyncConfig

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
CONFIG_PATH = CONFIG_DIR / "config.json"
CONFIG_SAMPLE_PATH = CONFIG_DIR / "config.sample.json"
CONFIG_PATH_ENV = "TASKOS_CONFIG_PATH"

DEFAULT_PORT = 8448
#: folder-explorer's own address on this PC (https, its fleet port). Applies only
#: when ``search.folder_explorer_url`` is absent; an explicit blank turns search off.
DEFAULT_FOLDER_EXPLORER_URL = "https://127.0.0.1:8453"
SERVERS = ("hypercorn", "uvicorn")


@dataclass(frozen=True)
class IssuesConfig:
    """``provider`` github | gitlab; ``owner`` the GitHub owner or the GitLab
    group path; ``host`` the GitLab hostname (blank = gitlab.com — GitHub
    ignores it)."""

    provider: str = "github"
    owner: str = ""
    assignee: str = "@me"
    sync_minutes: int = 10
    host: str = ""


@dataclass(frozen=True)
class MirrorConfig:
    dir: str = "{onedrive}/task-os/mirror"
    backup_dir: str = "{onedrive}/task-os/backup"


@dataclass(frozen=True)
class SearchConfig:
    """The Search tab's indexes.

    ``folder_explorer_url``  folder-explorer's address: the Folders and Emails
                        groups ask its v1 search API, task-os keeps no index of
                        its own. Absent from the file = folder-explorer on this
                        PC (``https://127.0.0.1:8453``), or off in a linked git
                        worktree's own config; set = that address; set blank =
                        off, both groups say so. (The dataclass default is blank
                        so a hand-built config never reaches out.)
    ``email_deep_url``  folder-explorer's page (``https://<your-host>.ts.net:8453/``).
                        Set, the Emails group links to its own email search with
                        the same words, where operators, facets and Show all live;
                        blank, no link.
    """

    folder_explorer_url: str = ""
    email_deep_url: str = ""


@dataclass(frozen=True)
class CaptureConfig:
    """Inbound capture — things flagged elsewhere become Inbox tasks.

    The email poller asks folder-explorer's flagged-mail endpoint at
    ``search.folder_explorer_url``. ``email_poll_minutes`` ≤ 0 turns the poller off
    with that as its visible reason.
    """

    email_poll_minutes: int = 10


@dataclass(frozen=True)
class VoiceConfig:
    """Voice quick-add — where a recorded phrase goes to become text.

    Two endpoints, the pattern ``voice-transcriber`` already uses:

    ``transcribe_url``  the **hub** (``local-llm-hub`` on :8000). No model is
                        named in the request, so the hub applies its
                        ``roles.audio.transcribe`` chain — parakeet on the
                        Mac's ANE first, whisper behind it — and the call
                        lands in its observability ring. Blank = voice off,
                        with that as the visible reason everywhere.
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

    transcribe_url: str = "http://127.0.0.1:8000/v1/audio/transcriptions"
    fallback_url: str = ""
    partial_interval_seconds: float = 1.5


@dataclass(frozen=True)
class EnrichConfig:
    """Turning a spoken sentence into title + description.

    ``url``    the hub's OpenAI-shape chat endpoint. Blank = enrichment off,
               with that as the visible reason; the transcript still lands and
               still gets the deterministic quick-add parse.
    ``model``  named on purpose, unlike transcription. ``agentic_light`` and
               ``agentic_light_nothink`` are the same llama-server here and
               both reject schema-constrained decoding (their template injects
               a ``<think>`` prefix the grammar cannot accommodate), so the
               JSON is asked for in the prompt and validated in
               :mod:`src.enrich` instead.
    """

    url: str = "http://127.0.0.1:8000/v1/chat/completions"
    model: str = "agentic_light_nothink"
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class AIConfig:
    """Staged AI inbox triage through the local LLM hub.

    ``enabled`` is the explicit off switch. ``base_url`` is the hub root used
    by the Anthropic SDK; ``model`` is deliberately configuration, never a
    client constant, because the hub's model catalogue changes independently
    of task-os.
    """

    enabled: bool = True
    base_url: str = "http://127.0.0.1:8000"
    model: str = "claude_haiku"
    timeout_seconds: float = 30.0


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
                 the map it returns (:func:`~src.archive_renumber.apply_renumber_map`).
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


@dataclass(frozen=True)
class CalendarConfig:
    """The read-only calendar lane on Today.

    ``ics_url``          a private ICS address (Google's "secret address in
                         iCal format", Outlook's published ICS link;
                         ``webcal://`` is read as ``https://``). **A secret**:
                         anyone holding it reads the calendar, so it lives in
                         the gitignored real config only, is kept out of this
                         dataclass's ``repr``, and every log line, status and
                         error names its **host** alone. Blank = the lane is
                         off, with that as its visible reason.
    ``refresh_minutes``  how long a good copy is served before the next fetch
                         (a failed fetch is retried after a minute).
    ``timeout_seconds``  the bound on one fetch, and on how long a Today
                         request ever waits for one.
    """

    ics_url: str = field(default="", repr=False)
    refresh_minutes: int = 10
    timeout_seconds: float = 2.0


@dataclass(frozen=True)
class TeamConfig:
    """A shared install for a small team (Step 12). ``enabled`` off (the
    default) = the Step 7 model unchanged. On: ``/login`` also accepts the
    shared team password (``password_hash``, PBKDF2 — written only by
    ``scripts/set_team_password.py``) and each browser picks one of
    ``people`` as its name on comments and activity."""

    enabled: bool = False
    people: list[str] = field(default_factory=list)
    password_hash: str = ""


@dataclass(frozen=True)
class TimeConfig:
    """The time tracker. ``people`` are who track time (never empty: a
    missing or empty list is the one implicit person ``me``); with one person
    there is no picker, head-to-head or guess card. ``compare_area`` is the
    area slug the household comparison reads; ``long_timer_minutes`` how long
    a timer runs before the card asks whether it was forgotten."""

    people: tuple[Person, ...] = (IMPLICIT_PERSON,)
    compare_area: str = "home"
    long_timer_minutes: int = 180

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(p.id for p in self.people)


def _people(value: Any, key: str) -> tuple[Person, ...]:
    """A ``[{id, name}]`` block as validated people: an entry without an
    ``id``, or a repeated one, is dropped with a warning. Empty when nothing
    is usable — the caller picks the fallback."""
    people: list[Person] = []
    for item in value if isinstance(value, list) else []:
        person_id = str(item.get("id", "") or "").strip() if isinstance(item, dict) else ""
        if not person_id or any(p.id == person_id for p in people):
            logger.warning("⚠️ config: ignoring %s entry %r (needs a unique id)", key, item)
            continue
        people.append(Person(id=person_id, name=str(item.get("name", "") or "").strip() or person_id))
    return tuple(people)


@dataclass(frozen=True)
class PersonSecret:
    """One member's own sign-in: the bearer ``token``
    (``scripts/gen_token.py --person``) and the optional ``password_hash``
    (``scripts/set_password.py --person``)."""

    id: str
    token: str = ""
    password_hash: str = ""


@dataclass(frozen=True)
class AuthConfig:
    """Non-loopback access (Step 7). ``token`` is the bearer secret
    ``scripts/gen_token.py`` writes; ``password_hash`` the owner's legacy
    memorable alternative (PBKDF2, never plaintext), which
    :attr:`owner_password_hash` uses only until the vendored ``src/password.py``
    has stored its own hash.
    Both are the install owner's (``owner``: the first member's id). ``people``
    holds the other members' own secrets — only for ids still in the
    members list, so removing a member signs them out. No token anywhere (the
    committed sample) = only this PC can use the app."""

    token: str = ""
    password_hash: str = ""
    owner: str = IMPLICIT_PERSON.id
    people: tuple[PersonSecret, ...] = ()

    @property
    def enabled(self) -> bool:
        return bool(self.token) or any(p.token for p in self.people)

    def tokens(self) -> list[tuple[str, str]]:
        """``(member id, token)`` for every configured token, the owner's first."""
        pairs = [(self.owner, self.token)] if self.token else []
        return pairs + [(p.id, p.token) for p in self.people if p.token]

    @property
    def owner_password_hash(self) -> str:
        """The owner's password hash: ``src/password.py``'s once it has one, else the legacy config value."""
        return password.stored_hash() or self.password_hash

    def password_hashes(self) -> list[tuple[str, str]]:
        """``(member id, password hash)`` for every configured password, the owner's first."""
        owner_hash = self.owner_password_hash
        pairs = [(self.owner, owner_hash)] if owner_hash else []
        return pairs + [(p.id, p.password_hash) for p in self.people if p.password_hash]

    def token_of(self, person_id: str) -> str:
        """The token a member's sign-in hands back as the cookie ("" for none)."""
        return next((token for pid, token in self.tokens() if pid == person_id), "")


@dataclass(frozen=True)
class AlertsConfig:
    """Where a guessing alert goes (the fleet's ``coding alerts`` Telegram chat).
    ``notifier`` is ``"none"`` (the default: the lock-out still works, nobody is
    told) or ``"telegram"``, which needs both the bot token and the chat id. Both
    are secrets that live only in the ignored real config."""

    notifier: str = "none"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


@dataclass(frozen=True)
class AppConfig:
    site: str = "home"
    port: int = DEFAULT_PORT
    # hypercorn serves HTTP/2 over the certificate; uvicorn is the HTTP/1.1 fallback.
    server: str = "hypercorn"
    issues: IssuesConfig = field(default_factory=IssuesConfig)
    placeholders: dict[str, str] = field(default_factory=dict)
    web_roots: dict[str, str] = field(default_factory=dict)
    mirror: MirrorConfig = field(default_factory=MirrorConfig)
    search: SearchConfig = field(default_factory=SearchConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    enrich: EnrichConfig = field(default_factory=EnrichConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    archive: ArchiveConfig = field(default_factory=ArchiveConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    team: TeamConfig = field(default_factory=TeamConfig)
    time: TimeConfig = field(default_factory=TimeConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    people: tuple[Person, ...] = (IMPLICIT_PERSON,)
    # Who "you" are on this copy, as a member id: the author of what the web app and
    # the CLI write when no one else is named, whose tasks the mine view shows, and the
    # name other copies know this one by. Blank = the first team member, else none.
    you: str = ""
    features_off: frozenset[str] = frozenset()
    features_on: frozenset[str] = frozenset()
    network_sharing: NetworkSharingConfig = field(default_factory=NetworkSharingConfig)
    team_sync: TeamSyncConfig = field(default_factory=TeamSyncConfig)
    source_path: Path | None = None

    @property
    def install_name(self) -> str | None:
        """The name an unnamed write is signed with: the current name of the member
        ``you`` picks, else the first team member, else ``None`` (callers then fall
        back to the repo's default). A rename therefore changes it at once."""
        picked = self.person(self.you)
        if picked is not None:
            return picked.name
        return self.team.people[0] if self.team.people else None

    @property
    def acting(self) -> Person:
        """The member this copy is: the one ``you`` picks, else the install owner."""
        return self.person(self.you) or self.owner

    @property
    def sync_name(self) -> str:
        """What the other copies call this one: a name stored before it was tied to
        ``you``, else :attr:`install_name`; blank when neither is set."""
        return self.team_sync.name or self.install_name or ""

    @property
    def name_mismatch(self) -> tuple[str, str] | None:
        """``(stored shared-folder name, the name this copy acts as)`` when an existing
        config says two different people. Never settled on its own: the user picks."""
        shared, acting = self.team_sync.name, self.install_name
        if not shared or not acting or shared.casefold() == acting.casefold():
            return None
        return shared, acting

    @property
    def owner(self) -> Person:
        """The install owner — the first member."""
        return self.people[0]

    def person(self, person_id: str | None) -> Person | None:
        """The member with ``person_id``, or ``None`` when it is not (or no longer) one."""
        return next((p for p in self.people if p.id == person_id), None)

    def member_secret_problem(self, person_id: str) -> str | None:
        """Why ``person_id`` cannot hold a secret of its own
        (``gen_token.py --person`` / ``set_password.py --person``), else ``None``."""
        if person_id == self.owner.id:
            return f"{person_id!r} is the install owner — their token is auth.token (drop --person), their password python -m src.password set"
        if self.person(person_id) is None:
            ids = ", ".join(p.id for p in self.people)
            return f"{person_id!r} is not a member (people: {ids}) — add them to the people block first"
        return None


def config_path() -> Path:
    """The config file this process reads: env override → real → sample."""
    override = os.environ.get(CONFIG_PATH_ENV, "").strip()
    if override:
        return Path(override)
    if CONFIG_PATH.exists():
        return CONFIG_PATH
    return CONFIG_SAMPLE_PATH


def _is_sample(src: Path) -> bool:
    """``src`` is the committed sample itself — by any spelling of its path."""
    try:
        return src.resolve() == CONFIG_SAMPLE_PATH.resolve()
    except OSError:
        return src == CONFIG_SAMPLE_PATH


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v) for v in value]


def _as_float(value: Any, default: float, key: str) -> float:
    """A non-negative float from the file, or ``default`` with a warning.

    Same contract as :func:`_as_int` — absent takes the default silently,
    present-but-unusable earns a log line. A negative interval is unusable
    rather than "off": ``0`` is the documented way to turn a cadence off, and
    silently reading ``-1`` as that would hide a typo in the config.
    """
    if value is None:
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        logger.warning("⚠️ config: invalid %s %r — falling back to %s", key, value, default)
        return default
    if out < 0:
        logger.warning("⚠️ config: %s cannot be negative (%r) — falling back to %s", key, value, default)
        return default
    return out


def _as_int(value: Any, default: int, key: str) -> int:
    """An int from the file, or ``default`` with a warning — never a crash.

    ``None`` (the key is absent) takes the default silently; a value that is
    there but unusable is worth a line in the log, the same way an invalid
    ``port`` is.
    """
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        logger.warning("⚠️ config: invalid %s %r — falling back to %d", key, value, default)
        return default


def _flatten_placeholders(raw: dict[str, Any]) -> dict[str, str]:
    """``{"onedrive": "E:/onedrive", "sharepoint": {"docs": "…"}}`` → flat tokens.

    A nested map becomes ``<group>:<name>`` keys (``sharepoint:docs``), which
    is exactly the token spelled inside a folder ref (``{sharepoint:docs}``),
    so ``src.placeholders.resolve_placeholders`` needs no special case. Scalars stay as
    they are.
    """
    flat: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(value, dict):
            for sub, sub_value in value.items():
                flat[f"{key}:{sub}"] = str(sub_value)
        else:
            flat[str(key)] = str(value)
    return flat


def _read_raw(src: Path) -> dict[str, Any]:
    """The file's top-level object; ``{}`` (with a warning) when it is missing or unparseable."""
    try:
        return _as_dict(json.loads(src.read_text(encoding="utf-8")))
    except FileNotFoundError:
        logger.warning("⚠️ config: %s not found — using built-in defaults", src)
    except (OSError, ValueError) as exc:
        logger.warning("⚠️ config: could not parse %s (%s) — using built-in defaults", src, exc)
    return {}


def _port(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        logger.warning("⚠️ config: invalid port %r — falling back to %d", value, DEFAULT_PORT)
        return DEFAULT_PORT


def _server(value: Any) -> str:
    if value in SERVERS:
        return str(value)
    if value is not None:
        logger.warning("⚠️ config: invalid server %r — falling back to hypercorn", value)
    return SERVERS[0]


def _voice_config(voice: dict[str, Any]) -> VoiceConfig:
    return VoiceConfig(
        transcribe_url=str(voice.get("transcribe_url", VoiceConfig.transcribe_url) or "").strip(),
        fallback_url=str(voice.get("fallback_url", VoiceConfig.fallback_url) or "").strip(),
        partial_interval_seconds=_as_float(
            voice.get("partial_interval_seconds"), VoiceConfig.partial_interval_seconds,
            "voice.partial_interval_seconds",
        ),
    )


def _enrich_config(enrich: dict[str, Any]) -> EnrichConfig:
    return EnrichConfig(
        url=str(enrich.get("url", EnrichConfig.url) or "").strip(),
        model=str(enrich.get("model", EnrichConfig.model) or "").strip(),
        timeout_seconds=_as_float(
            enrich.get("timeout_seconds"), EnrichConfig.timeout_seconds,
            "enrich.timeout_seconds",
        ),
    )


def _ai_config(ai: dict[str, Any]) -> AIConfig:
    return AIConfig(
        enabled=bool(ai.get("enabled", AIConfig.enabled)),
        base_url=str(ai.get("base_url", AIConfig.base_url) or "").strip(),
        model=str(ai.get("model", AIConfig.model) or "").strip(),
        timeout_seconds=_as_float(
            ai.get("timeout_seconds"), AIConfig.timeout_seconds,
            "ai.timeout_seconds",
        ),
    )


def _archive_config(archive: dict[str, Any]) -> ArchiveConfig:
    return ArchiveConfig(
        enabled=bool(archive.get("enabled", ArchiveConfig.enabled)),
        candidates=_as_int(
            archive.get("candidates"), ArchiveConfig.candidates, "archive.candidates",
        ),
        confidence_threshold=_as_float(
            archive.get("confidence_threshold"), ArchiveConfig.confidence_threshold,
            "archive.confidence_threshold",
        ),
        timeout_seconds=_as_float(
            archive.get("timeout_seconds"), ArchiveConfig.timeout_seconds,
            "archive.timeout_seconds",
        ),
        model=str(archive.get("model", ArchiveConfig.model) or "").strip(),
        batch_size=_as_int(
            archive.get("batch_size"), ArchiveConfig.batch_size, "archive.batch_size",
        ),
        examples=_as_int(
            archive.get("examples"), ArchiveConfig.examples, "archive.examples",
        ),
        ai_timeout_seconds=_as_float(
            archive.get("ai_timeout_seconds"), ArchiveConfig.ai_timeout_seconds,
            "archive.ai_timeout_seconds",
        ),
        renumber=bool(archive.get("renumber", ArchiveConfig.renumber)),
    )


def _calendar_config(calendar: dict[str, Any]) -> CalendarConfig:
    return CalendarConfig(
        ics_url=str(calendar.get("ics_url", "") or "").strip(),
        refresh_minutes=_as_int(
            calendar.get("refresh_minutes"), CalendarConfig.refresh_minutes, "calendar.refresh_minutes",
        ),
        timeout_seconds=_as_float(
            calendar.get("timeout_seconds"), CalendarConfig.timeout_seconds, "calendar.timeout_seconds",
        ),
    )


def _mirror_block(src: Path, mirror: dict[str, Any]) -> dict[str, Any]:
    """The ``mirror`` block to use: the sample's is emptied.

    The sample documents the shape; its placeholders resolve to a real
    synced folder on the developer's machine. A checkout without its own
    config/config.json (a fresh clone, a git worktree) must therefore
    never mirror or back up into it: two databases rendering into one
    folder is how the live one lost data. Everything read-only
    (search roots, the issue provider) keeps working from the sample.
    """
    if not _is_sample(src):
        return mirror
    logger.warning(
        "⚠️ config: no config/config.json — using the committed sample; the markdown mirror and "
        "the backup stay off until you create it (the sample is documentation, never a folder to write into)"
    )
    return {"dir": "", "backup_dir": ""}


def _is_worktree_config(src: Path) -> bool:
    """``src`` is this checkout's own config (or the sample beside it) and the
    checkout is a linked git worktree."""
    return is_linked_worktree(PROJECT_ROOT) and src.resolve().parent == CONFIG_DIR.resolve()


def _folder_explorer_url(search: dict[str, Any], src: Path) -> str:
    """The configured address, blank when set blank. Absent = the local default,
    except in a linked worktree's own config: a test copy never reaches this
    PC's folder-explorer, which searches and files real mail, unless told to."""
    value = search.get("folder_explorer_url")
    if value is None:
        return "" if _is_worktree_config(src) else DEFAULT_FOLDER_EXPLORER_URL
    return str(value).strip()


#: Keys an older config may still carry; read by nothing now, noted once per process.
_RETIRED_SEARCH_KEYS = {"email_db": "flagged mail now comes from folder-explorer's API at search.folder_explorer_url"}
_retired_noted: set[str] = set()


def _note_retired(search: dict[str, Any]) -> None:
    for key, why in _RETIRED_SEARCH_KEYS.items():
        if key in search and key not in _retired_noted:
            _retired_noted.add(key)
            logger.info("ℹ️ config: search.%s is ignored — %s", key, why)


def load_config(path: Path | None = None) -> AppConfig:
    """Parse ``path`` (default: :func:`config_path`) into an :class:`AppConfig`.

    A missing or unparseable file logs a warning and yields the defaults —
    the webapp must still boot so the failure is visible in the UI/log rather
    than as a dead port.
    """
    src = path or config_path()
    raw = _read_raw(src)

    issues = _as_dict(raw.get("issues"))
    mirror = _mirror_block(src, _as_dict(raw.get("mirror")))
    search = _as_dict(raw.get("search"))
    _note_retired(search)
    capture = _as_dict(raw.get("capture"))
    voice = _as_dict(raw.get("voice"))
    enrich = _as_dict(raw.get("enrich"))
    ai = _as_dict(raw.get("ai"))
    archive = _as_dict(raw.get("archive"))
    calendar = _as_dict(raw.get("calendar"))
    team = _as_dict(raw.get("team"))
    time_block = _as_dict(raw.get("time"))
    auth = _as_dict(raw.get("auth"))
    alerts = _as_dict(raw.get("alerts"))
    placeholders = _flatten_placeholders(_as_dict(raw.get("placeholders")))
    # same nested-map flattening as placeholders: web_roots.sharepoint.docs → "sharepoint:docs"
    web_roots = _flatten_placeholders(_as_dict(raw.get("web_roots")))

    # One members list: the top-level ``people`` block; until there is
    # one, ``time.people`` (the deprecated spelling — same ids, so no time row
    # is ever rewritten); else the implicit owner. Each falls back on the other.
    listed = _people(raw.get("people"), "people")
    time_people = _people(time_block.get("people"), "time.people")
    people = listed or time_people or (IMPLICIT_PERSON,)
    people, you = resolve_you(people, raw.get("you"), raw.get("your_name"))
    team_people = [p.name for p in listed] if listed else _as_str_list(team.get("people"))

    return AppConfig(
        site=str(raw.get("site", "home")),
        port=_port(raw.get("port", DEFAULT_PORT)),
        server=_server(raw.get("server")),
        issues=IssuesConfig(
            provider=str(issues.get("provider", "github")),
            owner=str(issues.get("owner", "")),
            assignee=str(issues.get("assignee", "@me")),
            sync_minutes=_as_int(issues.get("sync_minutes"), 10, "issues.sync_minutes"),
            host=str(issues.get("host", "") or ""),
        ),
        placeholders=placeholders,
        web_roots=web_roots,
        mirror=MirrorConfig(
            dir=str(mirror.get("dir", MirrorConfig.dir)),
            backup_dir=str(mirror.get("backup_dir", MirrorConfig.backup_dir)),
        ),
        search=SearchConfig(
            folder_explorer_url=_folder_explorer_url(search, src),
            email_deep_url=str(search.get("email_deep_url", "") or "").strip(),
        ),
        capture=CaptureConfig(
            email_poll_minutes=_as_int(
                capture.get("email_poll_minutes"), CaptureConfig.email_poll_minutes,
                "capture.email_poll_minutes",
            ),
        ),
        voice=_voice_config(voice),
        enrich=_enrich_config(enrich),
        ai=_ai_config(ai),
        archive=_archive_config(archive),
        calendar=_calendar_config(calendar),
        team=TeamConfig(
            enabled=bool(team.get("enabled", False)),
            people=team_people,
            password_hash=str(team.get("password_hash", "") or "").strip(),
        ),
        time=TimeConfig(
            people=time_people or people,
            compare_area=str(time_block.get("compare_area", TimeConfig.compare_area) or "").strip(),
            long_timer_minutes=_as_int(
                time_block.get("long_timer_minutes"), TimeConfig.long_timer_minutes, "time.long_timer_minutes",
            ),
        ),
        auth=AuthConfig(
            token=str(auth.get("token", "") or "").strip(),
            password_hash=str(auth.get("password_hash", "") or "").strip(),
            owner=people[0].id,
            people=_person_secrets(auth.get("people"), people),
        ),
        alerts=_alerts_config(alerts),
        people=people,
        you=you,
        features_off=off_keys(raw.get("features")),
        features_on=on_keys(raw.get("features")),
        network_sharing=NetworkSharingConfig.from_raw(raw.get("network_sharing")),
        team_sync=TeamSyncConfig.from_raw(raw.get("team_sync")),
        source_path=src,
    )


def _alerts_config(alerts: dict[str, Any]) -> AlertsConfig:
    """``alerts``: a ``telegram`` notifier missing its token or chat id falls back
    to ``none`` (with a warning), so a half-filled block never breaks startup."""
    notifier = str(alerts.get("notifier", AlertsConfig.notifier) or "none").strip().lower()
    token = str(alerts.get("telegram_bot_token", "") or "").strip()
    chat = str(alerts.get("telegram_chat_id", "") or "").strip()
    if notifier not in ("none", "telegram"):
        logger.warning("⚠️ config: alerts.notifier %r is not none|telegram — alerts off", notifier)
        notifier = "none"
    if notifier == "telegram" and not (token and chat):
        logger.warning("⚠️ config: alerts.notifier is telegram but the bot token or chat id is blank — alerts off")
        notifier = "none"
    return AlertsConfig(notifier=notifier, telegram_bot_token=token, telegram_chat_id=chat)


def _person_secrets(value: Any, people: tuple[Person, ...]) -> tuple[PersonSecret, ...]:
    """``auth.people`` (``{<member id>: {token, password_hash}}``) for the ids
    still in the members list. A secret whose member is gone is dropped — that
    is how removing someone from the config signs them out."""
    members = {p.id for p in people}
    secrets: list[PersonSecret] = []
    for person_id, entry in _as_dict(value).items():
        if person_id not in members:
            logger.warning("⚠️ config: auth.people has a secret for %r, who is not a member — ignored", person_id)
            continue
        entry = _as_dict(entry)
        secrets.append(PersonSecret(
            id=person_id,
            token=str(entry.get("token", "") or "").strip(),
            password_hash=str(entry.get("password_hash", "") or "").strip(),
        ))
    return tuple(secrets)


def save_auth(
    *,
    token: str | None = None,
    password_hash: str | None = None,
    person: str | None = None,
    path: Path | None = None,
) -> Path:
    """Write ``auth.token`` / ``auth.password_hash`` into the **real** config —
    or, with ``person``, that member's ``auth.people.<id>`` pair.

    Only the fields passed (non-``None``) change; everything else in the file
    is preserved. A missing ``config/config.json`` is created from the
    committed sample first — the sample itself is never written (it is the
    public twin and must keep every secret empty). Used by ``scripts/gen_token.py``
    and ``scripts/set_password.py``; the running app re-reads config on
    restart only (``tray.bat --restart``).
    """
    target, raw = _read_for_secret_write(path)
    auth = _as_dict(raw.get("auth"))
    people = {str(k): _as_dict(v) for k, v in _as_dict(auth.get("people")).items()}
    entry = people.setdefault(person, {}) if person is not None else auth
    if token is not None:
        entry["token"] = token
    if password_hash is not None:
        entry["password_hash"] = password_hash
    raw["auth"] = {"token": str(auth.get("token", "")), "password_hash": str(auth.get("password_hash", ""))}
    if people:
        raw["auth"]["people"] = {
            pid: {"token": str(e.get("token", "")), "password_hash": str(e.get("password_hash", ""))}
            for pid, e in people.items()
        }
    return _write_secret_config(target, raw)


def save_team_password_hash(password_hash: str, *, path: Path | None = None) -> Path:
    """Write ``team.password_hash`` into the **real** config — the same
    contract as :func:`save_auth` (other keys, ``team.enabled`` and
    ``team.people`` included, are preserved; the sample is never written).
    Used by ``scripts/set_team_password.py`` only."""
    target, raw = _read_for_secret_write(path)
    raw["team"] = {**_as_dict(raw.get("team")), "password_hash": password_hash}
    return _write_secret_config(target, raw)


def can_write_config(src: Path | None) -> bool:
    """The running app loaded a real config file it may write back — not the
    committed sample (the public twin) and not defaults from a missing file."""
    return src is not None and not _is_sample(src) and src.exists()


def save_members(
    people: tuple[Person, ...], you: str, *, team_sync: TeamSyncConfig | None = None, path: Path | None = None,
) -> Path:
    """Write the top-level ``people`` block and ``you`` into the **real** config —
    the same contract as :func:`save_auth` (every other key is preserved; the
    sample is never written). ``you`` replaces the legacy ``your_name``. A
    ``time.people`` that only spelled the same members a second time goes too, so
    Time follows the one list; one naming other people stays. ``team_sync`` is written
    with them when given, so a name and who it belongs to never part. The caller passes
    the file the running app loaded (``AppConfig.source_path``) and reloads it."""
    target, raw = _read_for_secret_write(path)
    time_block = _as_dict(raw.get("time"))
    time_ids = [p.id for p in _people(time_block.get("people"), "time.people")]
    listed_ids = [p.id for p in _people(raw.get("people"), "people")]
    if "people" in time_block and time_ids == (listed_ids or time_ids):
        raw["time"] = {k: v for k, v in time_block.items() if k != "people"}
    raw["people"] = [{"id": p.id, "name": p.name} for p in people]
    raw.pop("your_name", None)
    raw["you"] = you
    if team_sync is not None:
        raw["team_sync"] = team_sync.to_raw()
    return _write_secret_config(target, raw)


def save_features(off: frozenset[str], *, on: frozenset[str] = frozenset(), path: Path | None = None) -> Path:
    """Write the ``features`` block (the switched-off blocks as ``false``, the opted-in
    ones as ``true``) into the **real** config, as :func:`save_members` does; every
    block at its default removes the key."""
    target, raw = _read_for_secret_write(path)
    raw.pop("features", None)
    if block := features_block(off, on):
        raw["features"] = block
    return _write_secret_config(target, raw)


def save_team_sync(team_sync: TeamSyncConfig, *, path: Path | None = None) -> Path:
    """Write the ``team_sync`` block into the **real** config, as :func:`save_members` does."""
    target, raw = _read_for_secret_write(path)
    raw["team_sync"] = team_sync.to_raw()
    return _write_secret_config(target, raw)


def _read_for_secret_write(path: Path | None) -> tuple[Path, dict[str, Any]]:
    target = path or CONFIG_PATH
    if target == CONFIG_SAMPLE_PATH:
        raise ValueError("refusing to write secrets into config.sample.json")
    if target.exists():
        return target, _as_dict(json.loads(target.read_text(encoding="utf-8")))
    logger.info("ℹ️ config: creating %s from the sample", target)
    return target, _as_dict(json.loads(CONFIG_SAMPLE_PATH.read_text(encoding="utf-8")))


def _write_secret_config(target: Path, raw: dict[str, Any]) -> Path:
    runtime_files.make_dir(target.parent)
    return runtime_files.save_text(target, json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
