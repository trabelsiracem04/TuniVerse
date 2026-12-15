import asyncio
import re
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.models.place import Place
from app.rag import pipeline
from app.rag.embeddings import build_place_text, cost_label, rating_label
from app.rag.generator import NO_INFO_MESSAGE, SYSTEM_PROMPT, AnswerCleaner, build_user_turn
from app.rag.pipeline import (
    MAX_MESSAGE_CHARS,
    _plan_search,
    clean_message,
    find_cited_ids,
)
from app.rag.query_parser import build_place_index
from app.rag.retriever import (
    NOT_A_MONUMENT,
    RetrievalResult,
    _apply_filters,
    _Excluded,
    _Filters,
    rank_near,
)

CITIES = ["Sousse", "Tunis", "Djerba", "Hammamet"]
CATEGORIES = ["beach", "monument", "accommodation", "museum"]
SOUTH_NORTH = (
    "i want to visit in place in south and one in north \nrecommand me just one place for each one"
)


def plan(message, history=None, ui_city=None, ui_category=None):
    return _plan_search(message, history or [], ui_city, ui_category, CITIES, CATEGORIES)


# --- input cleaning ---------------------------------------------------------

def test_clean_message_strips_control_chars_and_caps_length():
    assert clean_message("  hi\x00 there\x07 ") == "hi there"
    assert len(clean_message("a" * 5000)) == MAX_MESSAGE_CHARS
    assert clean_message(None) == ""


# --- citations --------------------------------------------------------------

def test_find_cited_ids_matches_exact_names_only():
    places = [
        SimpleNamespace(id=1, name="Dougga"),
        SimpleNamespace(id=2, name="Bab el Bhar"),
        SimpleNamespace(id=3, name="Sousse Palace"),
    ]
    answer = "Visit DOUGGA and the Bab el Bhar gate."
    assert find_cited_ids(answer, places) == [1, 2]
    assert find_cited_ids("Nothing relevant here.", places) == []


# --- follow-up memory / filter carry-over ----------------------------------

def only_part(p):
    assert len(p.parts) == 1
    return p.parts[0]


def test_standalone_question_uses_its_own_filters():
    part = only_part(plan("Beaches in Sousse"))
    assert part.cities == ["Sousse"] and part.categories == ["beach"]
    assert part.text == "Beaches in Sousse"


def test_follow_up_inherits_previous_filters_and_text():
    history = [
        {"role": "user", "content": "Beaches in Sousse"},
        {"role": "assistant", "content": "Here are some beaches..."},
    ]
    part = only_part(plan("and cheaper ones?", history))
    assert part.cities == ["Sousse"] and part.categories == ["beach"]
    assert "Beaches in Sousse" in part.text and "cheaper" in part.text

    # a second follow-up still refers to the first question
    history += [{"role": "user", "content": "and cheaper ones?"}]
    assert only_part(plan("something else?", history)).cities == ["Sousse"]


def test_new_question_does_not_inherit_filters():
    history = [{"role": "user", "content": "Beaches in Sousse"}]
    part = only_part(plan("somewhere quiet and relaxing", history))
    assert part.cities == [] and part.categories == []


def test_new_city_in_follow_up_replaces_old_filters():
    history = [{"role": "user", "content": "Beaches in Sousse"}]
    part = only_part(plan("what about Djerba?", history))
    assert part.cities == ["Djerba"] and part.categories == []


def test_follow_up_that_excludes_the_previous_city():
    history = [{"role": "user", "content": "Beaches in Sousse"}]
    p = plan("not in Sousse", history)
    part = only_part(p)
    assert p.excluded == ["Sousse"] and part.cities == []
    assert part.nearby == ["Sousse"] and part.categories == ["beach"]
    assert p.follow_up_to == "Beaches in Sousse"
    # a full sentence is a new question
    assert plan("what can I visit outside of Sousse", history).follow_up_to is None


def test_ui_filters_only_fill_gaps():
    part = only_part(plan("somewhere quiet", ui_city="Tunis", ui_category="museum"))
    assert part.cities == ["Tunis"] and part.categories == ["museum"]
    # typed city or region wins over the UI city
    assert only_part(plan("hotels in Hammamet", ui_city="Tunis")).cities == ["Hammamet"]
    assert only_part(plan("a place in the south", ui_city="Tunis")).cities == []


def test_near_city_is_not_a_filter():
    part = only_part(plan("Roman ruins near Tunis"))
    assert part.cities == [] and part.nearby == ["Tunis"] and part.categories == ["monument"]


