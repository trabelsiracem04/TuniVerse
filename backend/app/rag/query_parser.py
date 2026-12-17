"""Detect cities, categories and "best" intent in a user question.

Design (docs/RAG_Design_Decisions.md, section 2):
- Cities are matched against the city names stored in the DB, with accent/case
  insensitivity, a few aliases and light spelling tolerance (Jerba -> Djerba).
- Categories use a tiny hand-written word list.
- Anything not matched is left to semantic (vector) search.
- Two cities (or two categories) are OR'd inside their own type; city and
  category are AND'd by the retriever.
- Regions ("south", "Cap Bon") map to the region names stored in the DB.
- "not in X" / "outside X" / "except X" exclude a city or region completely.
- "one in the south and one in the north" is split into one SearchPart per area.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable


def normalize(text: str) -> str:
    """lowercase, strip accents, keep letters/digits only, single spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return text.strip()


# Alternative spellings people use -> canonical city name stored in the DB.
CITY_ALIASES: dict[str, str] = {
    "jerba": "Djerba",
    "djerba island": "Djerba",
    "el djem": "El Jem",
    "eljem": "El Jem",
    "kef": "Le Kef",
    "el kef": "Le Kef",
    "marsa": "La Marsa",
    "sidi bousaid": "Sidi Bou Said",
    "sidi bou saïd": "Sidi Bou Said",
    "sidi bou said": "Sidi Bou Said",
    "hammamat": "Hammamet",
    "kairwan": "Kairouan",
    "qayrawan": "Kairouan",
    "mednine": "Medenine",
    "tataouin": "Tataouine",
    "tatawin": "Tataouine",
    "ain drahem": "Ain Draham",
    "kelibiya": "Kelibia",
    "mehdia": "Mahdia",
    "gabes": "Gabes",
    "carthago": "Carthage",
}

# Words that look like cities to a fuzzy matcher but are not.
FUZZY_STOPWORDS = {"tunisia", "tunisian", "tunisie", "tunisians"}

# Everyday words -> database category. Only categories that exist in the DB are returned.
CATEGORY_WORDS: dict[str, list[str]] = {
    "monument": [
        "monument", "ruin", "ruins", "ancient", "roman", "romans", "archaeological",
        "amphitheatre", "amphitheater", "castle", "fort", "fortress", "kasbah",
        "ribat", "mosque", "historic", "historical", "heritage", "landmark",
    ],
    "nature": [
        "nature", "natural", "national park", "park", "desert", "oasis", "mountain",
        "lake", "hiking", "forest", "sahara", "wildlife", "canyon", "waterfall",
    ],
    "cultural": [
        "cultural", "culture", "medina", "souk", "souq", "village", "festival",
        "tradition", "traditional",
    ],
    "accommodation": [
        "hotel", "accommodation", "resort", "guest house", "guesthouse",
        "lodging", "hostel", "where to stay", "place to stay", "places to stay",
    ],
    "museum": ["museum", "gallery", "exhibition"],
    "beach": [
        "beach", "seaside", "coast", "coastline", "shore", "swim", "swimming",
        "sandy", "seashore",
    ],
}

BEST_RE = re.compile(
    r"\b(best|top|popular|famous|must see|must visit|highest rated|top rated|"
    r"recommended|greatest|finest)\b"
)


# Region words -> region names stored in the DB. Order matters: the most specific
# phrases come first, so "north west" is not read as "north".
NORTH = ["North", "North West", "Greater Tunis", "Cap Bon"]
SOUTH = ["South", "South East", "South West"]
# not a Tunisian region: "north africa", "north of sousse", "south of france"
_REGION_END = (
    r"(?:ern)?\b(?!\s+(?:africa|african|america|american|korea|korean|pole)\b)"
    r"(?!\s+of\s+(?!tunisia\b|the\s+country\b))"
)
REGION_PATTERNS: list[tuple[re.Pattern, list[str]]] = [
    (re.compile(r"\bgreater\s+tunis\b"), ["Greater Tunis"]),
    (re.compile(r"\bcap\s+bon\b"), ["Cap Bon"]),
    (re.compile(r"\bsahel\b"), ["Sahel"]),
    (re.compile(r"\bcentral\s+(?:tunisia|region)\b"), ["Central"]),
    (re.compile(r"\b(?:center|centre|middle)\s+of\s+(?:tunisia|the\s+country)\b"), ["Central"]),
    (re.compile(r"\bnorth\s?west" + _REGION_END), ["North West"]),
    (re.compile(r"\bnorth\s?east" + _REGION_END), ["North", "Greater Tunis", "Cap Bon"]),
    (re.compile(r"\bsouth\s?west" + _REGION_END), ["South West"]),
    (re.compile(r"\bsouth\s?east" + _REGION_END), ["South East"]),
    (re.compile(r"\bnorth" + _REGION_END), NORTH),
    (re.compile(r"\bsouth" + _REGION_END), SOUTH),
]

