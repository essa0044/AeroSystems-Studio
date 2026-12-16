"""Answer a question with excerpts from Studio's own guides, offline (roadmap 5.2, docs/tutor.md).

``ask()`` ranks the sections of the approved guides in ``GUIDES`` by the words they share with a question and
returns at most five excerpts, or says that the guides do not cover it. ``aerostudio/data/tutor-manifest.json``
holds the SHA-256 of every section; a section that differs from it is left out of the answer, and the answer names
it. Guides and questions are data: nothing in them is executed or followed, and no other file is read.

This module does not import Qt.
"""

import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import cache, cached_property
from pathlib import PurePosixPath

from . import resources

FORMAT = "aerostudio.tutor.v1"  # the response that --json prints
MANIFEST_FORMAT = "aerostudio.tutor-manifest.v1"
MANIFEST = "aerostudio/data/tutor-manifest.json"
REBUILD = "python -m aerostudio.tutor --build-manifest"

# The guides that explain units, evidence, models, equations and results. Plans, reviews, market, release, licence
# and developer documents stay out, and so does docs/tutor.md: its test questions would answer themselves.
GUIDES = (
    "docs/model-evidence.md",
    "docs/datasets.md",
    "docs/component-data.md",
    "docs/measured-data.md",
    "docs/uncertainty.md",
    "docs/prediction-records.md",
    "docs/reconciliation-report.md",
    "docs/first-experiments.md",
    "docs/workbench-guide.md",
    "docs/electrical-loads.md",
    "docs/dc-feeder.md",
    "docs/battery-data.md",
    "docs/battery-load-check.md",
    "docs/measured-battery-lab.md",
    "docs/cell-profile.md",
    "docs/endurance.md",
    "docs/flight-power.md",
    "docs/design-sweeps.md",
    "docs/aerodynamics-data.md",
    "docs/polar-imports.md",
    "docs/aircraft-polars.md",
    "docs/mass-properties.md",
    "docs/static-margin.md",
    "docs/design-tool-imports.md",
    "docs/structures-data.md",
    "docs/cantilever-check.md",
    "docs/trainer-flight.md",
    "docs/survey-missions.md",
)

QUESTION_LIMIT = 500  # characters
EXCERPTS = 5
EXCERPT_LIMIT = 1200  # characters of a guide in one excerpt, with a table's header
CUT = "[…]"  # marks where an excerpt leaves out text of its section

# The ranking's constants, chosen on the tuning half of the questions in tests/test_tutor.py
SATURATION, LENGTH = 1.2, 0.4  # BM25's k1 and b
# How many occurrences a word counts for in the section's heading and in the guide's title
HEADING_WEIGHT, TITLE_WEIGHT = 3, 1
# For two neighbouring words of the question that are neighbours in a guide too, as a share of a word's weight
PAIR_WEIGHT = 0.25
# For a section, list item or table row named after what the question asks for, such as "RMSE = …", likewise
NAME_WEIGHT = 2
COVERAGE = 0.45  # the share of the question's word weight that one of the best excerpts must hold
RELATIVE = 0.4  # the share of the best excerpt's score that a further excerpt must reach
# A question that asks what something is, such as "What does RMSE mean?"
DEFINITION = re.compile(
    r"^\W*what(?:['’]s| is| are| do(?:es)?\b.*\bmean)\b|\b(?:define|definition|meaning)\b", re.I
)

STOP_WORDS = frozenset(
    """a about an and any are as at be been but by can could describe did do does explain for from had has have how i
    if in into is it its many mean means me much my no not of on one or our please shall should so some tell than that
    the their them then there these they this those to us was we were what when where which who why will with would
    you your""".split()
)

# The guides' spelling of words that a question may spell in another way
SPELLINGS = {
    "aerofoil": "airfoil",
    "aluminum": "aluminium",
    "center": "centre",
    "fiber": "fibre",
    "gray": "grey",
    "license": "licence",
    "meter": "metre",
}

LIMITATIONS = (
    "The excerpts are copied from Studio's guides and chosen by the words they share with the question, so the "
    "right section can be missing.",
    "The tutor calculates nothing and changes nothing: it does not read or run your project.",
)


class TutorError(ValueError):
    """A question, guide or manifest that the tutor cannot use, with a plain reason."""


@dataclass(frozen=True)
class Section:
    """One heading of a guide and the text under it."""

    id: str  # the file and the heading, such as reconciliation-report#read-the-agreement
    path: str  # the repository path, such as docs/reconciliation-report.md
    title: str  # the guide's first heading
    heading: str
    text: str  # the Markdown under the heading, up to the next heading
    sha256: str  # of the heading line and the text, with "\n" line ends