def test_south_and_north_after_a_question_about_a_tunis_place():
    """Real conversation: the Tunis filter used to stick to the second question."""
    index = build_place_index([("Tunis Science City", "Ariana")], CITIES)
    first = "place similar to tunis science city"
    assert only_part(_plan_search(first, [], None, None, CITIES, CATEGORIES, index)).cities == []

    p = plan(SOUTH_NORTH, [{"role": "user", "content": "museums in Tunis"}])
    assert [part.label for part in p.parts] == ["south", "north"]
    assert all(part.cities == [] and part.categories == [] for part in p.parts)
    assert p.limit == 1


# --- ranking "near" results -------------------------------------------------

SOUSSE = (35.83, 10.62)


def place(id, name, city, lat, lon, rate=3.9, **extra):
    return SimpleNamespace(
        id=id, name=name, city=city, region="Sahel", category="monument", sub_category=None,
        latitude=lat, longitude=lon, rate=rate, cost_estimate="Free", cover_image=None,
        description="A place.", recommendation_score=0.3, **extra,
    )


EL_JEM = place(1, "Amphitheatre of El Jem", "El Jem", 35.296, 10.707, rate=4.7)
MONASTIR = [place(10 + i, f"Monastir {i}", "Monastir", 35.77, 10.83) for i in range(4)]
DJERBA = place(30, "Djerba fort", "Djerba", 33.88, 10.86, rate=5.0)


def test_rank_near_mixes_rating_and_distance_with_two_per_city():
    scored = [(p, 0.6) for p in MONASTIR] + [(EL_JEM, 0.5), (DJERBA, 0.9)]
    ranked = [p for p, _ in rank_near(scored, [SOUSSE], 5)]
    assert ranked[0] is EL_JEM
    assert DJERBA not in ranked  # over 200 km away
    assert [p.city for p in ranked].count("Monastir") == 2
    assert rank_near([], [SOUSSE], 5) == []


def test_excluded_city_and_non_monuments_are_filtered_in_sql():
    stmt = _apply_filters(
        select(Place.id), _Filters(categories=["monument"]), _Excluded(cities=["Sousse"])
    )
    sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "NOT IN ('sousse')" in sql and "cultural cent" in sql


def test_non_monument_names():
    for name in ("Cultural centre of Sousse", "Centre culturel de Hammam-Sousse", "Culture House",
                 "Le Kram - Exhibition and International Trade Center of Tunis", "Globe Statue"):
        assert re.search(NOT_A_MONUMENT, name, re.I), name
    for name in ("Amphitheatre of El Jem", "Ribat of Susa", "Théâtre municipal de Tunis"):
        assert not re.search(NOT_A_MONUMENT, name, re.I), name


# --- prompt and answer cleaning ---------------------------------------------

def clean(*chunks):
    cleaner = AnswerCleaner()
    text = "".join([cleaner.feed(c) for c in chunks] + [cleaner.finish()])
    return text, cleaner.refused


def test_leaked_labels_are_removed_even_across_chunks():
    assert clean("[NOTE] Here are", " two places") == ("Here are two places", False)
    assert clean("[NO", "TE]", " Here") == ("Here", False)
    assert clean("Hi [CONT", "EXT] there [1]") == ("Hi there [1]", False)


def test_refusal_drops_the_suggestions_after_it():
    half = len(NO_INFO_MESSAGE) // 2
    chunks = (NO_INFO_MESSAGE[:half], NO_INFO_MESSAGE[half:] + " \n\nI can recommend", " **X**!")
    assert clean(*chunks) == (NO_INFO_MESSAGE, True)
    assert clean("I don't", " mind heat.") == ("I don't mind heat.", False)


def test_prompt_mentions_notes_only_when_there_is_one():
    assert "[NOTE]" not in SYSTEM_PROMPT
    assert "[INSTRUCTIONS]" not in build_user_turn("q", [EL_JEM], None)
    assert "Only 1 found." in build_user_turn("q", [EL_JEM], "Only 1 found.")
    turn = build_user_turn("q", [], None, [("south", [DJERBA]), ("north", [EL_JEM])], 1)
    assert turn.index('"south"') < turn.index("Djerba fort") < turn.index('Places for "north"')
    assert "1 place(s) for each part" in turn


# --- whole pipeline with a fake database and a fake LLM ----------------------

NAMES = pipeline._PlaceNames(
    index={}, ids=[(EL_JEM.id, "amphitheatre of el jem"), (DJERBA.id, "djerba fort")], loaded_at=0
)


