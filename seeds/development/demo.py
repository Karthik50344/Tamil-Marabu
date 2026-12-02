"""Development-only fixtures. Everything is marked content_origin='demo' (a DB constraint makes such rows
unpublishable) and uses obviously fake placeholder text. NEVER real or invented literature."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.content.models import TextVersion
from app.modules.literature.models import LiterarySection, LiteraryUnit, LiteraryWork
from app.utils.text import sha256_text

PLACEHOLDER = "[DEMO PLACEHOLDER – not real literature]"


async def seed_demo(session: AsyncSession) -> dict[str, int]:
    if (await session.execute(select(LiteraryWork.id).where(LiteraryWork.slug == "demo-work"))).first():
        return {"works": 0}
    w = LiteraryWork(slug="demo-work", title_ta="டெமோ நூல் (மாதிரி)", title_en="Demo Work (illustrative)", content_origin="demo",
                     publication_status="draft", verification_status="needs_review", work_type="poem_collection",
                     short_description_en="Illustrative development fixture. Not real literature.")
    session.add(w)
    await session.flush()
    s = LiterarySection(work_id=w.id, sequence=1, title_ta="மாதிரிப் பிரிவு", title_en="Demo Section", content_origin="demo")
    session.add(s)
    await session.flush()
    for i in range(1, 4):
        u = LiteraryUnit(work_id=w.id, section_id=s.id, sequence=i, unit_number=str(i), unit_type="verse", content_origin="demo")
        session.add(u)
        await session.flush()
        text = f"{PLACEHOLDER} {i}"
        session.add(TextVersion(unit_id=u.id, original_text=text, original_text_sha256=sha256_text(text), content_origin="demo", is_primary=True))
    await session.flush()
    return {"works": 1, "units": 3}
