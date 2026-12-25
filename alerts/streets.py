"""Matches a street the way people type it against GWP's free-text notices."""

import re
from functools import lru_cache

GENERIC_WORDS = set(
    "ქუჩა ქუჩის ქუჩაზე ქუჩები გამზირი გამზირის გამზირზე გამზ შესახვევი შესახვევის შეს "
    "ჩიხი ჩიხის მოედანი მოედნის მიკრორაიონი მიკრორაიონის მკრ კვარტალი კვარტლის კორპუსი "
    "კორპ ბინა სახლი დასახლება დასახლების".split()
)
MAX_LENGTH = 60


def clean(street: str) -> str:
    kept = re.sub(r"[^ა-ჰ0-9 .\-]", " ", street.lower())
    return " ".join(kept.split())[:MAX_LENGTH].strip()


def name_words(street: str) -> list[str]:
    words = re.findall(r"[ა-ჰ]+", street.lower())
    return [w for w in words if len(w) >= 3 and w not in GENERIC_WORDS]


def _word_pattern(word: str) -> str:
    """Accepts any case ending: წერეთელი also finds წერეთლის."""
    stem = word
    for ending in ("ის", "ას", "ს", "ი", "ა", "ე"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            stem = word[: -len(ending)]
            break
    dropped_vowel = re.fullmatch(r"(.{2,})([აეო])([ლრნმ])", stem)
    if dropped_vowel:
        start, vowel, last = dropped_vowel.groups()
        stem = f"{start}{vowel}?{last}"
    return rf"{stem}\w{{0,3}}(?!\w)"


@lru_cache(maxsize=None)
def _street_pattern(street: str) -> re.Pattern | None:
    words = name_words(street)
    if not words:
        return None
    *first_names, surname = words
    surname = _word_pattern(surname)
    if not first_names:
        return re.compile(rf"(?<!\w){surname}")

    # GWP writes "რამაზ ჩხიკვაძის", "რ.ჩხიკვაძის" or just "ჩხიკვაძის" for one street.
    names = "".join(
        rf"(?:{_word_pattern(n)}|{n[0]}\w{{0,3}}\.)[\s.\-–]*" for n in first_names
    )
    unnamed = r"(?:^|[,;:()\d\n]|(?<!\w)(?:და|ქუჩ\w*|ქ\.|გამზირ\w*))\s*"
    return re.compile(rf"(?<!\w){names}{surname}|{unnamed}{surname}")


def mentions(text: str, street: str) -> bool:
    pattern = _street_pattern(street)
    return bool(pattern and pattern.search(text.lower()))
