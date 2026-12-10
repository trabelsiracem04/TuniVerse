from types import SimpleNamespace

from app.rag.embeddings import build_place_text, cost_label, rating_label
from app.rag.pipeline import (
    MAX_MESSAGE_CHARS,
    _plan_search,
    clean_message,
    find_cited_ids,
)

CITIES = ["Sousse", "Tunis", "Djerba", "Hammamet"]
CATEGORIES = ["beach", "monument", "accommodation", "museum"]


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

def test_standalone_question_uses_its_own_filters():
    cities, cats, nearby, best, text = plan("Beaches in Sousse")
    assert cities == ["Sousse"] and cats == ["beach"] and text == "Beaches in Sousse"


def test_follow_up_inherits_previous_filters_and_text():
    history = [
        {"role": "user", "content": "Beaches in Sousse"},
        {"role": "assistant", "content": "Here are some beaches..."},
    ]
    cities, cats, nearby, best, text = plan("and cheaper ones?", history)
    assert cities == ["Sousse"] and cats == ["beach"]
    assert "Beaches in Sousse" in text and "cheaper" in text


def test_new_city_in_follow_up_replaces_old_filters():
    history = [{"role": "user", "content": "Beaches in Sousse"}]
    cities, cats, *_ = plan("what about Djerba?", history)
    assert cities == ["Djerba"] and cats == []


def test_ui_filters_only_fill_gaps():
    cities, cats, *_ = plan("somewhere quiet", ui_city="Tunis", ui_category="museum")
    assert cities == ["Tunis"] and cats == ["museum"]
    # typed city wins over the UI city
    cities, _, *_ = plan("hotels in Hammamet", ui_city="Tunis")
    assert cities == ["Hammamet"]


def test_near_city_is_not_a_filter():
    cities, cats, nearby, *_ = plan("Roman ruins near Tunis")
    assert cities == [] and nearby == ["Tunis"] and cats == ["monument"]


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