# What the words just before a city/region say about it (matched at the end of the prefix).
_ARTICLE = r"(?:\s+the)?(?:\s+(?:city|region|area)\s+of)?\s*$"
EXCLUDED_BEFORE = re.compile(
    r"\b(?:(?<!why )not(?:\s+(?:in|at|inside|within|from|near|around|close\s+to))?"
    r"|outside(?:\s+of)?|except(?:\s+(?:for|in))?|excluding|other\s+than|apart\s+from"
    r"|besides|away\s+from|(?:anywhere|everywhere)\s+but|avoid|skip"
    r"|don\s?t\s+want(?:\s+to\s+(?:visit|see|go\s+to|be\s+in|stay\s+in))?)" + _ARTICLE
)
NEAR_BEFORE = re.compile(
    r"\b(?:near|around|close\s+to|nearby|next\s+to|not\s+far\s+from|outside(?:\s+of)?"
    r"|surrounding|surroundings\s+of)" + _ARTICLE
)
# "I am in Sousse": where the user is, not necessarily where they want to go
LOCATED_BEFORE = re.compile(
    r"\b(?:i\s+am|i\s?m|we\s+are|we\s+re|(?:i|we)\s+(?:live|stay)|staying|based)"
    r"(?:\s+(?:currently|now|already|staying|based|living))*\s+in" + _ARTICLE
)
NEARBY_ANYWHERE = re.compile(
    r"\b(?:near\s?by|near\s+(?:me|here)|around\s+(?:me|here)|close\s+by|close\s+to\s+me"
    r"|in\s+the\s+area|surroundings)\b"
)
SIMILAR_BEFORE = re.compile(r"\b(?:similar\s+to|like|same\s+as)(?:\s+the)?\s*$")

_NUMBERS = {"one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_NUMBER = r"(one|single|two|three|four|five|[1-5])"
_NOT_A_COUNT = (
    r"(?!\s+(?:of|or|and|days?|nights?|weeks?|hours?|stars?|km|people|persons?|kids?"
    r"|children|adults?|friends?)\b)"
)
LIMIT_PATTERNS = [
    re.compile(rf"\b(?:just|only)\s+(?:a\s+)?{_NUMBER}\b{_NOT_A_COUNT}"),
    re.compile(
        rf"\b{_NUMBER}\b{_NOT_A_COUNT}\s+(?:\w+\s+){{0,2}}?(?:places?|spots?|sites?|beach(?:es)?"
        r"|museums?|monuments?|hotels?|parks?|ruins?|destinations?|attractions?)\b"
    ),
    re.compile(r"\b(one)\s+(?:in|for|from|per|near)\b"),
]

FOLLOW_UP_RE = re.compile(
    r"^(?:and|or|but|also|then|ok|okay|what\s+about|how\s+about)\b"
    r"|\b(?:ones|others?|another|more|else|cheaper|closer|quieter|those|these|them|it|same"
    r"|that\s+one|this\s+one)\b"
    r"|(?<!\bis )(?<!\bare )\bthere\b"
)

MAX_PARTS = 6


@dataclass
class SearchPart:
    """One search to run: "one in the south and one in the north" makes two."""

    cities: list[str] = field(default_factory=list)      # hard filter ("in Sousse")
    nearby: list[str] = field(default_factory=list)      # area around a city ("near Tunis")
    regions: list[str] = field(default_factory=list)     # hard filter, DB region names
    categories: list[str] = field(default_factory=list)
    text: str = ""                                       # what gets embedded
    label: str = ""                                      # "south", "Sousse" (split requests)


@dataclass
class ParsedQuery:
    cities: list[str] = field(default_factory=list)
    nearby: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    wants_best: bool = False
    regions: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)          # cities never to return
    excluded_regions: list[str] = field(default_factory=list)
    limit: int | None = None                                   # "just one" -> 1 (per part)
    parts: list[SearchPart] = field(default_factory=list)      # always at least one

    @property
    def has_filters(self) -> bool:
        return bool(self.cities or self.nearby or self.regions or self.categories)


