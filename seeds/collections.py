"""Reference metadata only: collection names, work titles and classification. NO literary text, translations,
authors, dates or citations are seeded. Seeded works are drafts flagged `awaiting_source` so they can never appear
publicly until editors add real, sourced content and take them through review."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.literature.models import CollectionWork, LiteraryCollection, LiteraryWork, WorkCategory
from app.modules.taxonomy.models import LiteratureCategory

# (slug, Tamil, English, content_status). content_status is 'complete' unless it is widely documented that
# the work survives only in part; everything stays 'awaiting_source' for editorial verification.
GROUPS = [
    ("ettuthogai", "எட்டுத்தொகை", "Ettuthogai", "sangam-literature", [
        ("ainkurunuru", "ஐங்குறுநூறு", "Ainkurunuru", "complete"),
        ("akananuru", "அகநானூறு", "Akananuru", "complete"),
        ("purananuru", "புறநானூறு", "Purananuru", "complete"),
        ("kuruntokai", "குறுந்தொகை", "Kuruntokai", "complete"),
        ("natrinai", "நற்றிணை", "Natrinai", "complete"),
        ("paripadal", "பரிபாடல்", "Paripadal", "partial"),
        ("kalithogai", "கலித்தொகை", "Kalithogai", "complete"),
        ("pathitrupathu", "பதிற்றுப்பத்து", "Pathitrupathu", "partial"),
    ]),
    ("pathuppattu", "பத்துப்பாட்டு", "Pathuppattu", "sangam-literature", [
        ("tirumurukarruppatai", "திருமுருகாற்றுப்படை", "Tirumurukarruppatai", "complete"),
        ("porunararruppatai", "பொருநராற்றுப்படை", "Porunararruppatai", "complete"),
        ("sirupanarruppatai", "சிறுபாணாற்றுப்படை", "Sirupanarruppatai", "complete"),
        ("perumpanarruppatai", "பெரும்பாணாற்றுப்படை", "Perumpanarruppatai", "complete"),
        ("mullaippattu", "முல்லைப்பாட்டு", "Mullaippattu", "complete"),
        ("maduraikkanchi", "மதுரைக்காஞ்சி", "Maduraikkanchi", "complete"),
        ("nedunalvadai", "நெடுநல்வாடை", "Nedunalvadai", "complete"),
        ("kurinjippattu", "குறிஞ்சிப்பாட்டு", "Kurinjippattu", "complete"),
        ("pattinappalai", "பட்டினப்பாலை", "Pattinappalai", "complete"),
        ("malaipadukadam", "மலைபடுகடாம்", "Malaipadukadam", "complete"),
    ]),
    ("pathinenkilkanakku", "பதினெண்கீழ்க்கணக்கு", "Pathinenkilkanakku", "pathinenkilkanakku", [
        ("thirukkural", "திருக்குறள்", "Thirukkural", "complete"),
        ("naladiyar", "நாலடியார்", "Naladiyar", "complete"),
        ("inna-narpathu", "இன்னா நாற்பது", "Inna Narpathu", "complete"),
        ("iniyavai-narpathu", "இனியவை நாற்பது", "Iniyavai Narpathu", "complete"),
        ("pazhamozhi-nanuru", "பழமொழி நானூறு", "Pazhamozhi Nanuru", "complete"),
        ("nanmanikkadigai", "நான்மணிக்கடிகை", "Nanmanikkadigai", "complete"),
        ("thirikadugam", "திரிகடுகம்", "Thirikadugam", "complete"),
        ("acharakkovai", "ஆசாரக்கோவை", "Acharakkovai", "complete"),
        ("kar-narpathu", "கார் நாற்பது", "Kar Narpathu", "complete"),
        ("kalavazhi-narpathu", "களவழி நாற்பது", "Kalavazhi Narpathu", "complete"),
        ("ainthinai-aimpathu", "ஐந்திணை ஐம்பது", "Ainthinai Aimpathu", "complete"),
        ("ainthinai-ezhupathu", "ஐந்திணை எழுபது", "Ainthinai Ezhupathu", "complete"),
        ("thinai-mozhi-aimpathu", "திணைமொழி ஐம்பது", "Thinai Mozhi Aimpathu", "complete"),
        ("thinai-maalai-nootraimbathu", "திணைமாலை நூற்றைம்பது", "Thinai Maalai Nootraimbathu", "complete"),
        ("kainnilai", "கைந்நிலை", "Kainnilai", "complete"),
        ("elathi", "ஏலாதி", "Elathi", "complete"),
        ("sirupanchamulam", "சிறுபஞ்சமூலம்", "Sirupanchamulam", "complete"),
        ("muthumozhikkanchi", "முதுமொழிக்காஞ்சி", "Muthumozhikkanchi", "complete"),
    ]),
    ("five-great-epics", "ஐம்பெருங்காப்பியங்கள்", "Five Great Epics", "five-great-epics", [
        ("silappathikaram", "சிலப்பதிகாரம்", "Silappathikaram", "complete"),
        ("manimekalai", "மணிமேகலை", "Manimekalai", "complete"),
        ("civaka-cintamani", "சீவக சிந்தாமணி", "Civaka Cintamani", "complete"),
        ("valayapathi", "வளையாபதி", "Valayapathi", "fragmentary"),
        ("kundalakesi", "குண்டலகேசி", "Kundalakesi", "fragmentary"),
    ]),
    ("five-minor-epics", "ஐஞ்சிறுங்காப்பியங்கள்", "Five Minor Epics", "five-minor-epics", [
        ("sulamani", "சூளாமணி", "Sulamani", "complete"),
        ("neelakesi", "நீலகேசி", "Neelakesi", "complete"),
        ("udayana-kumara-kaviyam", "உதயணகுமார காவியம்", "Udayana Kumara Kaviyam", "complete"),
        ("nagakumara-kaviyam", "நாககுமார காவியம்", "Nagakumara Kaviyam", "complete"),
        ("yasodhara-kaviyam", "யசோதர காவியம்", "Yasodhara Kaviyam", "complete"),
    ]),
]
# Work types are only set where uncontroversial.
WORK_TYPE_BY_CATEGORY = {"five-great-epics": "epic", "five-minor-epics": "epic", "pathinenkilkanakku": "didactic_work"}


async def seed_collections(session: AsyncSession) -> dict[str, int]:
    cats = {c.slug: c.id for c in (await session.execute(select(LiteratureCategory))).scalars()}
    existing_cols = {c.slug: c for c in (await session.execute(select(LiteraryCollection))).scalars()}
    existing_works = {w.slug: w for w in (await session.execute(select(LiteraryWork))).scalars()}
    made = {"collections": 0, "works": 0}
    for order, (cslug, cta, cen, cat_slug, works) in enumerate(GROUPS, start=1):
        col = existing_cols.get(cslug)
        if col is None:
            # collection names are reference data; works inside stay unpublished until reviewed
            col = LiteraryCollection(slug=cslug, name_ta=cta, name_en=cen, category_id=cats[cat_slug], sort_order=order,
                                     publication_status="published", verification_status="awaiting_source")
            session.add(col)
            await session.flush()
            made["collections"] += 1
        for seq, (wslug, ta, en, status) in enumerate(works, start=1):
            work = existing_works.get(wslug)
            if work is None:
                work = LiteraryWork(slug=wslug, title_ta=ta, title_en=en, content_status=status, work_type=WORK_TYPE_BY_CATEGORY.get(cat_slug, "poem_collection"),
                                    publication_status="draft", verification_status="awaiting_source", content_origin="editorial")
                session.add(work)
                await session.flush()
                session.add(WorkCategory(work_id=work.id, category_id=cats[cat_slug], is_primary=True))
                existing_works[wslug] = work
                made["works"] += 1
            link = await session.get(CollectionWork, (col.id, work.id))
            if link is None:
                session.add(CollectionWork(collection_id=col.id, work_id=work.id, sequence=seq))
    await session.flush()
    return made
