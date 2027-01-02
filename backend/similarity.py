"""Find code that two or more repositories have in common.

Every file is turned into a list of tokens. Names, numbers and strings are
replaced by placeholders, and comments, spacing and imports are left out, so a
copy is still found after renaming. Runs of tokens that two repositories share
are then joined into matches, even if a few tokens between them were changed.

The comparison can't tell who copied from whom.
"""

from __future__ import annotations

import io
import keyword
import re
import tokenize as python_tokenize
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterator, Literal, Optional, Sequence

from backend.js_parser import tokenize as tokenize_script

MatchKind = Literal["exact", "renamed", "edited"]

DEFAULT_MIN_TOKENS = 50
# Shared runs of this many tokens are looked up first.
SEED_TOKENS = 15
# Two runs are one match if at most this many tokens between them differ.
MAX_GAP_TOKENS = 15
# Longer lists of places belong to repeated patterns such as tables of numbers.
MAX_PLACES_PER_SEED = 50
# Matches with fewer different tokens are data or boilerplate, such as `{"a": 1, "b": 2}`.
MIN_DIFFERENT_TOKENS = 10
# Share of names that must be replaced in the same way everywhere.
MIN_NAME_CONSISTENCY = 0.75
MAX_MATCHES = 200

_NAME, _NUMBER, _STRING = "<name>", "<number>", "<string>"

LANGUAGES_BY_EXTENSION = {
    "py": "python", "pyi": "python",
    "js": "javascript", "jsx": "javascript", "mjs": "javascript", "cjs": "javascript",
    "ts": "typescript", "tsx": "typescript", "mts": "typescript", "cts": "typescript",
    "java": "java", "kt": "kotlin", "cs": "csharp", "go": "go", "rs": "rust",
    "c": "cpp", "h": "cpp", "cc": "cpp", "cpp": "cpp", "cxx": "cpp", "hpp": "cpp",
}
# Files of one family are compared with each other.
_FAMILIES = {"typescript": "javascript"}


@dataclass(frozen=True)
class CodeToken:
    """One token. ``shape`` is equal for all names, all numbers and all strings."""

    shape: str
    text: str
    line: int
    end_line: int


# Reading files


def _python_tokens(code: str) -> list[CodeToken]:
    tokens: list[CodeToken] = []
    starts_line, in_import, fstring_depth = True, False, 0
    skipped = {python_tokenize.COMMENT, python_tokenize.NL, python_tokenize.INDENT, python_tokenize.DEDENT,
               python_tokenize.ENCODING, python_tokenize.ENDMARKER}
    # Python 3.12 splits f-strings into parts, older versions don't.
    fstring_start = getattr(python_tokenize, "FSTRING_START", None)
    fstring_end = getattr(python_tokenize, "FSTRING_END", None)
    fstring = (0, 0)
    lines = code.splitlines(keepends=True)
    for token in python_tokenize.generate_tokens(io.StringIO(code).readline):
        if fstring_start is not None and token.type == fstring_start:
            if not fstring_depth:
                fstring = token.start
            fstring_depth += 1
            continue
        if fstring_depth:
            if token.type != fstring_end:
                continue
            fstring_depth -= 1
            if fstring_depth:
                continue
            first, last = fstring[0], token.end[0]
            text = "".join(lines[first - 1:last])[fstring[1]:] if first != last else lines[first - 1][fstring[1]:token.end[1]]
            tokens.append(CodeToken(_STRING, text, first, last))
            starts_line = False
            continue
        if token.type in skipped:
            continue
        if token.type == python_tokenize.NEWLINE:
            starts_line, in_import = True, False
            continue
        if starts_line and token.string in {"import", "from"}:
            in_import = True
        starts_line = False
        if in_import:
            continue
        shape = token.string
        if token.type == python_tokenize.STRING:
            shape = _STRING
        elif token.type == python_tokenize.NUMBER:
            shape = _NUMBER
        elif token.type == python_tokenize.NAME and not keyword.iskeyword(token.string):
            shape = _NAME
        tokens.append(CodeToken(shape, token.string, token.start[0], token.end[0]))
    return tokens


