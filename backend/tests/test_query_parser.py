from app.rag.query_parser import build_place_index, is_follow_up, parse_query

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


# --- exclusions -------------------------------------------------------------

SOUSSE_QUESTION = (
    "i am in sousse and i want to visit historical monuments in place near sousse,not in sousse"
)
NORTH = {"North", "North West", "Greater Tunis", "Cap Bon"}
SOUTH = {"South", "South East", "South West"}


def test_near_a_city_but_not_in_it():
    p = parse(SOUSSE_QUESTION)
    assert p.cities == [] and p.nearby == ["Sousse"] and p.excluded == ["Sousse"]
    assert p.categories == ["monument"]
    # the city name must not steer the text search back to places named after it
    assert "sousse" not in p.parts[0].text.lower()


def test_exclusion_wordings():
    for q in (
        "monuments outside Sousse", "beaches except Sousse", "museums but not in Susse",
        "hotels other than Sousse", "i don't want to visit Sousse",
    ):
        p = parse(q)
        assert p.excluded == ["Sousse"] and p.cities == [], q
    assert parse("beaches not in Sousse or Monastir").excluded == ["Sousse", "Monastir"]
    assert parse("everywhere except the south").excluded_regions == [
        "South", "South East", "South West",
    ]


def test_wordings_that_do_not_exclude():
    assert parse("not far from Tunis").nearby == ["Tunis"]
    for q in ("not far from Tunis", "historical monuments near Sousse", "why not Sousse"):
        assert parse(q).excluded == [], q


def test_where_the_user_is():
    assert parse("I'm in Sousse, what can I visit nearby?").nearby == ["Sousse"]
    assert parse("I am in Sousse and want beaches in Monastir").cities == ["Monastir"]
    assert parse("I am in Sousse, any museum?").cities == ["Sousse"]


# --- regions, split requests, limits ----------------------------------------

def test_one_in_the_south_and_one_in_the_north():
    p = parse(
        "i want to visit in place in south and one in north \nrecommand me just one place for each one"
    )
    assert [part.label for part in p.parts] == ["south", "north"]
    assert set(p.parts[0].regions) == SOUTH and set(p.parts[1].regions) == NORTH
    assert p.limit == 1


def test_regions():
    assert parse("parks in the north west").regions == ["North West"]
    assert set(parse("southern Tunisia").regions) == SOUTH
    p = parse("museums in Greater Tunis")
    assert p.regions == ["Greater Tunis"] and p.cities == []


def test_not_a_tunisian_region():
    for q in ("the capital of North Korea", "south of France", "best cities in north africa"):
        assert parse(q).regions == [], q
    assert parse("hotel in the centre of Sousse").regions == []


def test_split_keeps_each_parts_category():
    p = parse("a beach in Sousse and a museum in Tunis")
    assert [(x.cities, x.categories) for x in p.parts] == [
        (["Sousse"], ["beach"]), (["Tunis"], ["museum"]),
    ]
    p = parse("beaches in Sousse and Monastir")
    assert [(x.cities, x.categories) for x in p.parts] == [
        (["Sousse"], ["beach"]), (["Monastir"], ["beach"]),
    ]
    assert len(parse("Sousse or Monastir").parts) == 1


def test_limit():
    assert parse("top 3 beaches in Djerba").limit == 3
    assert parse("just one museum").limit == 1
    for q in ("2 days in Tunis", "one of the best beaches", "5 star hotels", "two of us in Sousse"):
        assert parse(q).limit is None, q


# --- place names and follow-ups ---------------------------------------------

def test_place_name_does_not_set_the_city():
    index = build_place_index(
        [("Tunis Science City", "Ariana"), ("Medina of Tunis", "Tunis"), ("Tunis", "Tunis")],
        CITIES,
    )
    p = parse_query("place similar to tunis science city", CITIES, CATEGORIES, index)
    assert p.cities == [] and "tunis science city" in p.parts[0].text
    assert parse_query("price of Tunis Science City", CITIES, CATEGORIES, index).cities == []
    # a name that matches its own city still filters
    assert parse_query("hotels in the medina of Tunis", CITIES, CATEGORIES, index).cities == ["Tunis"]


def test_is_follow_up():
    for q in ("and cheaper ones?", "what about free entry", "another one", "tell me more", "cheaper?"):
        assert is_follow_up(q), q
    for q in (
        "somewhere quiet and relaxing", "is there a good place for kids",
        "i want to visit a place in the south and one in the north",
    ):
        assert not is_follow_up(q), q


def test_multi_word_city_typos():
    assert parse("tell me about Sidi Bou Sayed").cities == ["Sidi Bou Said"]
    assert parse("cafes in sidi bou saïd").cities == ["Sidi Bou Said"]
    assert parse("hiking near Ain Drahem").nearby == ["Ain Draham"]
    # one different word that is not a typo of it: not the city
    assert parse("the mosque of Sidi Bou Hadid").cities == []
    assert parse("Sidi Bouzid markets").cities == ["Sidi Bouzid"]
