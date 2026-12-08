"""Domain engine: Automated Literature Triage & arXiv Digest Engine.

Pure business logic. This module never touches the network, the file system or
the UI. Those live in adapters (arxiv_client.py, sample_data.py, downloader.py)
that are passed in, so every rule here can be unit-tested with fake data.

Requirements from the stakeholder interview (see docs/Interview_Summary.pdf):
  * Search by keywords, arXiv categories and/or title (exact or partial words).
  * Topics are not stored. A search is typed in, used once, and its downloads go
    into one folder per search.
  * Hard limit of 20 (max 30) papers per batch; the user resumes batch by batch.
  * Relevance = simple count of matching words. No AI.
  * All versions of a paper are shown (no version de-duplication).
  * Main feature: paste a reference list and download every paper in it.
  * Sorting is the user's choice, with alphabetical order as the fallback.
"""
from __future__ import annotations

import difflib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Protocol

MAX_BATCH_SIZE = 30      # hard limit: never fetch or download more in one go
DEFAULT_BATCH_SIZE = 20
DEFAULT_THRESHOLD = 0.01 # 1% (0-100 scale): auto-archive 0-match results by default

ARXIV_CATEGORIES: tuple[str, ...] = (
    # Computer Science
    "cs.AI", "cs.AR", "cs.CC", "cs.CE", "cs.CG", "cs.CL", "cs.CR", "cs.CV", "cs.CY", "cs.DB",
    "cs.DC", "cs.DL", "cs.DM", "cs.DS", "cs.ET", "cs.FL", "cs.GL", "cs.GR", "cs.GT", "cs.HC",
    "cs.IR", "cs.IT", "cs.LG", "cs.LO", "cs.MA", "cs.MM", "cs.MS", "cs.NA", "cs.NE", "cs.NI",
    "cs.OH", "cs.OS", "cs.PF", "cs.PL", "cs.RO", "cs.SC", "cs.SD", "cs.SE", "cs.SI", "cs.SY",
    # Electrical Engineering & Systems Science
    "eess.AS", "eess.IV", "eess.SP", "eess.SY",
    # Mathematics
    "math.AC", "math.AG", "math.AP", "math.AT", "math.CA", "math.CO", "math.CT", "math.CV",
    "math.DG", "math.DS", "math.FA", "math.GM", "math.GN", "math.GR", "math.GT", "math.HO",
    "math.IT", "math.KT", "math.LO", "math.MG", "math.MP", "math.NA", "math.NT", "math.OA",
    "math.OC", "math.PR", "math.QA", "math.RA", "math.RT", "math.SG", "math.SP", "math.ST",
    # Statistics & Quantitative Biology / Finance / Economics
    "stat.AP", "stat.CO", "stat.ME", "stat.ML", "stat.OT", "stat.TH",
    "q-bio.BM", "q-bio.CB", "q-bio.GN", "q-bio.MN", "q-bio.NC", "q-bio.OT", "q-bio.PE", "q-bio.QM", "q-bio.SC", "q-bio.TO",
    "q-fin.CP", "q-fin.EC", "q-fin.GN", "q-fin.MF", "q-fin.PM", "q-fin.PR", "q-fin.RM", "q-fin.ST", "q-fin.TR",
    "econ.EM", "econ.GN", "econ.TH",
    # Physics & Astronomy
    "astro-ph", "astro-ph.CO", "astro-ph.EP", "astro-ph.GA", "astro-ph.HE", "astro-ph.IM", "astro-ph.SR",
    "cond-mat", "cond-mat.dis-nn", "cond-mat.mes-hall", "cond-mat.mtrl-sci", "cond-mat.other",
    "cond-mat.quant-gas", "cond-mat.soft", "cond-mat.stat-mech", "cond-mat.str-el", "cond-mat.supr-con",
    "gr-qc", "hep-ex", "hep-lat", "hep-ph", "hep-th", "math-ph",
    "nlin.AO", "nlin.CD", "nlin.CG", "nlin.PS", "nlin.SI",
    "nucl-ex", "nucl-th", "quant-ph",
    "physics.acc-ph", "physics.ao-ph", "physics.app-ph", "physics.atm-clus", "physics.atom-ph",
    "physics.bio-ph", "physics.chem-ph", "physics.class-ph", "physics.comp-ph", "physics.data-an",
    "physics.ed-ph", "physics.flu-dyn", "physics.gen-ph", "physics.geo-ph", "physics.hist-ph",
    "physics.ins-det", "physics.med-ph", "physics.optics", "physics.plasm-ph", "physics.pop-ph",
    "physics.soc-ph", "physics.space-ph",
)
_ARXIV_CATEGORY_SET = set(ARXIV_CATEGORIES)