def _script_tokens(code: str) -> list[CodeToken]:
    shapes = {"identifier": _NAME, "number": _NUMBER, "string": _STRING, "template": _STRING, "regex": _STRING}
    found = [token for token in tokenize_script(code) if token.kind != "comment"]
    tokens: list[CodeToken] = []
    in_import = False
    for position, token in enumerate(found):
        if token.kind == "keyword" and token.value == "import":
            following = found[position + 1].value if position + 1 < len(found) else ""
            in_import = following not in {"(", "."}
        if in_import:
            # An import ends with the name of the module.
            in_import = token.kind != "string"
            continue
        if token.value == ";" and token.kind == "punctuator":
            continue  # Optional in most places.
        text = token.value.strip("'\"") if token.kind == "string" else token.value
        end_line = token.line + token.value.count("\n")
        tokens.append(CodeToken(shapes.get(token.kind, token.value), text, token.line, end_line))
    return tokens


_OTHER_TOKEN = re.compile(
    r"""
    (?P<skip>//[^\n]*|/\*.*?(?:\*/|\Z)|\s+|^[ \t]*(?:\#[ \t]*include|import|package|using|use)\b[^\n{(=]*$)
    |(?P<string>\"\"\".*?(?:\"\"\"|\Z)|"(?:\\.|[^"\\\n])*"?|`[^`]*`?|'(?:\\[^\n']{1,8}|\\'|[^'\\\n])')
    |(?P<number>\d[\w.]*)
    |(?P<name>[^\W\d]\w*)
    |(?P<sign>[-+*/%&|^=!<>]=|&&|\|\||->|=>|::|<<|>>|\+\+|--|.)
    """,
    re.VERBOSE | re.DOTALL | re.MULTILINE,
)
_OTHER_KEYWORDS = frozenset(
    """
    abstract as async await bool boolean break byte case catch chan char class const continue crate data def default
    defer delete do double else enum extends extern false final finally float fn for foreach func fun go goto if impl
    implements in int interface internal is let long loop map match mod mut namespace new nil null object operator
    override package private protected pub public range return sealed select short signed sizeof static string struct
    super switch synchronized template this throw throws trait true try type typedef typename union unsafe unsigned
    val var virtual void volatile when where while yield
    """.split()
)


def _other_tokens(code: str) -> list[CodeToken]:
    tokens: list[CodeToken] = []
    line = 1
    for match in _OTHER_TOKEN.finditer(code):
        text, kind = match.group(), match.lastgroup
        end_line = line + text.count("\n")
        if kind != "skip":
            shape = text
            if kind == "string":
                shape = _STRING
            elif kind == "number":
                shape = _NUMBER
            elif kind == "name" and text not in _OTHER_KEYWORDS:
                shape = _NAME
            tokens.append(CodeToken(shape, text, line, end_line))
        line = end_line
    return tokens


def language_of(path: str) -> Optional[str]:
    name = path.rpartition("/")[2]
    return LANGUAGES_BY_EXTENSION.get(name.rpartition(".")[2].lower()) if "." in name else None


def read_tokens(code: str, language: str) -> list[CodeToken]:
    """Turn code into tokens. Raises ``ValueError`` if Python code can't be read."""
    if language == "python":
        try:
            return _python_tokens(code)
        except (python_tokenize.TokenError, SyntaxError) as exc:
            raise ValueError("The Python code can't be read.") from exc
    if language in {"javascript", "typescript"}:
        return _script_tokens(code)
    return _other_tokens(code)


# Comparing files


@dataclass(frozen=True)
class SourceFile:
    repository: str
    path: str
    content: str


@dataclass(frozen=True)
class Place:
    repository: str
    path: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class Match:
    """A part that two repositories have in common."""

    left: Place
    right: Place
    kind: MatchKind
    similarity: float
    tokens: int


