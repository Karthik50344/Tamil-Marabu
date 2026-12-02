from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import SUPPORTED_LANGUAGES
from app.modules.taxonomy.models import Language, LiteratureCategory

CATEGORIES = [
    ("sangam-literature", "சங்க இலக்கியம்", "Sangam Literature"),
    ("pathinenkilkanakku", "பதினெண்கீழ்க்கணக்கு", "Pathinenkilkanakku"),
    ("five-great-epics", "ஐம்பெருங்காப்பியங்கள்", "Five Great Epics"),
    ("five-minor-epics", "ஐஞ்சிறுங்காப்பியங்கள்", "Five Minor Epics"),
    ("devotional-literature", "பக்தி இலக்கியங்கள்", "Devotional Literature"),
    ("grammar-and-poetics", "இலக்கண இலக்கியங்கள்", "Grammar and Poetics"),
    ("minor-and-medieval-works", "சிற்றிலக்கியங்கள்", "Minor and Medieval Literary Works"),
    ("modern-tamil-literature", "நவீன தமிழ் இலக்கியம்", "Modern Tamil Literature"),
]
NATIVE = {"ta": "தமிழ்", "en": "English"}


async def seed_languages(session: AsyncSession) -> int:
    existing = set((await session.execute(select(Language.code))).scalars())
    n = 0
    for code, name in SUPPORTED_LANGUAGES.items():
        if code not in existing:
            session.add(Language(code=code, name=name, native_name=NATIVE[code]))
            n += 1
    await session.flush()
    return n


async def seed_categories(session: AsyncSession) -> int:
    existing = {c.slug: c for c in (await session.execute(select(LiteratureCategory))).scalars()}
    n = 0
    for i, (slug, ta, en) in enumerate(CATEGORIES, start=1):
        if slug not in existing:
            session.add(LiteratureCategory(slug=slug, name_ta=ta, name_en=en, sort_order=i))
            n += 1
    await session.flush()
    return n