def is_valid_category(cat: str) -> bool:
    return cat in _ARXIV_CATEGORY_SET

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "by", "for", "from", "in", "is", "of",
    "on", "or", "the", "to", "via", "with", "using", "its", "into", "towards",
}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class DomainError(Exception):
    """Base class for every rule violation."""


class EmptyQueryError(DomainError):
    pass


class InvalidTransitionError(DomainError):
    pass


class DuplicateDownloadError(DomainError):
    pass


class BatchLimitExceededError(DomainError):
    pass


class MetadataNotVerifiedError(DomainError):
    pass


# ---------------------------------------------------------------------------
# Helpers (pure functions)
# ---------------------------------------------------------------------------
def words(text: str) -> list[str]:
    """Lower-case content words, without stopwords or 1-letter tokens."""
    return [w for w in re.findall(r"[a-z0-9]+", text.lower())
            if len(w) > 1 and w not in STOPWORDS]


def slugify(text: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "untitled"


def title_similarity(a: str, b: str) -> float:
    """0.0 - 1.0 similarity of two titles, ignoring case and punctuation."""
    return difflib.SequenceMatcher(None, " ".join(words(a)), " ".join(words(b))).ratio()


def is_exact_title_match(paper_title: str, query_title: str) -> bool:
    """Case- and punctuation-insensitive exact title match."""
    norm = lambda s: re.sub(r"[^\w\s]", "", s.lower()).split()
    return norm(paper_title) == norm(query_title)


# ---------------------------------------------------------------------------
# Value objects
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SearchQuery:
    """What the user types in. Not stored after the session ends."""

    keywords: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    title: str = ""
    exact_title: bool = False

    def __post_init__(self) -> None:
        clean = lambda xs: tuple(x.strip().strip('"') for x in xs if x and x.strip())
        object.__setattr__(self, "keywords", clean(self.keywords))
        object.__setattr__(self, "categories", clean(self.categories))
        object.__setattr__(self, "title", self.title.strip().strip('"'))
        for cat in self.categories:
            if not is_valid_category(cat):
                raise DomainError(f"Unknown arXiv category: '{cat}'.")
        if not (self.keywords or self.categories or self.title):
            raise EmptyQueryError("Enter at least one keyword, category or title.")

    @property
    def scoring_words(self) -> list[str]:
        """Words a paper is scored against (keywords + title words)."""
        result: list[str] = []
        for phrase in (*self.keywords, self.title):
            for w in words(phrase):
                if w not in result:
                    result.append(w)
        return result

    @property
    def label(self) -> str:
        parts = list(self.keywords)
        if self.title:
            parts.append(f'title:"{self.title}"' if self.exact_title else f"title:{self.title}")
        parts += [f"cat:{c}" for c in self.categories]
        return ", ".join(parts)

    @property
    def folder_name(self) -> str:
        """Downloads of this search go into downloads/<folder_name>/."""
        return slugify(" ".join((*self.keywords, self.title, *self.categories)))


@dataclass(frozen=True)
class Reference:
    """One line of a pasted reference list, after parsing."""

    raw: str
    arxiv_id: str | None = None
    title: str | None = None

    @property
    def is_searchable(self) -> bool:
        return bool(self.arxiv_id or self.title)


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------
@dataclass
class ArxivPaper:
    arxiv_id: str                       # e.g. "1706.03762v7" (versions are kept as-is)
    title: str                          # the only field the stakeholder requires
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    published: date | None = None
    categories: list[str] = field(default_factory=list)
    metadata_verified: bool = False

    def __post_init__(self) -> None:
        self.title = " ".join(self.title.split())
        if not self.title:
            raise DomainError("A paper must have a title.")

    @property
    def base_id(self) -> str:
        return re.sub(r"v\d+$", "", self.arxiv_id)

    @property
    def abs_url(self) -> str:
        return f"https://arxiv.org/abs/{self.arxiv_id}"

    @property
    def pdf_url(self) -> str:
        return f"https://arxiv.org/pdf/{self.arxiv_id}"

    @property
    def file_name(self) -> str:
        return f"{self.arxiv_id.replace('/', '_')}_{slugify(self.title, 80)}.pdf"

    def verify_metadata(self) -> None:
        missing = [name for name, ok in (("title", self.title), ("authors", self.authors),
                                         ("date", self.published)) if not ok]
        if missing:
            raise DomainError(f"Metadata is incomplete, missing: {', '.join(missing)}.")
        self.metadata_verified = True


class Status(str, Enum):
    DISCOVERED = "DISCOVERED"   # appeared in a search result
    TRIAGED = "TRIAGED"         # selected by the user for download
    DOWNLOADED = "DOWNLOADED"   # PDF saved in the search folder
    ANNOTATED = "ANNOTATED"     # optional: user wrote reading notes
    ARCHIVED = "ARCHIVED"       # done, or auto-archived for low relevance


ALLOWED_TRANSITIONS: dict[Status, set[Status]] = {
    Status.DISCOVERED: {Status.TRIAGED, Status.ARCHIVED},
    Status.TRIAGED: {Status.DISCOVERED, Status.DOWNLOADED, Status.ARCHIVED},  # can be unselected
    Status.DOWNLOADED: {Status.ANNOTATED, Status.ARCHIVED},
    Status.ANNOTATED: {Status.ARCHIVED},
    Status.ARCHIVED: set(),
}


class RelevanceScorer:
    """Score = matched query words / all query words, in title + abstract.

    A search with categories only has no words to match, so every result scores 1.0.
    """

    def score(self, paper: ArxivPaper, query: SearchQuery | None) -> tuple[float, int, int]:
        wanted = query.scoring_words if query else []
        if not wanted:
            return 1.0, 0, 0
        text = set(words(f"{paper.title} {paper.abstract}"))
        matched = sum(1 for w in wanted if w in text)
        return round(matched / len(wanted), 2), matched, len(wanted)


@dataclass
class ReadingQueueItem:
    """Stateful entity: one paper inside one search session."""

    paper: ArxivPaper
    score: float = 1.0
    matched_words: int = 0
    total_words: int = 0
    status: Status = Status.DISCOVERED
    file_path: str | None = None
    notes: str = ""
    auto_archived: bool = False
    archived_from: Status | None = None
    batch_index: int = 0

    def _move_to(self, new: Status) -> None:
        if new not in ALLOWED_TRANSITIONS[self.status]:
            raise InvalidTransitionError(f"Cannot move from {self.status.value} to {new.value}.")
        self.status = new

    @property
    def is_selected(self) -> bool:
        return self.status == Status.TRIAGED

    def triage(self) -> None:
        self._move_to(Status.TRIAGED)

    def untriage(self) -> None:
        self._move_to(Status.DISCOVERED)

    def mark_downloaded(self, file_path: str) -> None:
        if self.status in (Status.DOWNLOADED, Status.ANNOTATED) or self.file_path:
            raise DuplicateDownloadError(f"'{self.paper.title}' is already downloaded.")
        if Status.DOWNLOADED not in ALLOWED_TRANSITIONS[self.status]:
            raise InvalidTransitionError(
                f"Select (triage) the paper before downloading it (status: {self.status.value}).")
        self.status = Status.DOWNLOADED
        self.file_path = file_path

    def annotate(self, notes: str) -> None:
        if not notes.strip():
            raise DomainError("Notes cannot be empty.")
        self._move_to(Status.ANNOTATED)
        self.notes = notes.strip()

    def archive(self, auto: bool = False) -> None:
        prev = self.status
        self._move_to(Status.ARCHIVED)
        self.archived_from = prev
        self.auto_archived = auto

    def restore(self) -> None:
        if self.status != Status.ARCHIVED:
            raise InvalidTransitionError("Only archived papers can be restored.")
        self.status = self.archived_from or Status.DISCOVERED
        self.archived_from = None
        self.auto_archived = False


SORT_KEYS = {
    "relevance": lambda i: (i.batch_index, -i.score, i.paper.title.lower()),
    "title": lambda i: i.paper.title.lower(),
    "newest": lambda i: (-(i.paper.published or date.min).toordinal(), i.paper.title.lower()),
    "status": lambda i: (list(Status).index(i.status), i.paper.title.lower()),
}


@dataclass
class SearchSession:
    """One search (or one imported reference list) and the papers it produced."""

    query: SearchQuery | None
    folder_name: str
    batch_size: int = DEFAULT_BATCH_SIZE
    threshold: float = DEFAULT_THRESHOLD
    next_offset: int = 0
    exhausted: bool = False
    _items: dict[str, ReadingQueueItem] = field(default_factory=dict)  # by arxiv_id
    _batch_count: int = 0

    def __post_init__(self) -> None:
        if not 1 <= self.batch_size <= MAX_BATCH_SIZE:
            raise BatchLimitExceededError(f"Batch size must be between 1 and {MAX_BATCH_SIZE}.")

    @property
    def label(self) -> str:
        return self.query.label if self.query else "Imported references"

    @property
    def items(self) -> list[ReadingQueueItem]:
        return list(self._items.values())

    def get(self, arxiv_id: str) -> ReadingQueueItem:
        return self._items[arxiv_id]

    def add_batch(self, papers: list[ArxivPaper], scorer: RelevanceScorer) -> int:
        """Add one batch. Invariants: a batch never exceeds the batch size, the
        same arXiv ID is listed once per session, and papers scoring below the
        threshold are auto-archived. Returns the number of new items."""
        if len(papers) > self.batch_size:
            raise BatchLimitExceededError(
                f"A batch may contain at most {self.batch_size} papers (got {len(papers)}).")
        added = 0
        batch_idx = self._batch_count
        self._batch_count += 1
        for paper in papers:
            if paper.arxiv_id in self._items:
                continue
            score, matched, total = scorer.score(paper, self.query)
            item = ReadingQueueItem(paper, score, matched, total, batch_index=batch_idx)
            if total > 0 and score < self.threshold:
                item.archive(auto=True)
            self._items[paper.arxiv_id] = item
            added += 1
        self.next_offset += self.batch_size
        if len(papers) < self.batch_size:
            self.exhausted = True
        return added

    def visible(self, sort_by: str = "title", include_archived: bool = False) -> list[ReadingQueueItem]:
        items = [i for i in self.items if include_archived or i.status != Status.ARCHIVED]
        return sorted(items, key=SORT_KEYS.get(sort_by, SORT_KEYS["title"]))

    def selected(self) -> list[ReadingQueueItem]:
        return [i for i in self.items if i.is_selected]

    def board(self) -> dict[Status, list[ReadingQueueItem]]:
        result: dict[Status, list[ReadingQueueItem]] = {s: [] for s in Status}
        for item in self.visible("title", include_archived=True):
            result[item.status].append(item)
        return result


# ---------------------------------------------------------------------------
# Reference-list parsing (the stakeholder's main feature)
# ---------------------------------------------------------------------------
_ARXIV_ID = re.compile(
    r"(?:arxiv[:\s]*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
    re.IGNORECASE)
_BARE_NEW_ID = re.compile(r"\b(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5}(?:v\d+)?)\b")
_BARE_LEGACY_ID = re.compile(
    r"(?<![./\w-])((?:astro-ph|cond-mat|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|"
    r"math-ph|nlin|nucl-ex|nucl-th|physics|quant-ph|math|cs|q-bio|q-fin|stat)"
    r"(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)\b",
    re.IGNORECASE)
_QUOTED = re.compile(r"[\"“”'‘’]{1,2}(.{10,300}?)[,.]?[\"“”'‘’]{1,2}")
_APA_TITLE = re.compile(r"\((?:19|20)\d{2}[a-z]?\)\.?\s+(.+?)(?:\.\s|\?\s|$)")
_NUMBERED = re.compile(r"^\s*(?:\[\d+\]|\d+[.)])\s+")


def split_references(text: str) -> list[str]:
    """Split a pasted block into single references.

    Numbered lists ("[1] ...", "1. ...") may wrap across lines; otherwise one
    reference per non-empty line."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if any(_NUMBERED.match(ln) for ln in lines):
        refs: list[str] = []
        for ln in lines:
            if _NUMBERED.match(ln) or not refs:
                refs.append(_NUMBERED.sub("", ln))
            else:
                refs[-1] += " " + ln
        return refs
    return lines


def parse_reference(raw: str) -> Reference:
    raw = " ".join(raw.split())
    match = _ARXIV_ID.search(raw) or _BARE_NEW_ID.search(raw) or _BARE_LEGACY_ID.search(raw)
    arxiv_id = match.group(1) if match else None

    title = None
    quoted = _QUOTED.search(raw)
    apa = _APA_TITLE.search(raw)
    if quoted:                                  # IEEE: A. Author, "Title," in ...
        title = quoted.group(1)
    elif apa:                                   # APA: Author, A. (2017). Title. Venue.
        title = apa.group(1)
    else:                                       # fallback: longest sentence-like chunk (only if line looks like a citation)
        has_citation_cue = bool(re.search(r"\b(?:19|20)\d{2}\b|et\s+al\.?|doi|vol\.|pp\.|proc\.|conf\.|journal", raw, re.I))
        chunks = [c.strip() for c in re.split(r"\.\s+", raw) if c.strip()]
        if has_citation_cue or len(chunks) >= 2:
            chunks = [c for c in chunks if not re.search(r"arxiv|doi|http|\b(19|20)\d{2}\b", c, re.I)]
            if chunks:
                title = max(chunks, key=lambda c: len(words(c)))
    if title:
        title = title.strip(" ,.;:")
        if len(words(title)) < 2:
            title = None
    return Reference(raw=raw, arxiv_id=arxiv_id, title=title)


def parse_references(text: str) -> list[Reference]:
    return [parse_reference(r) for r in split_references(text)]


# ---------------------------------------------------------------------------
# Ports (implemented by adapters)
# ---------------------------------------------------------------------------
class PaperSource(Protocol):
    def search(self, query: SearchQuery, start: int, max_results: int) -> list[ArxivPaper]: ...
    def get_by_ids(self, ids: list[str]) -> list[ArxivPaper]: ...
    def find_by_title(self, title: str) -> ArxivPaper | None: ...


class Downloader(Protocol):
    def exists(self, folder: str, paper: ArxivPaper) -> bool: ...
    def download(self, folder: str, paper: ArxivPaper) -> str: ...


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------
CITATION_STYLES: tuple[str, ...] = (
    "IEEE",
    "Vancouver",
    "ACM",
    "Springer LNCS",
    "Elsevier (numeric)",
    "APA 7th",
    "Harvard",
    "Chicago (author-date)",
    "Chicago (notes-bibliography)",
    "MLA",
    "LaTeX (BibTeX)",
)


def _split_name(name: str) -> tuple[list[str], str]:
    parts = name.strip().split()
    if not parts:
        return [], ""
    return parts[:-1], parts[-1]


def _initials(given: list[str], dotted: bool = True, spaced: bool = True) -> str:
    if not given:
        return ""
    sep = " " if spaced else ""
    suffix = "." if dotted else ""
    return sep.join(f"{p[0].upper()}{suffix}" for p in given)


def _join_authors(formatted: list[str], conj: str = "and", oxford: bool = True) -> str:
    if not formatted:
        return ""
    if len(formatted) == 1:
        return formatted[0]
    if len(formatted) == 2:
        return f"{formatted[0]} {conj} {formatted[1]}"
    comma = "," if oxford else ""
    return f"{', '.join(formatted[:-1])}{comma} {conj} {formatted[-1]}"


class BibtexExporter:
    def export(self, paper: ArxivPaper, style: str = "LaTeX (BibTeX)", index: int = 1) -> str:
        if not paper.metadata_verified:
            raise MetadataNotVerifiedError("Verify the metadata before exporting BibTeX.")
        if style not in CITATION_STYLES:
            raise DomainError(f"Unsupported citation style: {style}")
        if style == "LaTeX (BibTeX)":
            last = re.sub(r"\W", "", paper.authors[0].split()[-1].lower())
            key = f"{last}{paper.published.year}_{paper.base_id.replace('.', '').replace('/', '')}"
            return (
                f"@misc{{{key},\n"
                f"  title         = {{{paper.title}}},\n"
                f"  author        = {{{' and '.join(paper.authors)}}},\n"
                f"  year          = {{{paper.published.year}}},\n"
                f"  eprint        = {{{paper.base_id}}},\n"
                f"  archivePrefix = {{arXiv}},\n"
                + (f"  primaryClass  = {{{paper.categories[0]}}},\n" if paper.categories else "")
                + f"  url           = {{{paper.abs_url}}}\n"
                f"}}"
            )

        year = paper.published.year
        title = paper.title.rstrip(".")
        url = paper.abs_url
        arxiv_id = paper.base_id
        split = [_split_name(a) for a in paper.authors]

        def first_last_init(g: list[str], l: str) -> str:
            ini = _initials(g, dotted=True, spaced=True)
            return f"{ini} {l}".strip()

        def last_first_init(g: list[str], l: str, comma: bool = True, dotted: bool = True, spaced: bool = True) -> str:
            ini = _initials(g, dotted=dotted, spaced=spaced)
            if not ini:
                return l
            return f"{l}, {ini}" if comma else f"{l} {ini}"

        def last_first_full(g: list[str], l: str) -> str:
            full = " ".join(g)
            return f"{l}, {full}" if full else l

        if style == "IEEE":
            names = [first_last_init(g, l) for g, l in split[:6]]
            auth = f"{names[0]} et al." if len(split) > 6 else _join_authors(names, "and", oxford=True)
            return f'[{index}] {auth}, "{title}," arXiv preprint arXiv:{arxiv_id}, {year}.'

        if style == "Vancouver":
            names = [last_first_init(g, l, comma=False, dotted=False, spaced=False) for g, l in split[:6]]
            auth = ", ".join(names) + (", et al." if len(split) > 6 else ".")
            return f"{index}. {auth} {title}. arXiv:{arxiv_id} [Preprint]. {year}. Available from: {url}"

        if style == "ACM":
            auth = _join_authors(paper.authors, "and", oxford=True)
            return f"[{index}] {auth}. {year}. {title}. arXiv preprint arXiv:{arxiv_id} ({year}). {url}"

        if style == "Springer LNCS":
            names = [last_first_init(g, l, comma=True, dotted=True, spaced=False) for g, l in split]
            auth = ", ".join(names)
            return f"{index}. {auth}: {title}. arXiv preprint arXiv:{arxiv_id} ({year})"

        if style == "Elsevier (numeric)":
            names = [first_last_init(g, l) for g, l in split]
            auth = ", ".join(names)
            return f"[{index}] {auth}, {title}, arXiv preprint arXiv:{arxiv_id} ({year}). {url}"

        if style == "APA 7th":
            names = [last_first_init(g, l) for g, l in split[:20]]
            auth = _join_authors(names, "&", oxford=True)
            return f"{auth} ({year}). {title}. arXiv. {url}"

        if style == "Harvard":
            names = [last_first_init(g, l) for g, l in split]
            auth = _join_authors(names, "and", oxford=False)
            return f"{auth} ({year}) '{title}', arXiv preprint arXiv:{arxiv_id}. Available at: {url}."

        if style in ("Chicago (author-date)", "Chicago (notes-bibliography)"):
            first = last_first_full(*split[0])
            rest = [" ".join(a.split()) for a in paper.authors[1:]]
            auth = _join_authors([first, *rest], "and", oxford=True)
            if style == "Chicago (author-date)":
                return f'{auth}. {year}. "{title}." arXiv preprint arXiv:{arxiv_id}. {url}.'
            return f'{auth}. "{title}." arXiv preprint arXiv:{arxiv_id} ({year}). {url}.'

        # MLA
        first = last_first_full(*split[0])
        if len(split) == 1:
            auth = first
        elif len(split) == 2:
            auth = f"{first}, and {' '.join(paper.authors[1].split())}"
        else:
            auth = f"{first}, et al."
        return f'{auth}. "{title}." arXiv, {year}, {url}.'


@dataclass
class DownloadReport:
    downloaded: list[ReadingQueueItem] = field(default_factory=list)
    skipped: list[tuple[ReadingQueueItem, str]] = field(default_factory=list)
    failed: list[tuple[ReadingQueueItem, str]] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{len(self.downloaded)} downloaded, {len(self.skipped)} skipped, "
                f"{len(self.failed)} failed")


@dataclass
class ReferenceImport:
    """A pasted reference list, resolved against arXiv batch by batch."""

    references: list[Reference]
    session: SearchSession
    resolved: int = 0
    found: list[tuple[Reference, ArxivPaper]] = field(default_factory=list)
    not_found: list[Reference] = field(default_factory=list)
    unparseable: list[Reference] = field(default_factory=list)

    @property
    def remaining(self) -> int:
        return len(self.references) - self.resolved


class DigestEngine:
    """Facade: the single entry point the UI talks to."""

    def __init__(self, source: PaperSource, downloader: Downloader,
                 scorer: RelevanceScorer | None = None,
                 exporter: BibtexExporter | None = None) -> None:
        self.source = source
        self.downloader = downloader
        self.scorer = scorer or RelevanceScorer()
        self.exporter = exporter or BibtexExporter()

    # ---- searching -------------------------------------------------------
    def start_search(self, query: SearchQuery, batch_size: int = DEFAULT_BATCH_SIZE,
                     threshold: float = DEFAULT_THRESHOLD) -> SearchSession:
        session = SearchSession(query, query.folder_name, batch_size, threshold)
        self.load_next_batch(session)
        return session

    def load_next_batch(self, session: SearchSession) -> int:
        if session.query is None:
            raise DomainError("Reference imports are resolved with resolve_next_batch().")
        if session.exhausted:
            raise DomainError("No more results for this search.")
        papers = self.source.search(session.query, session.next_offset, session.batch_size)
        return session.add_batch(papers[:session.batch_size], self.scorer)

    # ---- reference list --------------------------------------------------
    def start_reference_import(self, text: str,
                               batch_size: int = DEFAULT_BATCH_SIZE,
                               topic: str = "") -> ReferenceImport:
        refs = parse_references(text)
        if not refs:
            raise EmptyQueryError("Paste at least one reference.")
        folder = slugify(topic) if topic.strip() else "references"
        session = SearchSession(None, folder, batch_size)
        job = ReferenceImport(refs, session)
        self.resolve_next_batch(job)
        return job

    def resolve_next_batch(self, job: ReferenceImport) -> int:
        """Look up the next batch of references. Found papers are selected
        (TRIAGED) automatically, because the user's intent is to download them."""
        if job.remaining == 0:
            raise DomainError("All references have been processed.")
        batch = job.references[job.resolved:job.resolved + job.session.batch_size]
        fetched = self.source.get_by_ids([r.arxiv_id for r in batch if r.arxiv_id])
        by_exact = {p.arxiv_id.lower(): p for p in fetched}
        by_base = {p.base_id.lower(): p for p in fetched}
        papers: list[ArxivPaper] = []
        for ref in batch:
            if not ref.is_searchable:
                job.unparseable.append(ref)
                continue
            paper = None
            if ref.arxiv_id:
                key = ref.arxiv_id.lower()
                paper = by_exact.get(key) or by_base.get(re.sub(r"v\d+$", "", key))
            if paper is None and ref.title:
                candidate = self.source.find_by_title(ref.title)
                if candidate and title_similarity(candidate.title, ref.title) >= 0.8:
                    paper = candidate
            if paper:
                job.found.append((ref, paper))
                papers.append(paper)
            else:
                job.not_found.append(ref)
        job.resolved += len(batch)
        added = job.session.add_batch(papers, self.scorer)
        for item in job.session.items:
            if item.status == Status.DISCOVERED:
                item.triage()
        job.session.exhausted = job.remaining == 0
        return added

    # ---- downloading -----------------------------------------------------
    def download_selected(self, session: SearchSession) -> DownloadReport:
        selected = session.selected()
        if not selected:
            raise DomainError("Select at least one paper to download.")
        if len(selected) > session.batch_size:
            raise BatchLimitExceededError(
                f"You can download at most {session.batch_size} papers at a time "
                f"({len(selected)} selected).")
        report = DownloadReport()
        for item in selected:
            if self.downloader.exists(session.folder_name, item.paper):
                path = f"{session.folder_name}/{item.paper.file_name}"
                item.mark_downloaded(path)          # already on disk: record it, don't re-fetch
                report.skipped.append((item, "already on disk"))
                continue
            try:
                path = self.downloader.download(session.folder_name, item.paper)
            except Exception as e:                  # network / disk problem
                report.failed.append((item, str(e)))
                continue
            item.mark_downloaded(path)
            report.downloaded.append(item)
        return report

    # ---- citation --------------------------------------------------------
    def export_bibtex(self, items: Iterable[ReadingQueueItem], style: str = "LaTeX (BibTeX)") -> str:
        return "\n\n".join(
            self.exporter.export(item.paper, style=style, index=idx)
            for idx, item in enumerate(items, start=1)
        )
