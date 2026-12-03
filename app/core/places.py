"""Spellings of the same place, so a location filter does not depend on how it is typed.

Employers write one city many ways ("Thành phố Hồ Chí Minh", "HCMC, Vietnam"). A query
naming a known place, with or without accents, searches every spelling; any other text
is searched as typed.
"""

import re
import unicodedata

# Spellings are matched as substrings of `jobs.location`, so each must be unambiguous.
PLACES: tuple[tuple[str, ...], ...] = (
    (
        "Hồ Chí Minh",
        "Ho Chi Minh",
        "HoChiMinh",
        "Ho_Chi_Minh",
        "HCM",
        "Sài Gòn",
        "Saigon",
        "Sai Gon",
    ),
    ("Hà Nội", "Ha Noi", "Hanoi"),
    ("Đà Nẵng", "Da Nang", "Danang"),
    ("Göteborg", "Gothenburg", "Goteborg"),
    ("Malmö", "Malmo"),
    ("Linköping", "Linkoping"),
)
# Accepted as input only: too short or generic to search for inside a location.
INPUT_ALIASES = {"hn": "Hà Nội", "sg": "Hồ Chí Minh", "dn": "Đà Nẵng", "hcmc": "Hồ Chí Minh"}


def place_key(value: str) -> str:
    """Accent-free, lower-case name without a "city" prefix or suffix."""
    plain = unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    plain = " ".join(re.sub(r"[.,\-]", " ", plain).split())
    return re.sub(r"^(?:thanh pho|tp) ?(?=\w)|(?<=\w) city$", "", plain)


_BY_KEY = {place_key(name): names for names in PLACES for name in names}
_BY_KEY |= {alias: _BY_KEY[place_key(name)] for alias, name in INPUT_ALIASES.items()}


def place_spellings(query: str) -> tuple[str, ...]:
    return _BY_KEY.get(place_key(query), (query,))