@dataclass(frozen=True)
class Excerpt:
    """Part of one section, with its source."""

    id: str
    title: str
    heading: str
    path: str
    sha256: str  # of the whole section, as in the manifest
    text: str


@dataclass(frozen=True)
class Response:
    """The excerpts that answer a question, or none when the guides do not cover it."""

    question: str
    excerpts: tuple[Excerpt, ...]
    left_out: tuple[str, ...] = ()  # the sections that differ from the manifest

    @property
    def status(self) -> str:
        return "found" if self.excerpts else "not_covered"

    @property
    def limitations(self) -> tuple[str, ...]:
        if not self.left_out:
            return LIMITATIONS
        names = ", ".join(self.left_out[:3]) + (", …" if len(self.left_out) > 3 else "")
        count = (
            "1 section differs"
            if len(self.left_out) == 1
            else f"{len(self.left_out)} sections differ"
        )
        return (f"{count} from the tutor's manifest and cannot be quoted: {names}.", *LIMITATIONS)

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "question": self.question,
            "status": self.status,
            "excerpts": [
                {
                    "id": item.id,
                    "title": item.title,
                    "heading": item.heading,
                    "path": item.path,
                    "sha256": item.sha256,
                    "text": item.text,
                }
                for item in self.excerpts
            ],
            "left_out": list(self.left_out),
            "limitations": list(self.limitations),
        }


# Guides and sections


def plain(markdown: str) -> str:
    """A heading without its Markdown: links, emphasis and code marks."""
    return re.sub(r"[*`]|\[([^\]]*)\]\([^)]*\)", r"\1", markdown).strip()


def anchor(heading: str) -> str:
    """The link target of a heading, as GitHub and the guide viewer write it."""
    return re.sub(r"[^\w\s-]", "", heading.strip().lower()).replace(" ", "-")


def sections(path: str, text: str) -> tuple[Section, ...]:
    """Split a guide at its headings, outside code fences. A heading with no text of its own makes no section."""
    lines = re.sub(r"\r\n?", "\n", text.removeprefix("﻿")).split("\n")
    starts, fence = [], ""
    for number, line in enumerate(lines):
        mark = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
        elif mark:
            fence = mark[1]
        elif found := re.match(r"#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$", line):
            starts.append((number, plain(found[1])))
    result, used, stem = [], set(), PurePosixPath(path).stem
    for (start, heading), (end, _) in zip(starts, [*starts[1:], (len(lines), "")]):
        target = base = anchor(heading)
        repeats = 0
        while target in used:  # a repeated heading gets -1, -2 and so on, as on GitHub
            repeats += 1
            target = f"{base}-{repeats}"
        used.add(target)
        body = "\n".join(lines[start + 1 : end]).strip("\n")
        if body.strip():
            digest = hashlib.sha256(f"{lines[start]}\n{body}".encode()).hexdigest()
            result.append(Section(f"{stem}#{target}", path, starts[0][1], heading, body, digest))
    return tuple(result)


def guide_sections() -> tuple[Section, ...]:
    """Every section of the approved guides. Raises TutorError when this copy of Studio lacks one of them."""
    found = []
    for path in GUIDES:
        try:
            found += sections(path, resources.path(path).read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError) as error:
            raise TutorError(f"The tutor cannot read {path}: {error}") from error
    return tuple(found)


def manifest_text(found) -> str:
    """The manifest for these sections, one section on each line."""
    rows = [
        json.dumps(
            {"id": item.id, "path": item.path, "heading": item.heading, "sha256": item.sha256},
            ensure_ascii=False,
        )
        for item in found
    ]
    return f'{{"format": "{MANIFEST_FORMAT}", "sections": [\n' + ",\n".join(rows) + "\n]}\n"


def read_manifest() -> dict[str, dict]:
    """The manifest's sections by ID. Raises TutorError when it is missing or not a manifest."""
    try:
        data = json.loads(resources.path(MANIFEST).read_text(encoding="utf-8"))
        if data["format"] != MANIFEST_FORMAT:
            raise ValueError(f"its format is not {MANIFEST_FORMAT}")
        return {
            item["id"]: {key: item[key] for key in ("path", "heading", "sha256")}
            for item in data["sections"]
        }
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise TutorError(f"The tutor cannot read its manifest, {MANIFEST}: {error}") from error


