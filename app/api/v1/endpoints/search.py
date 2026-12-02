from typing import Annotated

from fastapi import APIRouter, Query

from app.core.exceptions import ValidationFailedError
from app.core.pagination import Pager
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.auth.dependencies import Session
from app.modules.search import service

router = APIRouter(prefix="/search", tags=["Search"], responses=ERROR_RESPONSES)
Q = Annotated[str, Query(min_length=1, max_length=200, description="Tamil, English or mixed query")]
Lang = Annotated[str, Query(pattern="^(ta|en)$", description="Display language for result titles")]
TYPES = {"work", "author", "unit", "glossary"}


@router.get("", response_model=Envelope[dict], summary="Search works, authors, poems and glossary entries (published content only)",
            description="Matches exact titles, alternate titles, author names, poem numbers, original Tamil text and published "
                        "translations. Uses PostgreSQL full-text search plus trigram fuzzy/partial matching on a normalized "
                        "(search-only) representation; results always display the original text.")
async def search(q: Q, session: Session, pager: Pager, language: Lang = "ta", category: str | None = None, period: str | None = None,
                 author: str | None = None, work_type: str | None = None,
                 sort: Annotated[str, Query(pattern="^(relevance|title)$")] = "relevance"):
    r = await service.search(session, q, pager, language=language, sort=sort, category=category, period=period, author=author, work_type=work_type)
    return ok({"results": r["items"], "counts_by_type": r["counts"], "query": r["query"]}, "Search completed", r["meta"])


@router.get("/suggestions", response_model=Envelope[list[dict]], summary="Autocomplete suggestions")
async def suggestions(q: Q, session: Session, language: Lang = "ta", limit: Annotated[int, Query(ge=1, le=20)] = 10):
    return ok(await service.suggestions(session, q, limit, language), "Suggestions retrieved")


@router.get("/advanced", response_model=Envelope[dict], summary="Search with type, number and structural filters")
async def advanced(q: Q, session: Session, pager: Pager, language: Lang = "ta", types: Annotated[str | None, Query(description="Comma list: work,author,unit,glossary")] = None,
                   match: Annotated[str, Query(pattern="^(all|any)$")] = "all", category: str | None = None, period: str | None = None,
                   author: str | None = None, work_type: str | None = None, work: Annotated[str | None, Query(description="Restrict to one work slug")] = None,
                   unit_number: str | None = None, sort: Annotated[str, Query(pattern="^(relevance|title)$")] = "relevance"):
    doc_types = None
    if types:
        doc_types = [t.strip() for t in types.split(",") if t.strip()]
        bad = set(doc_types) - TYPES
        if bad:
            raise ValidationFailedError("Unknown result types", details=sorted(bad))
    r = await service.search(session, q, pager, language=language, match=match, sort=sort, category=category, period=period, author=author,
                             work_type=work_type, doc_types=doc_types, unit_number=unit_number, work_slug=work)
    return ok({"results": r["items"], "counts_by_type": r["counts"], "query": r["query"]}, "Search completed", r["meta"])
