"""Unit tests for the domain engine. They use fake adapters, so no internet is needed."""
from datetime import date

import pytest

from arxiv_client import build_query
from domain import (CITATION_STYLES, DEFAULT_THRESHOLD, MAX_BATCH_SIZE, ArxivPaper,
                    BatchLimitExceededError, DigestEngine, DomainError,
                    DuplicateDownloadError, EmptyQueryError,
                    InvalidTransitionError, MetadataNotVerifiedError,
                    ReadingQueueItem, RelevanceScorer, SearchQuery,
                    SearchSession, Status, is_exact_title_match,
                    parse_reference, parse_references)
from sample_data import SAMPLE_REFERENCES, OfflineSource


# ---------------------------------------------------------------- fakes
def paper(n: int, title: str | None = None, abstract: str = "") -> ArxivPaper:
    return ArxivPaper(f"2401.{n:05d}v1", title or f"Edge AI paper number {n}",
                      ["Budi Santoso"], abstract, date(2024, 1, 5), ["cs.AI"])


class FakeSource:
    def __init__(self, total: int = 45):
        self.papers = [paper(n) for n in range(total)]
        self.calls: list[tuple[int, int]] = []

    def search(self, query, start, max_results):
        self.calls.append((start, max_results))
        return self.papers[start:start + max_results]

    def get_by_ids(self, ids):
        return OfflineSource().get_by_ids(ids)

    def find_by_title(self, title):
        return OfflineSource().find_by_title(title)


class FakeDownloader:
    def __init__(self, on_disk=(), fail=()):
        self.on_disk, self.fail, self.saved = set(on_disk), set(fail), []

    def exists(self, folder, p):
        return p.arxiv_id in self.on_disk

    def download(self, folder, p):
        if p.arxiv_id in self.fail:
            raise OSError("network down")
        self.on_disk.add(p.arxiv_id)
        self.saved.append((folder, p.arxiv_id))
        return f"downloads/{folder}/{p.file_name}"


@pytest.fixture
def engine():
    return DigestEngine(FakeSource(), FakeDownloader())


Q = SearchQuery(keywords=("edge AI",))


# ---------------------------------------------------------------- search query
def test_query_needs_at_least_one_criterion():
    with pytest.raises(EmptyQueryError):
        SearchQuery(keywords=("  ",), title="")


def test_query_folder_name_and_label():
    q = SearchQuery(keywords=("Edge AI",), categories=("cs.LG",), title="sensor", exact_title=True)
    assert q.folder_name == "edge-ai-sensor-cs-lg"
    assert q.label == 'Edge AI, title:"sensor", cat:cs.LG'


def test_build_arxiv_query_syntax():
    q = SearchQuery(keywords=("edge AI", "sensor"), categories=("cs.AI", "cs.LG"), title="attention transformer")
    assert build_query(q) == ('(all:"edge AI" OR all:"sensor") AND (cat:cs.AI OR cat:cs.LG) '
                              'AND (ti:attention OR ti:transformer)')
    assert build_query(SearchQuery(title="Attention is all you need", exact_title=True)) == \
        'ti:"Attention is all you need"'


# ---------------------------------------------------------------- relevance
def test_relevance_is_simple_word_count():
    q = SearchQuery(keywords=("edge AI", "anomaly detection"))  # words: edge, ai, anomaly, detection
    score, matched, total = RelevanceScorer().score(
        paper(1, "Anomaly detection at the edge", "Uses ML."), q)
    assert (score, matched, total) == (0.75, 3, 4)


def test_category_only_search_scores_everything_as_relevant():
    assert RelevanceScorer().score(paper(1), SearchQuery(categories=("cs.AI",)))[0] == 1.0


def test_low_relevance_is_auto_archived():
    session = SearchSession(Q, "f", threshold=0.5)
    session.add_batch([paper(1, "Quantum gravity"), paper(2, "Edge AI on sensors")], RelevanceScorer())
    assert [i.status for i in session.items] == [Status.ARCHIVED, Status.DISCOVERED]
    assert len(session.visible()) == 1


# ---------------------------------------------------------------- batches (hard limit)
def test_batch_size_hard_limit():
    with pytest.raises(BatchLimitExceededError):
        SearchSession(Q, "f", batch_size=MAX_BATCH_SIZE + 1)


