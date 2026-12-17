"""Hybrid retrieval: name search next to vector search, merged with RRF."""
from contextlib import nullcontext
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.rag import retriever
from app.rag.pipeline import _plan_search
from app.rag.retriever import (
    STRONG_NAME_MATCH,
    _Excluded,
    _Filters,
    build_keyword_query,
    keyword_terms,
    retrieve_relevant_places,
    rrf_merge,
)

CITIES = ["Sousse", "Tunis", "Djerba", "Hammamet", "Sidi Bou Said"]
CATEGORIES = ["beach", "monument", "accommodation", "museum"]


def place(pid, name, city="Tunis", rate=4.0):
    return SimpleNamespace(
        id=pid, name=name, city=city, rate=rate, recommendation_score=0.0,
        latitude=36.8, longitude=10.2,
    )


def sql_of(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


# --- which words are searched in names --------------------------------------

def test_keyword_terms_keep_place_names_and_drop_filler():
    assert keyword_terms("Tell me about Sidi Bou Saïd!") == "sidi bou said"
    assert keyword_terms("Sidi Bou Sayed") == "sidi bou sayed"
    assert keyword_terms("What are the best beaches in Tunisia?") == ""
    assert keyword_terms("hi, any museums near the Bardo?") == "bardo"
    assert keyword_terms("Bardo opening hours and ticket price") == "bardo"
    assert keyword_terms("a quiet family beach") == ""


def test_keyword_terms_skip_words_the_filters_already_apply():
    assert keyword_terms("beaches in Sousse", ["Sousse", "beach"]) == ""
    assert keyword_terms("Ribat in Sousse", ["Sousse"]) == "ribat"


def test_follow_up_text_reaches_name_search_without_new_noise():
    history = [
        {"role": "user", "content": "beaches in Sousse"},
        {"role": "assistant", "content": "Here are some beaches."},
    ]
    plan = _plan_search("and cheaper ones?", history, None, None, CITIES, CATEGORIES)
    part = plan.parts[0]
    # follow-up behaviour is unchanged: previous filters + both questions' text
    assert part.cities == ["Sousse"] and part.categories == ["beach"]
    assert "beaches in Sousse" in part.text and "cheaper" in part.text
    # and the follow-up adds no name-search words of its own
    assert keyword_terms(part.text, part.cities + part.categories) == ""


# --- SQL ----------------------------------------------------------------------

def test_name_search_keeps_every_filter_and_exclusion():
    stmt = build_keyword_query(
        [0.0] * 768, "sidi bou sayed",
        _Filters(cities=["Tunis"], categories=["monument"]),
        _Excluded(cities=["Sousse"]),
        exclude_ids={7},
    )
    sql = sql_of(stmt)
    assert "word_similarity('sidi bou sayed', f_unaccent(lower(places.name)))" in sql
    assert "word_similarity('sayed', f_unaccent(lower(places.name)))" in sql
    assert "lower(places.city) IN ('tunis')" in sql
    assert "lower(places.category) IN ('monument')" in sql
    assert "NOT IN ('sousse')" in sql and "cultural cent" in sql
    assert "places.id NOT IN (7)" in sql
    assert ">= 0.6" in sql


# --- RRF merge --------------------------------------------------------------

def test_rrf_puts_places_found_by_both_searches_first():
    a, b, c = place(1, "A"), place(2, "B"), place(3, "Bardo National Museum")
    merged = rrf_merge([(a, 0.7), (b, 0.6), (c, 0.5)], [(c, 0.5, 1.0)])
    assert [p.id for p, _ in merged] == [3, 1, 2]


def test_rrf_keeps_vector_order_without_name_hits_and_on_ties():
    a, b, d = place(1, "A"), place(2, "B"), place(4, "D")
    assert [p.id for p, _ in rrf_merge([(a, 0.7), (b, 0.6)], [])] == [1, 2]
    # a name-only hit ranked 1st ties the vector 1st: vector order wins the tie
    assert [p.id for p, _ in rrf_merge([(a, 0.7), (b, 0.6)], [(d, 0.2, 0.9)])][:2] == [1, 4]


def test_strong_name_match_counts_as_relevant_weak_one_does_not():
    named, loose = place(5, "Sidi Bou Said Café"), place(6, "Sidi Mahrez")
    merged = dict(
        (p.id, rel) for p, rel in rrf_merge([], [(named, 0.30, 0.95), (loose, 0.30, 0.62)])
    )
    assert merged[5] == 0.95
    assert merged[6] == 0.30
    assert STRONG_NAME_MATCH > 0.62


# --- whole retriever, with a fake database -----------------------------------

class FakeDB:
    def __init__(self, vector_rows):
        self.vector_rows = vector_rows

    def execute(self, stmt):
        return SimpleNamespace(all=lambda: self.vector_rows)

    def begin_nested(self):
        return nullcontext()


def test_named_place_with_weak_description_match_is_not_refused(monkeypatch):
    """The guardrail refuses when relevance < WEAK_MATCH_CUTOFF: a named place passes."""
    vector_rows = [(place(i, f"Other {i}"), 0.8) for i in range(1, 6)]  # cosine sim 0.2
    named = place(9, "Sidi Bou Said Café", city="Sidi Bou Said")
    monkeypatch.setattr(retriever, "embed_query", lambda text: [0.0])
    monkeypatch.setattr(
        retriever, "_keyword_search",
        lambda db, vector, terms, *a: [(named, 0.2, 0.9)] if terms else [],
    )
    result = retrieve_relevant_places(FakeDB(vector_rows), "Sidi Bou Sayed")
    assert 9 in [p.id for p in result.places]
    assert result.best_similarity == 0.9


def test_without_name_words_the_search_is_vector_only(monkeypatch):
    vector_rows = [(place(i, f"Beach {i}", city="Sousse"), 0.4) for i in range(1, 8)]
    seen_terms = []
    monkeypatch.setattr(retriever, "embed_query", lambda text: [0.0])
    monkeypatch.setattr(
        retriever, "_keyword_search",
        lambda db, vector, terms, *a: seen_terms.append(terms) or [],
    )
    result = retrieve_relevant_places(
        FakeDB(vector_rows), "beaches in Sousse", cities=["Sousse"], categories=["beach"]
    )
    assert seen_terms == [""]
    assert len(result.places) == 5
    assert abs(result.best_similarity - 0.6) < 1e-9