def _word_pattern(phrase: str) -> re.Pattern:
    # optional plural ("beach"/"beaches", "ruin"/"ruins")
    return re.compile(rf"\b{re.escape(phrase)}(?:s|es)?\b")


def detect_categories(query_norm: str, known_categories: list[str]) -> list[str]:
    found: list[str] = []
    for category, words in CATEGORY_WORDS.items():
        if category not in known_categories:
            continue
        if any(_word_pattern(normalize(w)).search(query_norm) for w in words):
            found.append(category)
    return found


def detect_limit(query_norm: str) -> int | None:
    """How many places the user asked for ("just one", "3 beaches"), if they said."""
    for pattern in LIMIT_PATTERNS:
        match = pattern.search(query_norm)
        if match:
            word = match.group(1)
            return _NUMBERS.get(word) or int(word)
    return None


def is_follow_up(message: str) -> bool:
    """True for messages that only make sense after the previous one ("cheaper ones?")."""
    message_norm = normalize(message)
    return len(message_norm.split()) <= 2 or bool(FOLLOW_UP_RE.search(message_norm))


# ---------------------------------------------------------------------------
# Tagging: every place name, region and city in the question becomes one token
# ("zcity3"), whatever its spelling, so the rules above stay simple.
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"\bz(city|region|name)(\d+)\b")


def _close_multi_word(window: list[str], parts: list[str]) -> bool:
    """A misspelling of a multi-word city: same word count, at most one word differs,
    and that word starts with the same letter and is close ("sayed" ~ "said", but not
    "hadid" ~ "said": typos rarely change the first letter)."""
    if any(_TOKEN.fullmatch(w) for w in window):
        return False
    different = [(w, p) for w, p in zip(window, parts) if w != p]
    if len(different) != 1:
        return False
    word, part = different[0]
    return (
        word[0] == part[0]
        and difflib.SequenceMatcher(None, word, part).ratio() >= 0.6
        and difflib.SequenceMatcher(None, " ".join(window), " ".join(parts)).ratio() >= 0.85
    )


def build_place_index(
    places: Iterable[tuple[str, str]], known_cities: list[str]
) -> dict[str, set[str]]:
    """Names that contain a city name ("Tunis Science City") -> cities they are really in."""
    city_names = [normalize(c) for c in known_cities]
    index: dict[str, set[str]] = {}
    for name, city in places:
        name_norm = normalize(name)
        if name_norm not in city_names and any(
            f" {c} " in f" {name_norm} " for c in city_names
        ):
            index.setdefault(name_norm, set()).add(city)
    return index


@dataclass
class _Mention:
    token: str
    kind: str          # "city" or "region"
    values: list[str]  # the city, or the DB regions
    label: str
    start: int
    end: int
    excluded: bool = False
    near: bool = False
    located: bool = False