@dataclass(frozen=True)
class RepositoryPair:
    """How much of the code of each repository is also in the other one, from 0 to 1."""

    left: str
    right: str
    left_share: float
    right_share: float
    matches: int


@dataclass(frozen=True)
class SkippedFile:
    repository: str
    path: str
    reason: str


@dataclass(frozen=True)
class SimilarityReport:
    matches: tuple[Match, ...]
    repositories: tuple[RepositoryPair, ...]
    skipped: tuple[SkippedFile, ...]
    total_matches: int


@dataclass(frozen=True)
class _File:
    source: SourceFile
    family: str
    tokens: list[CodeToken]
    shapes: list[str]


# Start in the left file, start in the right file, number of tokens.
_Run = tuple[int, int, int]


def _shared_runs(files: Sequence[_File]) -> dict[tuple[int, int], list[_Run]]:
    """Find the longest runs of equal tokens between files of different repositories."""
    places: defaultdict[tuple[str, int], list[tuple[int, int]]] = defaultdict(list)
    seeds: list[list[tuple[str, int]]] = []
    for number, file in enumerate(files):
        keys = [
            (file.family, hash(tuple(file.shapes[start:start + SEED_TOKENS])))
            for start in range(len(file.shapes) - SEED_TOKENS + 1)
        ]
        seeds.append(keys)
        for start, key in enumerate(keys):
            places[key].append((number, start))

    runs: defaultdict[tuple[int, int], list[_Run]] = defaultdict(list)
    for number, file in enumerate(files):
        # How far each pair of files was compared already, for every distance between the two starts.
        done: dict[tuple[int, int], int] = {}
        for start, key in enumerate(seeds[number]):
            others = places[key]
            if len(others) > MAX_PLACES_PER_SEED:
                continue
            for other, other_start in others:
                if other <= number or files[other].source.repository == file.source.repository:
                    continue
                diagonal = (other, other_start - start)
                if done.get(diagonal, -1) >= start:
                    continue
                left, right = file.shapes, files[other].shapes
                # A seed that was skipped as too common can come before this one.
                first, other_first = start, other_start
                floor = done.get(diagonal, -1)
                while first - 1 > floor and other_first > 0 and left[first - 1] == right[other_first - 1]:
                    first, other_first = first - 1, other_first - 1
                last, other_last = start, other_start
                while last < len(left) and other_last < len(right) and left[last] == right[other_last]:
                    last, other_last = last + 1, other_last + 1
                done[diagonal] = max(last - 1, start)
                if last - first >= SEED_TOKENS:
                    runs[(number, other)].append((first, other_first, last - first))
    return runs


def _without_overlaps(runs: list[_Run], left_size: int, right_size: int) -> list[_Run]:
    """Use every token at most once. Longer runs go first."""
    left_used, right_used = bytearray(left_size), bytearray(right_size)
    kept: list[_Run] = []
    for left, right, length in sorted(runs, key=lambda run: (-run[2], run[0], run[1])):
        while length and (left_used[left] or right_used[right]):
            left, right, length = left + 1, right + 1, length - 1
        while length and (left_used[left + length - 1] or right_used[right + length - 1]):
            length -= 1
        if length < SEED_TOKENS:
            continue
        left_used[left:left + length] = b"\x01" * length
        right_used[right:right + length] = b"\x01" * length
        kept.append((left, right, length))
    return sorted(kept)


def _join_runs(runs: list[_Run]) -> Iterator[list[_Run]]:
    """Group runs that follow each other in both files with only a small change between them."""
    group: list[_Run] = []
    for run in runs:
        if group:
            left, right, length = group[-1]
            left_gap, right_gap = run[0] - left - length, run[1] - right - length
            if not (0 <= left_gap <= MAX_GAP_TOKENS and 0 <= right_gap <= MAX_GAP_TOKENS):
                yield group
                group = []
        group.append(run)
    if group:
        yield group


