"""Hold the digest summary's priority claims against the digest's own data.

The summary model is local and its wording varies, so what it says about a
task's priority is checked in code. A claim is tied to a task only where the
wording attaches it to that task's exact title: ``T (high)``, ``T is a high
priority``, ``high-priority tasks such as T``. A name merely sharing a sentence
with a claim is not enough, and advice ("make T a top priority") is no claim.
A claim tied to no title is left as written and logged as unchecked.

The data knows one level above medium, so *high*, *top* and *urgent* all claim
``high``. A task listed with ``high`` anywhere in the digest, as planned or as
it is now, may be called that.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# a masked task title: its index between two NULs, which no model text carries
_TOKEN = r"\x00\d+\x00"
_LIST = rf"{_TOKEN}(?:(?:\s*,\s*(?:(?:and|or)\s+)?|\s+and\s+|\s*&\s*){_TOKEN})*"
_WORDS = r"(?:high|top|urgent)[ -]priority|urgent"
_CLAIM = rf"(?<![\w-])(?P<claim>{_WORDS})(?![\w-])"
_NOUN = r"(?:\s+(?P<noun>tasks?|items?|ones?)(?!\w))?"

# "T (high)", "T [priority: high; status: todo]", "A and B (both high priority)"
_ANNOTATION = re.compile(rf"(?P<list>{_LIST})\s*(?:\((?P<round>[^()\x00]*)\)|\[(?P<square>[^\[\]\x00]*)\])")
_SEGMENT = re.compile(
    r"\s*(?P<all>(?:both|all|each)\s+)?(?:an?\s+)?(?:priority:\s*)?"
    r"(?P<claim>(?:high|top|urgent)(?:[ -]priority)?)(?:\s+(?:tasks?|items?))?\s*",
    re.IGNORECASE,
)

# "T was a high priority", "T, a high-priority task,", "T: urgent."
_PREDICATE = re.compile(
    rf"(?P<list>{_LIST})(?:"
    r"(?:\s*,\s*(?:(?:which|who)\s+(?:is|was|are|were)\s+|(?=(?:an?|both|all)\s))"
    r"|\s+(?P<verb>is|was|are|were|remains?|remained|stays?|stayed)\s+)"
    r"(?:(?:both|all|also|still)\s+)*(?:(?:marked|labell?ed|flagged|set|listed)\s+(?:as\s+)?)?(?:an?\s+)?"
    rf"{_CLAIM}"
    # "T, a high-priority task U" speaks of U, not of T
    r"(?!(?:\s+(?:tasks?|items?))?,?\s*(?:(?:such as|like|including)\s+)?\x00)"
    rf"|\s*[—–:-]\s*(?:an?\s+)?(?P<dashed>{_WORDS})(?=\s*(?:$|[.,;)])))",
    re.IGNORECASE,
)

# "high-priority T", "high priority item T", "high-priority tasks, such as A and B"
_BEFORE = re.compile(
    _CLAIM + _NOUN
    + r"(?:\s*[:—–]\s*|,?\s+(?:such as|like|including|namely|specifically|notably|particularly|especially)\s+|\s*\(\s*(?:(?:e\.g\.,?|such as)\s+)?|\s+)"
    + rf"(?P<list>{_LIST})",
    re.IGNORECASE,
)

_NEGATED = re.compile(r"(?:\bnot|\bno longer|\bnever|\bnon)[\s-]+(?:(?:an?|marked|as)\s+)*$", re.IGNORECASE)

# "Ensure T and U remain high priority" asks for it, and says nothing of the data
_ADVISED = re.compile(r"\b(?:ensure|make sure|keep|let|whether|if|should|must)\b[^.;:]*$", re.IGNORECASE)

#: how a corrected claim names the level the data holds
_LEVEL_WORDS = {"medium": "medium", "low": "low", "none": "unset"}


@dataclass(frozen=True)
class _Task:
    ids: tuple[int, ...]
    priorities: tuple[str, ...]  # every level the digest gives this title


@dataclass(frozen=True)
class _Claim:
    start: int  # the claim's own words
    end: int
    after: int  # where a note on a mixed group goes
    tokens: tuple[int, ...]


def _task_rows(data: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    for section in (data.get("tasks"), data.get("comments"), data.get("plan")):
        for value in (section or {}).values():
            if isinstance(value, list):
                yield from value


def _known(data: Mapping[str, Any]) -> dict[str, _Task]:
    """``title (folded) → its task ids and every priority the digest states``."""
    ids: dict[str, set[int]] = {}
    levels: dict[str, list[str]] = {}
    for row in _task_rows(data):
        key = " ".join(row["title"].split()).casefold()
        if not key:
            continue
        ids.setdefault(key, set()).add(row["id"])
        seen = levels.setdefault(key, [])
        # today's level first: it is the one a correction names
        for field in ("priority_now", "priority"):
            if field in row and (level := row[field] or "none") not in seen:
                seen.append(level)
    return {k: _Task(tuple(sorted(ids[k])), tuple(levels[k])) for k in ids}


def _title_pattern(known: Mapping[str, _Task]) -> re.Pattern[str] | None:
    if not known:
        return None
    # longest first, so a title holding a shorter one wins
    titles = (r"\s+".join(map(re.escape, k.split())) for k in sorted(known, key=len, reverse=True))
    wrap = r"""[*_`"'“”‘’]*"""
    return re.compile(rf"{wrap}(?<!\w)(?P<title>{'|'.join(titles)})(?!\w){wrap}", re.IGNORECASE)


def _mask(line: str, pattern: re.Pattern[str] | None) -> tuple[str, list[tuple[str, str]]]:
    """The line with each task title as a token, and ``(as written, key)`` per token."""
    found: list[tuple[str, str]] = []
    if pattern is None:
        return line, found

    def swap(m: re.Match[str]) -> str:
        found.append((m.group(0), " ".join(m.group("title").split()).casefold()))
        return f"\x00{len(found) - 1}\x00"

    return pattern.sub(swap, line), found


def _unmask(line: str, found: list[tuple[str, str]]) -> str:
    return re.sub(r"\x00(\d+)\x00", lambda m: found[int(m[1])][0], line)


def _tokens(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\x00(\d+)\x00", text))


def _annotations(line: str) -> Iterator[_Claim]:
    for m in _ANNOTATION.finditer(line):
        group = "round" if m.group("round") is not None else "square"
        offset = m.start(group)
        for part in re.finditer(r"[^,;]+", m.group(group)):
            seg = _SEGMENT.fullmatch(part.group(0))
            if seg is None:
                continue
            tokens = _tokens(m.group("list"))
            yield _Claim(
                offset + part.start() + seg.start("claim"), offset + part.start() + seg.end("claim"),
                m.end(), tokens if seg.group("all") else tokens[-1:],
            )


def _predicates(line: str) -> Iterator[_Claim]:
    for m in _PREDICATE.finditer(line):
        if _ADVISED.search(line[:m.start("list")]):
            continue
        name = "claim" if m.group("claim") else "dashed"
        tokens = _tokens(m.group("list"))
        # "A and B is …" says it of B alone
        alone = (m.group("verb") or "").lower() in ("is", "was", "remains", "stays") or name == "dashed"
        noun = re.compile(_NOUN).match(line, m.end())
        yield _Claim(m.start(name), m.end(name), noun.end(), tokens[-1:] if alone else tokens)


def _befores(line: str) -> Iterator[_Claim]:
    for m in _BEFORE.finditer(line):
        # "top priority: T" is how advice is headed, not a claim about T
        if m.group("claim").lower().startswith("top") and ":" in line[m.end("claim"):m.start("list")]:
            continue
        tokens = _tokens(m.group("list"))
        single = (m.group("noun") or "").lower() in ("task", "item")
        end = line.index("\x00", line.index("\x00", m.start("list")) + 1) + 1 if single else m.end()
        yield _Claim(m.start("claim"), m.end("claim"), end, tokens[:1] if single else tokens)


def _claims(line: str) -> list[_Claim]:
    """Each claim tied to a title, once, by the closest wording that ties it."""
    bound: dict[int, _Claim] = {}
    for claim in (*_annotations(line), *_predicates(line), *_befores(line)):
        if not _NEGATED.search(line[:claim.start]):
            bound.setdefault(claim.start, claim)
    return [bound[k] for k in sorted(bound)]


def _reworded(claim: str, level: str, *, annotation: bool) -> str:
    word = _LEVEL_WORDS[level]
    parts = re.split(r"([ -])", claim)
    if len(parts) > 1:
        out = f"{word}{parts[1]}{parts[2]}"
    elif claim.lower() == "urgent":
        out = f"{word}-priority"
    else:  # a bare "(high)" or "priority: high" label
        out = level if annotation else word
    return out[:1].upper() + out[1:] if claim[:1].isupper() else out


def _article(before: str, word: str) -> str:
    """``a``/``an`` ahead of a reworded claim agrees with its new first letter."""
    fit = "an" if word[:1].lower() in "aeiou" else "a"
    return re.sub(
        r"\b([Aa])n?(\s+)$", lambda m: (fit if m[1] == "a" else fit.capitalize()) + m[2], before,
    )


def _note(titles: list[tuple[str, _Task]]) -> str:
    said = [
        f"{name} has no priority" if task.priorities[0] == "none" else f"{name} is {task.priorities[0]} priority"
        for name, task in titles
    ]
    return f" ({'; '.join(said)})"


def _correct(line: str, found: list[tuple[str, str]], known: Mapping[str, _Task]) -> tuple[str, list[int], int]:
    """The masked line corrected, the task ids corrected, and how many claims stayed unchecked."""
    claims = _claims(line)
    stated = [m for m in re.finditer(_CLAIM, line, re.IGNORECASE) if not _NEGATED.search(line[:m.start()])]
    unchecked = sum(not any(c.start <= m.start() < c.end for c in claims) for m in stated)
    corrected: list[int] = []
    edits: list[tuple[int, int, str]] = []
    for c in claims:
        wrong = [(found[t][0], known[found[t][1]]) for t in c.tokens if "high" not in known[found[t][1]].priorities]
        if not wrong:
            continue
        corrected += [i for _, task in wrong for i in task.ids]
        levels = {task.priorities[0] for _, task in wrong}
        if len(wrong) == len(c.tokens) and len(levels) == 1:
            annotation = line[:c.start].rfind("(") > line[:c.start].rfind(")") or line[:c.start].endswith(": ")
            edits.append((c.start, c.end, _reworded(line[c.start:c.end], levels.pop(), annotation=annotation)))
        else:  # one wording cannot fit them all: say which are not, beside it
            edits.append((c.after, c.after, _note(wrong)))
    for start, end, text in sorted(edits, reverse=True):
        head = _article(line[:start], text) if end > start else line[:start]
        line = head + text + line[end:]
    return line, corrected, unchecked


def check_priority_claims(text: str, data: Mapping[str, Any]) -> str:
    """``text`` with every priority claim the digest ``data`` contradicts put right."""
    known = _known(data)
    pattern = _title_pattern(known)
    lines, corrected, unchecked = [], [], []
    for number, line in enumerate(text.split("\n"), 1):
        masked, found = _mask(line, pattern)
        masked, ids, loose = _correct(masked, found, known)
        corrected += ids
        unchecked += [number] * loose
        lines.append(_unmask(masked, found))
    # ids and line numbers only: the log never carries the summary's words
    if corrected:
        logger.info(
            "ℹ️ digest summary: corrected a priority claim about task(s) %s",
            ", ".join(map(str, sorted(set(corrected)))),
        )
    if unchecked:
        logger.info(
            "ℹ️ digest summary: %d priority claim(s) unchecked, no task title tied to them (line(s) %s)",
            len(unchecked), ", ".join(map(str, sorted(set(unchecked)))),
        )
    return "\n".join(lines)
