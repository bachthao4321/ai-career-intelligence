"""Country of a listing, inferred from its free-text location.

Sources write locations in their own language and format ("Stockholm, Stockholms län,
Sverige", "Thành phố Hồ Chí Minh", "Hanoi, Vietnam", "Worldwide"), so each country is a
case-insensitive PostgreSQL regular expression over `jobs.location`. A listing whose
location names no known place matches no country.
"""

from typing import Literal

Country = Literal["vn", "se", "intl"]

COUNTRY_PATTERNS: dict[Country, str] = {
    "vn": (
        r"viet ?nam|việt nam|h[oồ] ch[ií] minh|h[aà] ?n[oộ]i|đà nẵng|da nang|"
        r"(^|[[:space:],;])vn($|[[:space:],;])"
    ),
    "se": r"sverige|sweden",
    # Remote listings open to whole regions rather than one country.
    "intl": r"\m(worldwide|anywhere|global|europe|emea|americas|latam|apac|usa)\M",
}