class _Tagged:
    """A normalized question with its names replaced by tokens."""

    def __init__(self, query_norm: str, known_cities: list[str], place_index: dict[str, set[str]]):
        self.known_cities = known_cities
        self.values: dict[str, tuple[list[str], str]] = {}  # token -> (values, words)
        self.text = query_norm
        self._tag_place_names(place_index)
        self._tag_regions()
        self._tag_cities()

    def _token(self, kind: str, values: list[str], words: str) -> str:
        for token, (known, _) in self.values.items():
            if token.startswith(f"z{kind}") and known == values:
                return token
        token = f"z{kind}{len(self.values)}"
        self.values[token] = (values, words)
        return token

    def _tag_place_names(self, place_index: dict[str, set[str]]) -> None:
        """Hide names whose city word is misleading: "Tunis Science City" is in Ariana,
        and "similar to X" does not ask for X's city."""
        for name in sorted(place_index, key=len, reverse=True):
            match = re.search(rf"\b{re.escape(name)}\b", self.text)
            if not match:
                continue
            real_cities = place_index[name]
            elsewhere = not any(f" {normalize(c)} " in f" {name} " for c in real_cities)
            # "hotel tunis" reads as "a hotel in Tunis", so a final city word still counts
            ends_with_city = any(
                name.endswith(f" {normalize(c)}") for c in self.known_cities
            )
            if SIMILAR_BEFORE.search(self.text[: match.start()]) or (
                elsewhere and not ends_with_city
            ):
                token = self._token("name", [name], name)
                self.text = self.text[: match.start()] + token + self.text[match.end() :]

    def _tag_regions(self) -> None:
        for pattern, regions in REGION_PATTERNS:
            self.text = pattern.sub(
                lambda m, r=regions: self._token("region", r, m.group(0)), self.text
            )
        # a bare "in the center" is usually a city centre: only a region next to another one
        if "zregion" in self.text:
            self.text = re.sub(
                r"(?<=\bin )(the )?(?:center|centre)\b(?!\s+of\b)",
                lambda m: (m.group(1) or "") + self._token("region", ["Central"], "center"),
                self.text,
            )

    def _tag_cities(self) -> None:
        names = {normalize(c): c for c in self.known_cities}
        single_words = [n for n in names if " " not in n and len(n) >= 5]
        for alias, city in CITY_ALIASES.items():
            if city in self.known_cities:
                names.setdefault(normalize(alias), city)

        # 1) exact (whole-word) city names and aliases, longest first
        for name in sorted(names, key=len, reverse=True):
            city = names[name]
            self.text = re.sub(
                rf"\b{re.escape(name)}\b",
                lambda m, c=city: self._token("city", [c], normalize(c)),
                self.text,
            )

        # 2) light spelling tolerance for single-word cities (tokens of 5+ letters)
        words = self.text.split()
        for i, word in enumerate(words):
            if len(word) < 5 or word in FUZZY_STOPWORDS or _TOKEN.fullmatch(word):
                continue
            match = difflib.get_close_matches(word, single_words, n=1, cutoff=0.85)
            if match:
                city = names[match[0]]
                words[i] = self._token("city", [city], normalize(city))

        # 3) the same for multi-word cities ("sidi bou sayed" -> Sidi Bou Said)
        multi_words = [n for n in names if " " in n and len(n) >= 8]
        i = 0
        while i < len(words):
            city = None
            for name in multi_words:
                parts = name.split()
                window = words[i : i + len(parts)]
                if len(window) == len(parts) and _close_multi_word(window, parts):
                    city = names[name]
                    break
            if city:
                words[i : i + len(city.split())] = [
                    self._token("city", [city], normalize(city))
                ]
            i += 1
        self.text = " ".join(words)

    def mentions(self) -> list[_Mention]:
        found: list[_Mention] = []
        for match in _TOKEN.finditer(self.text):
            token, kind = match.group(0), match.group(1)
            if kind == "name":
                continue
            values, words = self.values[token]
            mention = _Mention(
                token, kind, values, values[0] if kind == "city" else words,
                match.start(), match.end(),
            )
            before = self.text[: match.start()]
            mention.excluded = bool(EXCLUDED_BEFORE.search(before))
            mention.near = bool(NEAR_BEFORE.search(before))
            mention.located = bool(LOCATED_BEFORE.search(before))
            # "not in Sousse or Monastir": the second city follows the first one's rule
            if found and re.fullmatch(
                r"\s+(?:(?:or|and|nor)\s+)?", self.text[found[-1].end : match.start()]
            ):
                mention.excluded = mention.excluded or found[-1].excluded
                mention.near = mention.near or found[-1].near
            found.append(mention)
        return found

    def words(self, drop: set[str] = frozenset()) -> str:
        """The question in words again, without the tokens in `drop`."""
        text = _TOKEN.sub(
            lambda m: "" if m.group(0) in drop else self.values[m.group(0)][1], self.text
        )
        return " ".join(text.split())


