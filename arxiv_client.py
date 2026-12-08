"""Adapter: the live arXiv API (https://info.arxiv.org/help/api/).

Implements the PaperSource port from domain.py. arXiv asks clients to wait
about 3 seconds between requests; the `arxiv` library does that for us.
"""
from __future__ import annotations

import itertools
import re

import arxiv

from domain import ArxivPaper, SearchQuery, is_exact_title_match, title_similarity, words


def _phrase(text: str) -> str:
    return re.sub(r'["()]', " ", text).strip()


def build_query(q: SearchQuery) -> str:
    """Translate a SearchQuery into arXiv query syntax.

    keywords    -> (all:"edge ai" OR all:"sensor")
    categories  -> (cat:cs.AI OR cat:cs.LG)
    exact title -> ti:"attention is all you need"
    title words -> (ti:attention OR ti:transformer)
    Groups are combined with AND.
    """
    groups: list[str] = []
    if q.keywords:
        groups.append("(" + " OR ".join(f'all:"{_phrase(k)}"' for k in q.keywords) + ")")
    if q.categories:
        groups.append("(" + " OR ".join(f"cat:{c}" for c in q.categories) + ")")
    if q.title:
        if q.exact_title:
            groups.append(f'ti:"{_phrase(q.title)}"')
        else:
            groups.append("(" + " OR ".join(f"ti:{w}" for w in words(q.title)) + ")")
    return " AND ".join(groups)


def to_paper(r: arxiv.Result) -> ArxivPaper:
    return ArxivPaper(
        arxiv_id=r.get_short_id(),
        title=r.title,
        authors=[a.name for a in r.authors],
        abstract=" ".join(r.summary.split()),
        published=r.published.date(),
        categories=list(r.categories),
    )


class ArxivApiSource:
    name = "arXiv API"

    def __init__(self) -> None:
        self.client = arxiv.Client(page_size=30, delay_seconds=3, num_retries=1)

    def search(self, query: SearchQuery, start: int, max_results: int) -> list[ArxivPaper]:
        search = arxiv.Search(query=build_query(query), max_results=start + max_results,
                              sort_by=arxiv.SortCriterion.Relevance)
        results = self.client.results(search, offset=start)
        papers = [to_paper(r) for r in itertools.islice(results, max_results)]
        if query.exact_title and query.title:
            papers = [p for p in papers if is_exact_title_match(p.title, query.title)]
        return papers

    def get_by_ids(self, ids: list[str]) -> list[ArxivPaper]:
        if not ids:
            return []
        search = arxiv.Search(id_list=ids, max_results=len(ids))
        return [to_paper(r) for r in self.client.results(search)]

    def find_by_title(self, title: str) -> ArxivPaper | None:
        for query in (f'ti:"{_phrase(title)}"',
                      " AND ".join(f"ti:{w}" for w in words(title)[:8])):
            results = [to_paper(r) for r in self.client.results(
                arxiv.Search(query=query, max_results=5))]
            if results:
                return max(results, key=lambda p: title_similarity(p.title, title))
        return None