def manifest_differences(found, approved: dict[str, dict]) -> list[str]:
    """What differs between the guides' sections and the manifest, one line for each section."""
    current = {
        item.id: {"path": item.path, "heading": item.heading, "sha256": item.sha256}
        for item in found
    }
    lines = [
        f"changed: {name}"
        for name in current
        if name in approved and current[name] != approved[name]
    ]
    lines += [f"not in the manifest: {name}" for name in current if name not in approved]
    return lines + [f"only in the manifest: {name}" for name in approved if name not in current]


# Words


def terms(text: str) -> list[str]:
    """The words and numbers of a text: Unicode-normalised, case-folded, singular, without stop words.

    ``LiFePO₄`` gives lifepo4, ``batteries`` battery, ``K_v`` kv, ``59,885`` 59885 and ``battery_power_w`` three
    words.
    """
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"['’]s\b|(?<=\d),(?=\d{3})", "", text)
    text = re.sub(r"\b([^\W\d_])_([^\W_]{1,3})\b", r"\1\2", text)  # a symbol with its subscript
    words = re.findall(r"\d+(?:\.\d+)+|[^\W_]+", text)
    words = [singular(word) for word in words if word not in STOP_WORDS]
    return [SPELLINGS.get(word, word) for word in words]


def singular(word: str) -> str:
    """A light plural rule: batteries, losses, loads. It leaves mass, axis, radius and short words alone."""
    if len(word) < 4 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    return word[:-2] if word.endswith(("sses", "shes", "ches", "xes")) else word[:-1]


# Excerpts


@dataclass(frozen=True)
class _Unit:
    """The smallest part that an excerpt keeps whole: a paragraph, list item, table row or code block."""

    start: int  # the first line
    end: int  # the line after the last
    header: int | None = None  # the first line of the table's header, for a row under it


def _units(lines) -> list[_Unit]:
    units, start, number = [], None, 0

    def close(end):
        nonlocal start
        if start is not None:
            units.append(_Unit(start, end))
            start = None

    while number < len(lines):
        line = lines[number]
        if fence := re.match(r"\s*(`{3,}|~{3,})", line):
            close(number)
            end = number + 1
            while end < len(lines) and not lines[end].strip().startswith(fence[1]):
                end += 1
            units.append(_Unit(number, min(end + 1, len(lines))))
            number = end + 1
            continue
        if line.lstrip().startswith("|"):
            close(number)
            end = number
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            if end - number > 2 and re.fullmatch(r"[\s|:-]+", lines[number + 1]):
                units += [_Unit(row, row + 1, number) for row in range(number + 2, end)]
            else:
                units.append(_Unit(number, end))
            number = end
            continue
        if not line.strip():
            close(number)
        elif start is None or re.match(r"\s*(?:[-*+]|\d+[.)])\s", line):
            close(number)
            start = number
        number += 1
    close(number)
    return units


def _name(line: str) -> str:
    """What a unit is about, where its first line says so: bold words, a row's first cell, or words before = or :"""
    line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).strip()
    if line.startswith("|"):
        return line.strip("|").partition("|")[0]
    found = re.match(r"\*\*(.+?)\*\*|([^=:.;]{1,60}?)\s*[=:]", line)
    return (found[1] or found[2]) if found else ""


def _features(words: list[str]) -> Counter:
    """How often each word and each pair of neighbouring words occurs."""
    return Counter(words) + Counter(zip(words, words[1:]))


class _Body:
    """A section's text in units, with what the ranking needs of each and the excerpt that grows around it."""

    def __init__(self, text: str):
        self.lines = text.split("\n")
        self.units = _units(self.lines)
        words = [terms("\n".join(self.lines[unit.start : unit.end])) for unit in self.units]
        self.lengths = [len(item) for item in words]
        self.features = [_features(item) for item in words]
        self.names = [frozenset(terms(_name(self.lines[unit.start]))) for unit in self.units]
        self.windows = [self._window(number) for number in range(len(self.units))]

    def _slice(self, first: int, last: int) -> str:
        """The text of the units first to last, under the header of a table that it starts inside."""
        unit = self.units[first]
        header = [] if unit.header is None else self.lines[unit.header : unit.header + 2]
        return "\n".join([*header, *self.lines[unit.start : self.units[last].end]])

    def _window(self, number: int) -> tuple[int, int]:
        """The units around one unit, added after and before it in turn while the excerpt stays in its limit."""
        first = last = number
        after = before = True
        while after or before:
            after = after and last + 1 < len(self.units) and self._fits(first, last + 1)
            last += after
            before = before and first > 0 and self._fits(first - 1, last)
            first -= before
        return first, last

    def _fits(self, first: int, last: int) -> bool:
        return len(self._slice(first, last)) <= EXCERPT_LIMIT

    def excerpt(self, number: int, wanted: set[str]) -> str:
        """The excerpt around a unit, with CUT where it leaves out text."""
        first, last = self.windows[number]
        text = self._slice(first, last)
        if len(text) > EXCERPT_LIMIT:  # one long unit
            unit = self.units[first]
            text = _sentences("\n".join(self.lines[unit.start : unit.end]), wanted)
        before = [CUT] if first > 0 else []
        after = [CUT] if last + 1 < len(self.units) else []
        return "\n\n".join([*before, text, *after])