def test_search_fetches_20_then_resumes_batch_by_batch(engine):
    session = engine.start_search(Q)
    assert len(session.items) == 20 and not session.exhausted
    engine.load_next_batch(session)
    engine.load_next_batch(session)          # 45 papers -> 20 + 20 + 5
    assert len(session.items) == 45 and session.exhausted
    assert engine.source.calls == [(0, 20), (20, 20), (40, 20)]
    with pytest.raises(DomainError):
        engine.load_next_batch(session)


def test_a_batch_larger_than_the_limit_is_rejected():
    session = SearchSession(Q, "f", batch_size=5)
    with pytest.raises(BatchLimitExceededError):
        session.add_batch([paper(n) for n in range(6)], RelevanceScorer())


def test_versions_are_not_deduplicated_but_exact_ids_are():
    session = SearchSession(Q, "f")
    v1, v2 = paper(1), paper(1)
    v2.arxiv_id = "2401.00001v2"
    assert session.add_batch([v1, v2, paper(1)], RelevanceScorer()) == 2


# ---------------------------------------------------------------- lifecycle
def test_select_unselect_and_full_lifecycle():
    session = SearchSession(Q, "f")
    session.add_batch([paper(1)], RelevanceScorer())
    item = session.items[0]
    item.triage()
    item.untriage()
    item.triage()
    item.mark_downloaded("x.pdf")
    item.annotate("Useful for our gateway")
    item.archive()
    assert item.status == Status.ARCHIVED
    with pytest.raises(InvalidTransitionError):
        item.triage()


def test_cannot_download_without_selecting(engine):
    session = engine.start_search(Q)
    with pytest.raises(InvalidTransitionError):
        session.items[0].mark_downloaded("x.pdf")


def test_cannot_download_twice():
    session = SearchSession(Q, "f")
    session.add_batch([paper(1)], RelevanceScorer())
    item = session.items[0]
    item.triage()
    item.mark_downloaded("x.pdf")
    with pytest.raises(DuplicateDownloadError):
        item.mark_downloaded("x.pdf")


# ---------------------------------------------------------------- downloading
def test_download_selected_into_search_folder(engine):
    session = engine.start_search(Q)
    for item in session.items[:3]:
        item.triage()
    report = engine.download_selected(session)
    assert len(report.downloaded) == 3
    assert {folder for folder, _ in engine.downloader.saved} == {"edge-ai"}
    assert all(i.status == Status.DOWNLOADED for i in session.items[:3])


def test_download_needs_a_selection(engine):
    with pytest.raises(DomainError):
        engine.download_selected(engine.start_search(Q))


def test_cannot_download_more_than_one_batch_at_once():
    engine = DigestEngine(FakeSource(), FakeDownloader())
    session = engine.start_search(Q, batch_size=5)
    engine.load_next_batch(session)
    for item in session.items:      # 10 selected, batch size 5
        item.triage()
    with pytest.raises(BatchLimitExceededError):
        engine.download_selected(session)


def test_file_already_on_disk_is_skipped_and_failures_are_reported():
    source = FakeSource()
    engine = DigestEngine(source, FakeDownloader(on_disk={source.papers[0].arxiv_id},
                                                 fail={source.papers[1].arxiv_id}))
    session = engine.start_search(Q)
    for item in session.items[:3]:
        item.triage()
    report = engine.download_selected(session)
    assert (len(report.downloaded), len(report.skipped), len(report.failed)) == (1, 1, 1)
    assert session.items[1].status == Status.TRIAGED     # failed one can be retried


# ---------------------------------------------------------------- reference list
def test_parse_ieee_apa_and_arxiv_styles():
    refs = parse_references(SAMPLE_REFERENCES)
    assert len(refs) == 5
    assert refs[0].title == "Attention is all you need" and refs[0].arxiv_id is None
    assert refs[1].arxiv_id == "1810.04805"
    assert refs[1].title.startswith("BERT: Pre-training")
    assert refs[3].arxiv_id == "1412.6980"


def test_parse_wrapped_numbered_references():
    refs = parse_references("[1] K. He, X. Zhang, \"Deep residual\n learning for image recognition,\" CVPR.\n"
                            "[2] arXiv:2106.09685")
    assert len(refs) == 2 and refs[0].title == "Deep residual learning for image recognition"
    assert refs[1].arxiv_id == "2106.09685"


def test_parse_url_reference():
    assert parse_reference("see https://arxiv.org/abs/2312.00752v2").arxiv_id == "2312.00752v2"


def test_reference_import_finds_and_selects_papers(engine):
    job = engine.start_reference_import(SAMPLE_REFERENCES)
    assert [p.base_id for _, p in job.found] == ["1706.03762", "1810.04805", "1512.03385", "1412.6980"]
    assert len(job.not_found) == 1                  # soil-moisture paper is not on arXiv
    assert all(i.is_selected for i in job.session.items)
    assert job.remaining == 0 and job.session.folder_name == "references"