def run_pipeline(monkeypatch, message, answer, history=None):
    calls, turns = [], []

    def fake_retrieve(db, text, cities, categories, **kwargs):
        calls.append({"cities": cities, "categories": categories, **kwargs})
        found = [DJERBA] if "South" in kwargs["regions"] else [EL_JEM]
        return RetrievalResult(places=found, best_similarity=0.6, filtered=True)

    async def fake_llm(history, user_turn):
        turns.append(user_turn)
        for i in range(0, len(answer), 7):
            yield answer[i : i + 7]

    monkeypatch.setattr(
        pipeline, "get_filter_options", lambda db: {"cities": CITIES, "categories": CATEGORIES}
    )
    monkeypatch.setattr(pipeline, "_get_place_names", lambda db, cities: NAMES)
    monkeypatch.setattr(pipeline, "retrieve_relevant_places", fake_retrieve)
    monkeypatch.setattr(pipeline, "stream_llm", fake_llm)

    async def collect():
        return [e async for e in pipeline.stream_rag_response(None, message, history or [])]

    events = asyncio.run(collect())
    text = "".join(e["content"] for e in events if e["type"] == "token")
    cited = next(e["ids"] for e in events if e["type"] == "cited")
    return calls, turns, text, cited


def test_conversation_near_sousse_not_in_sousse(monkeypatch):
    calls, turns, text, cited = run_pipeline(
        monkeypatch,
        "i am in sousse and i want to visit historical monuments in place near sousse,not in sousse",
        "[NOTE] No exact match. Visit **Amphitheatre of El Jem**!",
    )
    assert len(calls) == 1
    assert calls[0]["cities"] == [] and calls[0]["categories"] == ["monument"]
    assert calls[0]["nearby"] == ["Sousse"] and calls[0]["excluded_cities"] == ["Sousse"]
    assert "[NOTE]" not in text and cited == [EL_JEM.id]


def test_conversation_one_south_one_north(monkeypatch):
    calls, turns, text, cited = run_pipeline(
        monkeypatch, SOUTH_NORTH, "South: **Djerba fort**. North: **Amphitheatre of El Jem**.",
        [{"role": "user", "content": "place similar to tunis science city"}],
    )
    assert [c["top_k"] for c in calls] == [1, 1]
    assert all(c["cities"] == [] for c in calls)
    assert "South" in calls[0]["regions"] and "North" in calls[1]["regions"]
    assert cited == [DJERBA.id, EL_JEM.id]


def test_another_one_skips_places_already_shown(monkeypatch):
    history = [
        {"role": "user", "content": "one place in the south"},
        {"role": "assistant", "content": "Visit **Djerba fort**!"},
    ]
    calls, *_ = run_pipeline(monkeypatch, "another one in the south?", "Sure.", history)
    assert calls[0]["exclude_ids"] == {DJERBA.id}
    calls, *_ = run_pipeline(monkeypatch, "a museum in the south", "Sure.", history)
    assert calls[0]["exclude_ids"] == set()


def test_refusal_has_no_suggestions_and_no_cards(monkeypatch):
    *_, text, cited = run_pipeline(
        monkeypatch, "how many cities in tunisia ?",
        NO_INFO_MESSAGE + " \n\nYou could visit **Amphitheatre of El Jem**!",
    )
    assert text == NO_INFO_MESSAGE and cited == []


# --- embedded text ----------------------------------------------------------

def test_rating_and_cost_labels():
    assert rating_label(4.7) == "highly rated, one of the best"
    assert rating_label(4.2) == "well rated"
    assert rating_label(3.9) == ""
    assert cost_label("Free") == "free entry"
    assert cost_label("From 120 TND/night") == "mid-range stay"
    assert cost_label("From 60 TND/night") == "budget friendly stay"
    assert cost_label("12 TND") == "low-cost entry, budget friendly"
    assert cost_label("") == ""


def test_place_text_excludes_short_desc_and_counters():
    place = SimpleNamespace(
        name="Dougga", category="monument", sub_category="roman", city="Dougga",
        region="North West", rate=4.7, cost_estimate="12 TND",
        description="Roman town.", short_desc="SHORT-DESC-MARKER",
        view_count=999, recommendation_score=0.9,
    )
    text = build_place_text(place)
    assert text.startswith("Dougga | monument (roman)")
    assert "highly rated" in text and "Roman town." in text
    assert "SHORT-DESC-MARKER" not in text and "999" not in text
