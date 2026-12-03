import unicodedata

import pytest

from app.core.places import place_spellings


@pytest.mark.parametrize(
    "query",
    ["Hồ Chí Minh", "ho chi minh", "TP. Hồ Chí Minh", "TP.HCM", "Thành phố Hồ Chí Minh",
     "Ho Chi Minh City", "HCMC", "Sài Gòn", "saigon", unicodedata.normalize("NFD", "Hồ Chí Minh")],
)  # fmt: skip
def test_every_way_to_write_ho_chi_minh_city_is_one_place(query: str) -> None:
    assert place_spellings(query) == place_spellings("Hồ Chí Minh")
    assert {"Hồ Chí Minh", "Ho Chi Minh", "HCM"} <= set(place_spellings(query))


def test_other_known_places_and_unknown_text() -> None:
    assert place_spellings("Đà Nẵng") == place_spellings("da nang")
    assert place_spellings("HN") == place_spellings("Hanoi")
    assert place_spellings("goteborg") == place_spellings("Gothenburg")
    # Unknown or partial text is searched exactly as typed.
    assert place_spellings("Cầu Giấy") == ("Cầu Giấy",)
    assert place_spellings("%") == ("%",)