def _sentences(text: str, wanted: set[str]) -> str:
    """Whole sentences of a long unit, from the one that holds most of the wanted words outwards."""
    parts = re.split(r"(?<=[.!?;|])\s+|\n", text)
    best = max(
        range(len(parts)),
        key=lambda number: (len(wanted.intersection(terms(parts[number]))), -number),
    )
    first, last = best, best + 1
    after = before = True
    while after or before:
        after = (
            after and last < len(parts) and len(" ".join(parts[first : last + 1])) <= EXCERPT_LIMIT
        )
        last += after
        before = before and first > 0 and len(" ".join(parts[first - 1 : last])) <= EXCERPT_LIMIT
        first -= before
    kept = " ".join(parts[first:last])[:EXCERPT_LIMIT]
    return (f"{CUT} " if first else "") + kept + (f" {CUT}" if last < len(parts) else "")


# Ranking


@dataclass(frozen=True)
class _Match:
    """A section that shares words with a question."""

    section: Section
    body: _Body
    unit: int  # the unit that its excerpt grows around
    score: float
    coverage: float  # the share of the question's word weight that the excerpt, its heading and its title hold


class Corpus:
    """The sections that the tutor may quote, ready to rank."""

    def __init__(self, found, left_out=()):
        self.sections = tuple(found)
        self.left_out = tuple(left_out)

    @classmethod
    def approved(cls, found, approved: dict[str, dict]) -> "Corpus":
        """The sections that match the manifest. The others, and any that the guides have lost, are left out."""
        good = [item for item in found if approved.get(item.id, {}).get("sha256") == item.sha256]
        names = {item.id for item in found} | approved.keys()
        return cls(good, sorted(names - {item.id for item in good}))

    @cached_property
    def bodies(self) -> list[_Body]:
        return [_Body(item.text) for item in self.sections]

    @cached_property
    def heads(self) -> list[Counter]:
        """The words and pairs of each section's heading and guide title, with their weights."""
        heads = []
        for item in self.sections:
            weights = Counter(dict.fromkeys(_features(terms(item.heading)), HEADING_WEIGHT))
            weights.update(dict.fromkeys(_features(terms(item.title)), TITLE_WEIGHT))
            heads.append(weights)
        return heads

    @cached_property
    def frequency(self) -> Counter:
        """In how many sections each word or pair occurs."""
        counts = Counter()
        for body, head in zip(self.bodies, self.heads):
            counts.update(set(head).union(*body.features))
        return counts

    @cached_property
    def mean_length(self) -> float:
        lengths = [
            sum(body.lengths[first : last + 1])
            for body in self.bodies
            for first, last in body.windows
        ]
        return sum(lengths) / len(lengths) if lengths else 1.0

    def weight(self, feature) -> float:
        """BM25's inverse document frequency: the rarer, the heavier, and most for what no section holds."""
        count = self.frequency[feature]
        return math.log(1 + (len(self.sections) - count + 0.5) / (count + 0.5))

    def rank(self, question: str) -> list[_Match]:
        """The sections that share a word with a question, best first and ties by ID.

        A section scores as its best excerpt does, by BM25 over the words and word pairs of the excerpt, of the
        section's heading and of the guide's title.
        """
        words = terms(question)
        if not words:
            return []
        weights = {word: self.weight(word) for word in words}
        total = sum(weights.values())
        pairs = {pair: PAIR_WEIGHT * self.weight(pair) for pair in zip(words, words[1:])}
        asked = weights.keys() if DEFINITION.search(question) else {None}
        found = []
        for section, body, head in zip(self.sections, self.bodies, self.heads):
            heading, options = frozenset(terms(section.heading)), []
            for number, (first, last) in enumerate(body.windows):
                window = slice(first, last + 1)
                length = sum(body.lengths[window]) / self.mean_length
                damping = SATURATION * (1 - LENGTH + LENGTH * length)
                score = held = 0.0
                for feature, weight in (weights | pairs).items():
                    count = head[feature] + sum(unit[feature] for unit in body.features[window])
                    if count:
                        score += weight * count * (SATURATION + 1) / (count + damping)
                        held += weight * (feature in weights)
                names = [heading, *body.names[window]]
                named = max((len(asked) / len(name) for name in names if asked <= name), default=0)
                score += NAME_WEIGHT * total * named
                middle = sum(
                    weight for word, weight in weights.items() if word in body.features[number]
                )
                options.append((round(score, 9), round(middle, 9), -number, held))
            best = max(options, default=(0.0,))[0]
            if best > 0:
                # Of the excerpts that score nearly as well as the best, the one around the best unit
                near = [item for item in options if item[0] >= 0.95 * best]
                _, _, number, held = max(near, key=lambda item: item[1:3])
                found.append(_Match(section, body, -number, best, held / total))
        return sorted(found, key=lambda item: (-item.score, item.section.id))

    def ask(self, question: str) -> Response:
        """The best excerpts for a question; none when the best of them hold too little of it."""
        question = checked(question)
        best = self.rank(question)[:EXCERPTS]
        if max((item.coverage for item in best), default=0) < COVERAGE:
            return Response(question, (), self.left_out)
        wanted = set(terms(question))
        excerpts = [
            Excerpt(
                item.section.id,
                item.section.title,
                item.section.heading,
                item.section.path,
                item.section.sha256,
                item.body.excerpt(item.unit, wanted),
            )
            for item in best
            if item.score >= RELATIVE * best[0].score
        ]
        return Response(question, tuple(excerpts), self.left_out)


