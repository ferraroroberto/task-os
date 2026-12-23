"""Folder refs ↔ absolute paths — the placeholder contract (Step 9).

A folder ref is stored **unresolved**: ``{onedrive}/house/kitchen``,
``{user}/code/garden-bot``, ``{sharepoint:docs}/plans``. Two things resolve
it, never the browser:

- **this server**, for display (the chip tooltip, the phone's copy popover,
  the drawer's field) — :func:`resolve` with ``config.placeholders``, where a
  ``{sharepoint:<name>}`` token reads ``placeholders.sharepoint.<name>``
  (flattened by ``src.settings.config`` to the key ``sharepoint:<name>``);
- **the per-PC opener** (``assets/opener/opener.cmd``), for opening — the same tokens
  from that PC's environment (``%OneDrive%`` / ``%OneDriveCommercial%``,
  ``%USERNAME%``) and its ``opener.env``.

:func:`to_ref` is the reverse mapping for a pasted absolute path (the drawer's
Folder field, the folder-index picker): the **longest** configured value that
prefixes the path, on a segment boundary, case-insensitively, becomes the
token — ``E:/onedrive/house`` → ``{onedrive}/house``. Paths are compared and
returned with forward slashes (the folder index and the config use them; the
opener flips them for Explorer).

A path no configured value prefixes may still come from **another PC**: one
under a Windows user profile (``C:/Users/<you>/…``) folds to
``C:/Users/{user}/…`` — ``{user}`` is the user *name*, which each opener
expands from ``%USERNAME%`` — and one whose first folder under the profile is a
SharePoint sync root folds to ``{sharepoint:<name>}/…`` (see
:func:`_profile_ref`). The shared profiles (``Public``, ``Default``) stay as
they are: they name the same folder on every PC.

Unknown tokens are left verbatim and reported in ``unresolved`` — an
unestablished fact is its own visible state, never a silently wrong path.

:func:`web_url` is the phone's third road: a ref whose **leading** token
has a ``config.web_roots`` entry gets the provider's *web* URL derived —
``web_roots.onedrive + "/house/kitchen"``, each segment percent-encoded — so a
device with no opener can still open the folder in the cloud UI. No web root,
no leading token, or a token left in the remainder → ``None``, never a guess.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from urllib.parse import quote

OPENER_SCHEME = "taskos"
_TOKEN_START = "{"
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z0-9_:.-]+)\}")
_LEADING_TOKEN_RE = re.compile(r"^\{([A-Za-z0-9_:.-]+)\}(?:/(.*))?$")
_PROFILE_RE = re.compile(r"^([A-Za-z]:)/Users/([^/]+)(?:/(.*))?$", re.IGNORECASE)
_SHARED_PROFILES = frozenset({"public", "default", "default user", "all users"})
_SHAREPOINT_PREFIX = "sharepoint:"
#: OneDrive names a library's sync root ``<Tenant> - <Library>``.
_SYNC_ROOT_SEP = " - "


def resolve_placeholders(value: str, placeholders: Mapping[str, str]) -> str:
    """Expand ``{onedrive}``-style tokens from ``config.placeholders``.

    Unknown tokens are left verbatim so the caller can see (and report) what
    is missing — see :func:`unresolved_placeholders`. Used for the mirror /
    backup dirs and for every folder ref.
    """
    return _PLACEHOLDER_RE.sub(lambda m: str(placeholders.get(m.group(1), m.group(0))), value or "")


def unresolved_placeholders(value: str) -> list[str]:
    """The ``{tokens}`` still present after :func:`resolve_placeholders`."""
    return _PLACEHOLDER_RE.findall(value or "")


def normalize_path(path: str) -> str:
    """Forward slashes, no duplicate separators, no trailing slash (drive roots keep ``X:/``)."""
    p = (path or "").strip().replace("\\", "/")
    while "//" in p:
        p = p.replace("//", "/")
    if len(p) > 3 and p.endswith("/"):
        p = p.rstrip("/")
    if len(p) == 2 and p[1] == ":":
        p += "/"
    return p


def path_key(path: str) -> str:
    """One path in the form two spellings of it compare equal by.

    folder-explorer reports Windows paths with backslashes and this app resolves
    refs to forward slashes, so a raw comparison would call one folder two.
    """
    return normalize_path(path).casefold()


def is_ref(value: str) -> bool:
    """``True`` when the value carries at least one ``{token}``."""
    return bool(unresolved_placeholders(value or ""))


def opener_url(ref: str) -> str:
    """The ``taskos://open?ref=…`` link the folder chip carries (``encodeURIComponent``-style)."""
    return f"{OPENER_SCHEME}://open?ref={quote(ref or '', safe='')}"


def web_url(ref: str, web_roots: Mapping[str, str]) -> str | None:
    """The cloud web twin of a ref, or ``None`` when there is none to derive.

    ``{onedrive}/house/kitchen`` with ``web_roots = {"onedrive": "https://…"}``
    → ``https://…/house/kitchen``, each remaining segment percent-encoded (the
    join is a plain path append — the root decides everything before it).
    ``None`` when the ref doesn't *start* with a token, the token has no
    non-empty web root, or the remainder still carries a ``{token}`` — a URL
    with an unexpanded token in it would be a guess, not a twin.
    """
    m = _LEADING_TOKEN_RE.match(normalize_path(ref or ""))
    if not m:
        return None
    root = str(web_roots.get(m.group(1)) or "").strip().rstrip("/")
    rest = m.group(2) or ""
    if not root or _TOKEN_START in rest:
        return None
    encoded = "/".join(quote(seg, safe="") for seg in rest.split("/") if seg)
    return f"{root}/{encoded}" if encoded else root