def _unique(items: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _should_split(tagged: str, areas: list[_Mention]) -> bool:
    if not 2 <= len({a.token for a in areas}) <= MAX_PARTS:
        return False
    between = tagged[areas[0].end : areas[-1].start]
    return bool(
        re.search(r"\b(?:each|both|respectively)\b", tagged)
        or re.search(r"\b(?:and|then|also|plus)\b", between)
    )


def _part_categories(
    tagged: str, areas: list[_Mention], categories: list[str], known: list[str]
) -> list[list[str]]:
    """Categories per area: "a beach in Sousse and a museum in Tunis"."""
    if len(categories) > 1:
        starts = [0] + [a.end for a in areas[:-1]]
        before = [detect_categories(tagged[s : a.start], known) for s, a in zip(starts, areas)]
        if all(before):
            return before
        ends = [a.start for a in areas[1:]] + [len(tagged)]
        after = [detect_categories(tagged[a.end : e], known) for a, e in zip(areas, ends)]
        if all(after):
            return after
    return [categories] * len(areas)


def parse_query(
    query: str,
    known_cities: list[str],
    known_categories: list[str],
    place_index: dict[str, set[str]] | None = None,
) -> ParsedQuery:
    query_norm = normalize(query)
    tagged = _Tagged(query_norm, known_cities, place_index or {})
    mentions = tagged.mentions()
    categories = detect_categories(query_norm, known_categories)

    excluded = _unique(v for m in mentions if m.excluded and m.kind == "city" for v in m.values)
    excluded_regions = _unique(
        v for m in mentions if m.excluded and m.kind == "region" for v in m.values
    )

    # "near Tunis" means the surroundings too (Carthage, Dougga...), so it must not become a
    # hard city filter. "Outside Sousse" is near Sousse and also excludes it.
    areas: list[_Mention] = []
    for m in mentions:
        if m.kind == "region":
            wanted = not m.excluded and not m.located
        else:
            wanted = m.near or (not m.excluded and not m.located and m.values[0] not in excluded)
        if wanted and m.token not in {a.token for a in areas}:
            areas.append(m)

    # "I am in Sousse" only says where the user is. It becomes the search area when nothing
    # else does, as a "near" area if they ask for places nearby or not in that city.
    located = next((m for m in mentions if m.located), None)
    if located and not areas:
        if located.kind == "city" and (
            located.values[0] in excluded or NEARBY_ANYWHERE.search(tagged.text)
        ):
            located.near = True
        areas = [located]

    def part(members: list[_Mention], part_categories: list[str], label: str = "") -> SearchPart:
        cities = [m.values[0] for m in members if m.kind == "city" and not m.near]
        nearby = [m.values[0] for m in members if m.kind == "city" and m.near]
        regions = _unique(v for m in members if m.kind == "region" for v in m.values)
        # Area words are dropped when the filter or the distance already handles them:
        # otherwise places with "Sousse" or "Nord" in their name win on text alone.
        drop = {m.token for m in mentions if m not in members or m.near or m.kind == "region"}
        drop -= {m.token for m in members if m.kind == "city" and not m.near}
        return SearchPart(
            cities=cities,
            nearby=nearby,
            regions=regions,
            categories=part_categories,
            text=tagged.words(drop) if drop else query,
            label=label,
        )

    if _should_split(tagged.text, areas):
        per_area = _part_categories(tagged.text, areas, categories, known_categories)
        parts = [
            part([a], cats, f"near {a.label}" if a.near else a.label)
            for a, cats in zip(areas, per_area)
        ]
    else:
        parts = [part(areas, categories)]

    return ParsedQuery(
        cities=[c for p in parts for c in p.cities],
        nearby=[c for p in parts for c in p.nearby],
        regions=_unique(r for p in parts for r in p.regions),
        categories=categories,
        wants_best=bool(BEST_RE.search(query_norm)),
        excluded=excluded,
        excluded_regions=excluded_regions,
        limit=detect_limit(query_norm),
        parts=parts,
    )
