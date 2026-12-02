"""Literary periods are seeded by NAME ONLY. No dates are invented: dating is scholarly, disputed and must be
entered later with citations (dating_certainty stays 'uncertain')."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.taxonomy.models import Genre, LiteraryPeriod

NOTE = "Dates intentionally not seeded: they are scholarly estimates and disputed. Enter them with citations."
PERIODS = [
    ("sangam-period", "சங்க காலம்", "Sangam Period"),
    ("post-sangam-period", "சங்கம் மருவிய காலம்", "Post-Sangam Period"),
    ("pallava-bhakti-period", "பல்லவர் காலம் (பக்தி இயக்கம்)", "Pallava / Bhakti Period"),
    ("chola-period", "சோழர் காலம்", "Chola Period"),
    ("later-medieval-period", "பிற்கால இடைக்காலம்", "Later Medieval Period"),
    ("modern-period", "நவீன காலம்", "Modern Period"),
]
GENRES = [
    ("akam", "அகம்", "Akam (interior / love poetry)"),
    ("puram", "புறம்", "Puram (exterior / public poetry)"),
    ("didactic", "அறநூல்", "Didactic / ethical"),
    ("epic", "காப்பியம்", "Epic"),
    ("devotional", "பக்தி", "Devotional"),
    ("grammar", "இலக்கணம்", "Grammar"),
]


async def seed_periods(session: AsyncSession) -> int:
    existing = set((await session.execute(select(LiteraryPeriod.slug))).scalars())
    n = 0
    for i, (slug, ta, en) in enumerate(PERIODS, start=1):
        if slug not in existing:
            session.add(LiteraryPeriod(slug=slug, name_ta=ta, name_en=en, sort_order=i, dating_certainty="uncertain", dating_notes=NOTE))
            n += 1
    await session.flush()
    return n


async def seed_genres(session: AsyncSession) -> int:
    existing = set((await session.execute(select(Genre.slug))).scalars())
    n = 0
    for slug, ta, en in GENRES:
        if slug not in existing:
            session.add(Genre(slug=slug, name_ta=ta, name_en=en))
            n += 1
    await session.flush()
    return n