@dataclass(frozen=True)
class Resolved:
    """What the API hands the UI for one ref."""

    ref: str
    path: str
    resolved: bool
    unresolved: list[str] = field(default_factory=list)
    web_url: str | None = None

    @property
    def href(self) -> str:
        return opener_url(self.ref)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["href"] = self.href
        return d


def resolve(ref: str, placeholders: Mapping[str, str], web_roots: Mapping[str, str] | None = None) -> Resolved:
    """Expand every known ``{token}`` in ``ref``; unknown ones stay and are listed.

    A value with no token at all (an absolute path pasted as-is) resolves to
    itself. The result path uses forward slashes. ``web_roots`` (when given)
    adds the derived cloud twin as ``web_url`` — see :func:`web_url`.
    """
    ref = (ref or "").strip()
    expanded = resolve_placeholders(ref, placeholders)
    missing = unresolved_placeholders(expanded)
    return Resolved(
        ref=ref,
        path=normalize_path(expanded) if expanded else "",
        resolved=not missing and bool(expanded),
        unresolved=missing,
        web_url=web_url(ref, web_roots) if web_roots else None,
    )


def to_ref(path: str, placeholders: Mapping[str, str]) -> str:
    """Absolute path → the shortest ref the configured placeholders allow.

    Longest configured value wins (``{sharepoint:docs}`` = ``E:/onedrive/Tenant/docs``
    beats ``{onedrive}`` = ``E:/onedrive``); the match must end on a segment
    boundary so ``E:/onedrive2/x`` never becomes ``{onedrive}2/x``. A value
    that already carries a token is returned normalized, untouched otherwise.
    """
    raw = (path or "").strip()
    if not raw:
        return ""
    if is_ref(raw):
        return normalize_path(raw)
    p = normalize_path(raw)
    p_low = p.lower()
    best_name = ""
    best_len = 0
    for name, value in placeholders.items():
        v = normalize_path(str(value or ""))
        if not v:
            continue
        v_low = v.lower()
        if p_low == v_low:
            candidate_len = len(v)
        elif p_low.startswith(v_low.rstrip("/") + "/"):
            candidate_len = len(v.rstrip("/"))
        else:
            continue
        if candidate_len > best_len:
            best_len = candidate_len
            best_name = name
    if not best_name:
        return _profile_ref(p, placeholders) or p
    rest = p[best_len:].lstrip("/")
    return _TOKEN_START + best_name + "}" + ("/" + rest if rest else "")


def _sync_root_tails(placeholders: Mapping[str, str]) -> list[tuple[list[str], str]]:
    """Each ``sharepoint:<name>`` value as the folder segments it starts with
    under any profile, longest first.

    A value under a profile contributes its path below the profile; any other
    contributes its last two segments (``<Tenant>/<Library>``) and, when it reads
    ``<Tenant> - <Library>``, its last one. A bare last segment such as
    ``Documents`` would also name the profile's own folder, so it never counts.
    """
    tails: list[tuple[list[str], str]] = []
    for name, value in placeholders.items():
        if not name.startswith(_SHAREPOINT_PREFIX):
            continue
        v = normalize_path(str(value or ""))
        m = _PROFILE_RE.match(v)
        segs = [x for x in (m.group(3) if m else v).split("/") if x]
        if m:
            candidates = [segs]
        else:
            candidates = [segs[-2:]] if len(segs) > 2 else []
            if segs and _SYNC_ROOT_SEP in segs[-1]:
                candidates.append(segs[-1:])
        tails.extend((c, name) for c in candidates if c)
    return sorted(tails, key=lambda t: len(t[0]), reverse=True)


def _profile_ref(path: str, placeholders: Mapping[str, str]) -> str | None:
    """A path under any PC's user profile → its portable ref, or ``None``.

    The first folders below the profile that match a configured SharePoint sync
    root (:func:`_sync_root_tails`, or a ``<Tenant> - <name>`` folder for a
    ``sharepoint:<name>`` placeholder) become that token; anything else keeps
    the drive and ``Users`` and swaps the user name for ``{user}``.
    """
    m = _PROFILE_RE.match(path)
    if not m or m.group(2).casefold() in _SHARED_PROFILES:
        return None
    segs = [x for x in (m.group(3) or "").split("/") if x]
    low = [x.casefold() for x in segs]
    for tail, name in _sync_root_tails(placeholders):
        if low[: len(tail)] == [x.casefold() for x in tail]:
            return _token_ref(name, segs[len(tail):])
    if low:
        for name in placeholders:
            library = name[len(_SHAREPOINT_PREFIX):] if name.startswith(_SHAREPOINT_PREFIX) else ""
            if library and low[0].endswith((_SYNC_ROOT_SEP + library).casefold()):
                return _token_ref(name, segs[1:])
    return _token_ref("user", segs, base=m.group(1) + "/Users/")


def _token_ref(name: str, rest: list[str], *, base: str = "") -> str:
    """``base`` + ``{name}`` + the remaining segments, slash-joined."""
    return base + _TOKEN_START + name + "}" + "".join("/" + seg for seg in rest)
