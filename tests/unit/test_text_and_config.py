import unicodedata

import pytest

from app.core.config import Settings
from app.utils.text import SearchNormalizer, slugify

N = SearchNormalizer()


def test_nfc_composes_tamil_vowel_signs():
    decomposed = "கெ" + "\u0bbe"  # KA + vowel sign E + AA  => should compose to KO (கொ)
    assert N(decomposed) == N("கொ") == "கொ"


def test_zero_width_and_punctuation_removed_but_marks_kept():
    assert N("திருக்\u200dகுறள்!") == "திருக்குறள்"
    assert N("அகர, முதல… எழுத்து") == "அகர முதல எழுத்து"
    assert "்" in N("தமிழ்")  # pulli (virama) must survive


def test_tamil_digits_fold_to_ascii_for_numbers():
    assert N("குறள் ௧௨௩") == "குறள் 123"


def test_mixed_tamil_english_and_case():
    assert N("Thirukkural திருக்குறள் 1") == "thirukkural திருக்குறள் 1"
    assert N("Café") == "cafe"


def test_empty_and_none():
    assert N(None) == "" and N("   ") == ""


def test_normalization_is_search_only_never_mutates_input():
    original = "அகர முதல எழுத்தெல்லாம் ஆதி\nபகவன் முதற்றே உலகு"
    copy = str(original)
    N(original)
    assert original == copy and "\n" in original


def test_configurable_flags():
    assert SearchNormalizer(fold_tamil_digits=False)("௧") == "௧"
    assert SearchNormalizer(strip_punctuation=False)("a,b") == "a,b"


def test_slugify():
    assert slugify("Test Work: Part 1!") == "test-work-part-1"
    assert slugify("திருக்குறள்") == ""  # Tamil-only titles need an explicit slug


def test_settings_reject_unsafe_production():
    base = dict(app_env="production", database_url="postgresql+asyncpg://real:secret@db/tm", jwt_secret_key="x" * 40, log_format="json")
    with pytest.raises(ValueError, match="DEBUG"):
        Settings(**base, debug=True)
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(**{**base, "jwt_secret_key": "replace-with-a-secure-random-secret"})
    with pytest.raises(ValueError, match="placeholder"):
        Settings(**{**base, "database_url": "postgresql+asyncpg://user:password@localhost/tm"})
    with pytest.raises(ValueError, match="CORS"):
        Settings(**base, cors_origins=["*"])
    assert Settings(**base).is_production


def test_cors_origins_parsed_from_comma_string():
    s = Settings(jwt_secret_key="k" * 20, cors_origins="http://a.test, http://b.test")
    assert s.cors_origins == ["http://a.test", "http://b.test"]