def checked(question: str) -> str:
    """The question on one line. Raises TutorError for an empty or oversized one."""
    question = " ".join(str(question).split())
    if not question:
        raise TutorError("Type a question.")
    if len(question) > QUESTION_LIMIT:
        raise TutorError(
            f"The question has {len(question)} characters; the limit is {QUESTION_LIMIT}."
        )
    return question


@cache
def corpus() -> Corpus:
    """Studio's approved guides, read once."""
    return Corpus.approved(guide_sections(), read_manifest())


def ask(question: str) -> Response:
    """Answer a question with excerpts from Studio's guides.

    Raises TutorError for an empty or oversized question, or when the guides or the manifest cannot be read.
    """
    question = checked(question)
    return corpus().ask(question)


# Command line


def response_text(response: Response) -> str:
    """A response as plain text."""
    lines = [f"Question: {response.question}", ""]
    if not response.excerpts:
        lines += ["Studio's guides do not cover this question, as far as the tutor can tell.", ""]
    for number, item in enumerate(response.excerpts, 1):
        lines += [
            f"{number}. {item.title} > {item.heading}",
            f"   {item.path}  [{item.id}]",
            "",
            item.text,
            "",
        ]
    return "\n".join(lines + [f"Note: {text}" for text in response.limitations])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m aerostudio.tutor",
        description="Answer a question with excerpts from Studio's own guides, offline.",
    )
    parser.add_argument("question", nargs="?", help="the question, in quotes")
    parser.add_argument("--json", action="store_true", help="print the response as JSON")
    parser.add_argument(
        "--build-manifest", action="store_true", help="record the guides' sections (developers)"
    )
    parser.add_argument(
        "--check-manifest", action="store_true", help="compare the guides with the manifest"
    )
    args = parser.parse_args(argv)
    if args.question is not None and (args.build_manifest or args.check_manifest):
        parser.error("a question cannot be combined with --build-manifest or --check-manifest")
    try:
        if args.build_manifest:
            if not resources.checkout():
                raise TutorError("The manifest is built in a source checkout of Studio.")
            found = guide_sections()
            target = resources.ROOT / MANIFEST
            target.write_text(manifest_text(found), encoding="utf-8", newline="\n")
            print(f"Wrote {len(found)} sections to {MANIFEST}.")
            return 0
        if args.check_manifest:
            differences = manifest_differences(guide_sections(), read_manifest())
            print("\n".join(differences) or "The manifest matches the guides.")
            return 1 if differences else 0
        if args.question is None:
            parser.error("type a question in quotes")
        response = ask(args.question)
    except TutorError as error:
        print(error, file=sys.stderr)
        return 2
    print(
        json.dumps(response.to_dict(), ensure_ascii=False, indent=2)
        if args.json
        else response_text(response)
    )
    return 0 if response.excerpts else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(
                errors="replace"
            )  # a console that cannot show a character prints "?"
    sys.exit(main())