def test_reference_import_is_processed_in_batches(engine):
    text = "\n".join(f"[{n}] arXiv:1706.03762" for n in range(1, 26))  # 25 references
    job = engine.start_reference_import(text, batch_size=20)
    assert job.resolved == 20 and job.remaining == 5
    engine.resolve_next_batch(job)
    assert job.remaining == 0


# ---------------------------------------------------------------- BibTeX & sorting
def test_bibtex_requires_verified_metadata():
    session = SearchSession(Q, "f")
    session.add_batch([paper(1)], RelevanceScorer())
    item = session.items[0]
    engine = DigestEngine(FakeSource(), FakeDownloader())
    with pytest.raises(MetadataNotVerifiedError):
        engine.export_bibtex([item])
    item.paper.verify_metadata()
    bib = engine.export_bibtex([item])
    assert bib.startswith("@misc{santoso2024_240100001,") and "primaryClass  = {cs.AI}" in bib


def test_verify_metadata_rejects_missing_fields():
    with pytest.raises(DomainError):
        ArxivPaper("1", "Only a title").verify_metadata()


def test_sort_alphabetical_by_default():
    session = SearchSession(Q, "f")
    session.add_batch([paper(1, "Zeta edge"), paper(2, "alpha edge"), paper(3, "Beta edge")], RelevanceScorer())
    assert [i.paper.title for i in session.visible()] == ["alpha edge", "Beta edge", "Zeta edge"]


def test_all_citation_styles_export():
    p = ArxivPaper(
        "2401.00001v1",
        "Attention Is All You Need",
        authors=["Ashish Vaswani", "Noam Shazeer"],
        published=date(2024, 1, 15),
        categories=["cs.CL"],
        metadata_verified=True,
    )
    item = ReadingQueueItem(p)
    engine = DigestEngine(FakeSource(), FakeDownloader())
    for style in CITATION_STYLES:
        out = engine.export_bibtex([item], style=style)
        assert "2401.00001" in out and "Attention Is All You Need" in out


def test_exact_title_match_rejects_partial_titles():
    assert is_exact_title_match("Attention Is All You Need", "attention is all you need")
    assert not is_exact_title_match("Attention Is All You Need for Chinese Word Segmentation",
                                    "Attention Is All You Need")


def test_invalid_category_rejected_and_cond_mat_supported():
    q = SearchQuery(categories=("cond-mat", "math.AG"))
    assert q.categories == ("cond-mat", "math.AG")
    with pytest.raises(DomainError):
        SearchQuery(categories=("xx.YY",))


def test_default_threshold_is_one_match_and_pagination_preserves_batch_order():
    assert DEFAULT_THRESHOLD == 0.01
    session = SearchSession(SearchQuery(keywords=("edge", "ai")), "f", batch_size=2)
    session.add_batch([paper(1, "Edge paper"), paper(2, "Quantum gravity")], RelevanceScorer())
    assert [i.status for i in session.items] == [Status.DISCOVERED, Status.ARCHIVED]
    assert session.items[1].auto_archived is True
    session.add_batch([paper(3, "Edge AI paper")], RelevanceScorer())
    # Batch 0 stays before Batch 1 under relevance sort
    assert [i.paper.arxiv_id for i in session.visible("relevance")] == ["2401.00001v1", "2401.00003v1"]


def test_restore_archived_paper():
    session = SearchSession(Q, "f")
    session.add_batch([paper(1)], RelevanceScorer())
    item = session.items[0]
    item.triage()
    item.archive()
    assert item.status == Status.ARCHIVED and item.auto_archived is False
    item.restore()
    assert item.status == Status.TRIAGED


def test_legacy_arxiv_id_and_unparseable_vs_not_found(engine):
    ref = parse_reference("[1] J. Maldacena, hep-th/9901001, 1999.")
    assert ref.arxiv_id == "hep-th/9901001"
    job = engine.start_reference_import("random garbage line\n[1] J. Smith, \"Missing paper,\" 2020.",
                                        topic="My Topic")
    assert job.session.folder_name == "my-topic"
    assert len(job.unparseable) == 1
    assert len(job.not_found) == 1


def test_filename_matches_br11():
    p = paper(1, "Attention Is All You Need")
    assert p.file_name == "2401.00001v1_attention-is-all-you-need.pdf"
