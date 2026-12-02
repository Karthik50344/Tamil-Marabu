"""Text utilities. Search normalization NEVER replaces or alters stored literary text."""
import re
import unicodedata
from dataclasses import dataclass

ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
TAMIL_DIGITS = {ord(c): str(i) for i, c in enumerate("௦௧௨௩௪௫௬௭௮௯")}
_WS = re.compile(r"\s+")
_SLUG_BAD = re.compile(r"[^a-z0-9]+")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@dataclass(frozen=True)
class SearchNormalizer:
    """Configurable normalization used only to build/query search representations."""
    strip_zero_width: bool = True
    casefold: bool = True
    strip_punctuation: bool = True
    fold_tamil_digits: bool = True
    strip_latin_diacritics: bool = True

    def __call__(self, text: str | None) -> str:
        if not text:
            return ""
        t = unicodedata.normalize("NFC", text)  # composes Tamil vowel signs (e.g. U+0BC6+0BBE -> U+0BCA)
        if self.strip_zero_width:
            t = t.translate(ZERO_WIDTH)
        if self.fold_tamil_digits:
            t = t.translate(TAMIL_DIGITS)
        if self.strip_latin_diacritics:
            t = _strip_latin_marks(t)
        if self.casefold:
            t = t.casefold()
        if self.strip_punctuation:
            # keep letters, combining marks (Tamil vowel signs / pulli), numbers; everything else becomes a space
            t = "".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in t)
        return _WS.sub(" ", t).strip()


def _strip_latin_marks(t: str) -> str:
    out = []
    for ch in t:
        if ord(ch) < 0x250:  # only touch Latin-range characters; never Tamil marks
            d = unicodedata.normalize("NFD", ch)
            out.append("".join(c for c in d if unicodedata.category(c) != "Mn"))
        else:
            out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def get_normalizer() -> SearchNormalizer:
    from app.core.config import get_settings
    return SearchNormalizer(fold_tamil_digits=get_settings().search_fold_tamil_digits)


def normalize_search(text: str | None) -> str:
    return get_normalizer()(text)


def slugify(value: str) -> str:
    """ASCII slug. Tamil-only titles must be given an explicit slug."""
    t = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return _SLUG_BAD.sub("-", t).strip("-")[:160]


def normalize_email(email: str) -> str:
    return unicodedata.normalize("NFKC", email).strip().lower()


def sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
