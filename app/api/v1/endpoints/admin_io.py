import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.exceptions import NotFoundError
from app.core.pagination import Pager, paginate
from app.core.responses import ERROR_RESPONSES, Envelope, ok
from app.modules.administration.models import ImportJob
from app.modules.audit.service import record_audit
from app.modules.auth.dependencies import Session, require_permission
from app.modules.auth.models import User
from app.modules.content_io import schemas as cs
from app.modules.content_io import service
from app.modules.literature.models import LiteraryCollection, CollectionWork, LiteraryWork

router = APIRouter(prefix="/admin", tags=["Admin · Import / Export"], responses=ERROR_RESPONSES)


def _job(j: ImportJob, with_report: bool = True) -> dict:
    d = {"id": j.id, "status": j.status, "schema_version": j.schema_version, "filename": j.filename, "allow_updates": j.allow_updates,
         "created_by_id": j.created_by_id, "approved_by_id": j.approved_by_id, "created_at": j.created_at, "committed_at": j.committed_at}
    if with_report:
        d["report"] = j.report
    return d


@router.post("/imports", response_model=Envelope[dict], status_code=201, summary="Upload and validate a JSON import (nothing is written yet)",
             description="Returns an import report. Imported content is always created as `draft` / `needs_review` and must go through the review workflow.")
async def create_import(body: cs.ImportRequest, session: Session, user: Annotated[User, Depends(require_permission("content.import"))]):
    return ok(_job(await service.create_job(session, user, body)), "Import validated")


@router.get("/imports", response_model=Envelope[list[dict]], summary="Import history")
async def list_imports(session: Session, pager: Pager, user: Annotated[User, Depends(require_permission("content.import"))]):
    rows, meta = await paginate(session, select(ImportJob).order_by(ImportJob.created_at.desc()), pager)
    return ok([_job(j, False) for j in rows], "Imports retrieved", meta)


@router.get("/imports/{job_id}", response_model=Envelope[dict])
async def get_import(job_id: uuid.UUID, session: Session, user: Annotated[User, Depends(require_permission("content.import"))]):
    j = await session.get(ImportJob, job_id)
    if not j:
        raise NotFoundError("Import job not found")
    return ok(_job(j))


@router.post("/imports/{job_id}/commit", response_model=Envelope[dict], summary="Approve and commit a validated import (single transaction)")
async def commit_import(job_id: uuid.UUID, session: Session, user: Annotated[User, Depends(require_permission("content.import", "content.approve"))]):
    return ok(_job(await service.commit_job(session, user, job_id)), "Import committed")


@router.post("/imports/{job_id}/reject", response_model=Envelope[dict])
async def reject_import(job_id: uuid.UUID, session: Session, user: Annotated[User, Depends(require_permission("content.import", "content.reject"))]):
    j = await session.get(ImportJob, job_id)
    if not j:
        raise NotFoundError("Import job not found")
    j.status = "rejected"
    await record_audit(session, user.id, "import.reject", "import_job", j.id)
    await session.commit()
    return ok(_job(j), "Import rejected")


@router.get("/export", response_model=Envelope[dict], summary="Export works (UTF-8 JSON, schema 1.0). No private user data is included.")
async def export(session: Session, user: Annotated[User, Depends(require_permission("content.export"))],
                 work: Annotated[list[str] | None, Query(description="Work slug; repeat for several")] = None,
                 collection: Annotated[str | None, Query(description="Collection slug")] = None,
                 include_unpublished: bool = False):
    slugs = list(work or [])
    if collection:
        slugs += list((await session.execute(select(LiteraryWork.slug).join(CollectionWork, CollectionWork.work_id == LiteraryWork.id)
                                             .join(LiteraryCollection, LiteraryCollection.id == CollectionWork.collection_id)
                                             .where(LiteraryCollection.slug == collection))).scalars())
    if not slugs:
        raise NotFoundError("Select works with ?work=slug or ?collection=slug")
    return ok(await service.export_document(session, user, slugs, include_unpublished), "Export generated")
