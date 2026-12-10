from app.rag.query_parser import parse_query

CITIES = [
    "Ain Draham", "Ariana", "Beja", "Bizerte", "Carthage", "Djerba", "Dougga", "Douz",
    "El Jem", "Gabes", "Gafsa", "Gammarth", "Hammamet", "Jendouba", "Kairouan",
    "Kasserine", "Kebili", "Kelibia", "La Marsa", "Le Kef", "Mahdia", "Matmata",
    "Medenine", "Monastir", "Nabeul", "Nefta", "Sbeitla", "Sfax", "Sidi Bou Said",
    "Sidi Bouzid", "Siliana", "Sousse", "Tabarka", "Tataouine", "Tozeur", "Tunis",
    "Zaghouan", "Zarzis",
]
CATEGORIES = ["accommodation", "beach", "cultural", "monument", "museum", "nature"]


def parse(q):
    return parse_query(q, CITIES, CATEGORIES)


def test_city_and_category():
    p = parse("Beaches in Sousse")
    assert p.cities == ["Sousse"] and p.categories == ["beach"]


def test_alias_and_spelling():
    assert parse("things to do in Jerba").cities == ["Djerba"]
    assert parse("hotels in Hammamat").cities == ["Hammamet"]
    assert parse("visit El Djem").cities == ["El Jem"]


def test_accents_and_case():
    assert parse("ruins in GABÈS").cities == ["Gabes"]
    assert parse("sidi bou saïd cafes").cities == ["Sidi Bou Said"]


def test_two_cities():
    assert set(parse("Sousse or Monastir").cities) == {"Sousse", "Monastir"}


def test_category_words():
    assert parse("Roman ruins").categories == ["monument"]
    assert parse("where to stay").categories == ["accommodation"]
    assert parse("good museums").categories == ["museum"]


def test_best_intent():
    assert parse("best places in Tunis").wants_best
    assert not parse("beaches in Sousse").wants_best


def test_no_filters_for_vague_query():
    p = parse("somewhere quiet and relaxing")
    assert p.cities == [] and p.categories == []


def test_tunisia_is_not_tunis():
    assert parse("best places in Tunisia").cities == []
    assert parse("Tunisian food").cities == []


def test_near_city_is_a_hint_not_a_filter():
    p = parse("Roman ruins near Tunis")
    assert p.cities == [] and p.nearby == ["Tunis"] and p.categories == ["monument"]
    p = parse("hotels around Hammamat")
    assert p.cities == [] and p.nearby == ["Hammamet"]
    assert parse("hotels in Hammamet").cities == ["Hammamet"]


def test_unknown_category_not_returned():
    assert parse_query("beaches", CITIES, ["museum"]).categories == []