def _name_consistency(pairs: list[tuple[str, str]]) -> float:
    """Share of names that always became the same other name, as in a real copy."""
    if not pairs:
        return 1.0

    def share(items: Sequence[tuple[str, str]]) -> float:
        counts: defaultdict[str, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))
        for first, second in items:
            counts[first][second] += 1
        return sum(max(found.values()) for found in counts.values()) / len(items)

    return min(share(pairs), share([(second, first) for first, second in pairs]))


def _rounded(part: int, whole: int) -> float:
    """Round down, so that only complete copies get 1.0."""
    return part * 100 // whole / 100 if whole else 0.0


def _to_match(left: _File, right: _File, group: list[_Run], min_tokens: int) -> Optional[Match]:
    count = sum(length for _, _, length in group)
    if count < min_tokens:
        return None
    pairs = [
        (left.tokens[start + step], right.tokens[other + step])
        for start, other, length in group
        for step in range(length)
    ]
    if len({first.shape for first, _ in pairs}) < MIN_DIFFERENT_TOKENS:
        return None
    if _name_consistency([(a.text, b.text) for a, b in pairs if a.shape == _NAME]) < MIN_NAME_CONSISTENCY:
        return None

    (left_start, right_start, _), (left_end, right_end, length) = group[0], group[-1]
    left_end, right_end = left_end + length, right_end + length
    span = max(left_end - left_start, right_end - right_start)
    kind: MatchKind = "exact"
    if span > count:
        kind = "edited"
    elif any(first.text != second.text for first, second in pairs):
        kind = "renamed"

    def place(file: _File, start: int, end: int) -> Place:
        return Place(file.source.repository, file.source.path, file.tokens[start].line, file.tokens[end - 1].end_line)

    return Match(
        place(left, left_start, left_end), place(right, right_start, right_end), kind, _rounded(count, span), count
    )


def compare_repositories(
    sources: Sequence[SourceFile], min_tokens: int = DEFAULT_MIN_TOKENS
) -> SimilarityReport:
    """Compare the files of different repositories with each other."""
    names = list(dict.fromkeys(source.repository for source in sources))
    files: list[_File] = []
    skipped: list[SkippedFile] = []
    for source in sorted(sources, key=lambda item: names.index(item.repository)):
        language = language_of(source.path)
        if language is None:
            skipped.append(SkippedFile(source.repository, source.path, "This type of file isn't supported."))
            continue
        try:
            tokens = read_tokens(source.content, language)
        except ValueError as exc:
            skipped.append(SkippedFile(source.repository, source.path, str(exc)))
            continue
        files.append(_File(source, _FAMILIES.get(language, language), tokens, [token.shape for token in tokens]))

    sizes: defaultdict[str, int] = defaultdict(int)
    for file in files:
        sizes[file.source.repository] += len(file.tokens)

    matches: list[Match] = []
    # Tokens of a file that are also in another repository.
    shared: defaultdict[tuple[str, str], defaultdict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for (number, other), runs in _shared_runs(files).items():
        left, right = files[number], files[other]
        for group in _join_runs(_without_overlaps(runs, len(left.tokens), len(right.tokens))):
            match = _to_match(left, right, group, min_tokens)
            if match is None:
                continue
            matches.append(match)
            names_of_pair = (left.source.repository, right.source.repository)
            for start, other_start, length in group:
                shared[names_of_pair][number].update(range(start, start + length))
                shared[names_of_pair[::-1]][other].update(range(other_start, other_start + length))

    def share(first: str, second: str) -> float:
        found = sum(len(tokens) for tokens in shared[(first, second)].values())
        return _rounded(found, sizes[first])

    pairs = []
    for position, first in enumerate(names):
        for second in names[position + 1:]:
            count = sum(item.left.repository == first and item.right.repository == second for item in matches)
            pairs.append(RepositoryPair(first, second, share(first, second), share(second, first), count))

    matches.sort(key=lambda item: (-item.tokens, -item.similarity, item.left.repository, item.left.path,
                                   item.left.start_line, item.right.repository, item.right.path, item.right.start_line))
    return SimilarityReport(tuple(matches[:MAX_MATCHES]), tuple(pairs), tuple(skipped), len(matches))
