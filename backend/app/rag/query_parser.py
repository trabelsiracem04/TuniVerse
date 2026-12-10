"""Detect cities, categories and "best" intent in a user question.

Design (docs/RAG_Design_Decisions.md, section 2):
- Cities are matched against the city names stored in the DB, with accent/case
  insensitivity, a few aliases and light spelling tolerance (Jerba -> Djerba).
- Categories use a tiny hand-written word list.
- Anything not matched is left to semantic (vector) search.
- Two cities (or two categories) are OR'd inside their own type; city and
  category are AND'd by the retriever.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field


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


NEAR_WORDS = r"(?:near|around|close to|nearby|next to|outside|surrounding)"


@dataclass
class ParsedQuery:
    cities: list[str] = field(default_factory=list)      # hard filter ("in Sousse")
    nearby: list[str] = field(default_factory=list)      # soft hint ("near Tunis"): no filter
    categories: list[str] = field(default_factory=list)
    wants_best: bool = False


def _word_pattern(phrase: str) -> re.Pattern:
    # optional plural ("beach"/"beaches", "ruin"/"ruins")
    return re.compile(rf"\b{re.escape(phrase)}(?:s|es)?\b")


def detect_cities(query_norm: str, known_cities: list[str]) -> list[str]:
    found: list[str] = []
    known_by_norm = {normalize(c): c for c in known_cities}

    def add(city: str) -> None:
        if city in known_cities and city not in found:
            found.append(city)

    # 1) exact (whole-word) city names, then aliases
    for norm_name, city in known_by_norm.items():
        if re.search(rf"\b{re.escape(norm_name)}\b", query_norm):
            add(city)
    for alias, city in CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(normalize(alias))}\b", query_norm):
            add(city)

    # 2) light spelling tolerance for single-word cities (tokens of 5+ letters)
    single_word_cities = [n for n in known_by_norm if " " not in n and len(n) >= 5]
    for token in query_norm.split():
        if len(token) < 5 or token in FUZZY_STOPWORDS or token in single_word_cities:
            continue
        match = difflib.get_close_matches(token, single_word_cities, n=1, cutoff=0.85)
        if match:
            add(known_by_norm[match[0]])

    return found


def detect_categories(query_norm: str, known_categories: list[str]) -> list[str]:
    found: list[str] = []
    for category, words in CATEGORY_WORDS.items():
        if category not in known_categories:
            continue
        if any(_word_pattern(normalize(w)).search(query_norm) for w in words):
            found.append(category)
    return found


def parse_query(
    query: str, known_cities: list[str], known_categories: list[str]
) -> ParsedQuery:
    query_norm = normalize(query)
    all_cities = detect_cities(query_norm, known_cities)

    # "near Tunis" means the surroundings too (Carthage, Dougga...), so it must not
    # become a hard city filter. The city name still steers the vector search.
    cities, nearby = [], []
    for city in all_cities:
        names = [normalize(city)] + [
            normalize(a) for a, c in CITY_ALIASES.items() if c == city
        ]
        is_near = any(
            re.search(rf"\b{NEAR_WORDS}\s+(?:the\s+)?(?:city\s+of\s+)?{re.escape(n)}\b", query_norm)
            for n in names
        )
        (nearby if is_near else cities).append(city)

    return ParsedQuery(
        cities=cities,
        nearby=nearby,
        categories=detect_categories(query_norm, known_categories),
        wants_best=bool(BEST_RE.search(query_norm)),
    )
