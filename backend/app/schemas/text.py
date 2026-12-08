"""Text cleaning shared by every free-text field the API stores (exercise and programme names, ...)."""
import re
import unicodedata

MAX_RAW_TEXT_LENGTH = 500  # cheap cap before cleaning; the real limits apply afterwards

_WHITESPACE = re.compile(r"\s+")
# Cc: control characters (NUL would make PostgreSQL fail with a 500).
# Cs: lone surrogates (cannot be encoded as UTF-8 for the database).
_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Cs"})
# Invisible characters that would make look-alike duplicates ("Squat" + U+200B) and
# bidirectional controls that can reorder how text is displayed. U+200D (zero width
# joiner) is deliberately allowed: emoji sequences need it.
_INVISIBLE_CHARACTERS = frozenset(
    ["\u200b", "\ufeff"]
    + [chr(code) for code in range(0x202A, 0x202E + 1)]
    + [chr(code) for code in range(0x2066, 0x2069 + 1)]
)


def clean_text(value: str) -> str:
    """NFC-normalize, collapse whitespace runs to one space and trim.

    Unique indexes such as exercises' compare lower(name) only, so "Squat", " Squat " and
    a decomposed "Café" must all be stored in one canonical form for duplicates to be
    caught. Rejects control, invisible and text-direction characters with a ValueError.
    """
    value = _WHITESPACE.sub(" ", unicodedata.normalize("NFC", value)).strip()
    if any(unicodedata.category(char) in _FORBIDDEN_CATEGORIES for char in value):
        raise ValueError("Must not contain control characters")
    if any(char in _INVISIBLE_CHARACTERS for char in value):
        raise ValueError("Must not contain invisible or text-direction characters")
    return value
