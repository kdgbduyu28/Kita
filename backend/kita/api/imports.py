import hashlib
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from kita.ai.router import routes_for
from kita.auth.deps import CurrentUser, SellerDB
from kita.imports.detect import detect_mapping
from kita.imports.importer import apply_import
from kita.imports.read import UnreadableFile, read_table
from kita.imports.schema import FIELD_HELP, Mapping, TargetField
from kita.models import Channel, EvalCandidate, Import

router = APIRouter(prefix="/imports", tags=["imports"])
MAX_BYTES = 5 * 1024 * 1024
MARKETPLACES = {"shopee", "lazada", "tiktok"}


class ImportOut(BaseModel):
    id: UUID
    channel_id: UUID
    filename: str
    source: str
    status: str
    mapping: Mapping | None
    headers: list[str]
    preview: list[list[str]]
    low_confidence: list[TargetField]
    rows_total: int
    rows_imported: int
    rows_rejected: int
    rejected: list[dict[str, Any]]
    already_present: int | None = None
    duplicate: bool = False
    error: str | None
    created_at: datetime


class FieldInfo(BaseModel):
    field: TargetField
    help: str


def _out(imp: Import, *, duplicate: bool = False, already_present: int | None = None) -> ImportOut:
    try:
        table = read_table(imp.content, imp.filename)
        headers, preview = table.headers, table.rows[:10]
    except UnreadableFile:
        headers, preview = [], []
    mapping = Mapping.model_validate(imp.mapping) if imp.mapping else None
    return ImportOut(
        id=imp.id, channel_id=imp.channel_id, filename=imp.filename, source=imp.source,
        status=imp.status, mapping=mapping, headers=headers, preview=preview,
        low_confidence=mapping.low_confidence() if mapping else [],
        rows_total=imp.rows_total, rows_imported=imp.rows_imported,
        rows_rejected=imp.rows_rejected, rejected=imp.rejected[:50],
        already_present=already_present, duplicate=duplicate, error=imp.error,
        created_at=imp.created_at,
    )


def _sources(m: Mapping) -> dict[str, tuple[str | None, bool]]:
    return {c.field.value: (c.source, c.negate) for c in m.columns}


@router.get("/fields")
def fields() -> list[FieldInfo]:
    return [FieldInfo(field=f, help=FIELD_HELP[f]) for f in TargetField]


@router.get("")
def list_imports(db: SellerDB) -> list[ImportOut]:
    rows = db.scalars(select(Import).order_by(Import.created_at.desc()).limit(50)).all()
    return [_out(i) for i in rows]


@router.post("")
async def upload(
    db: SellerDB,
    user: CurrentUser,
    channel_id: Annotated[UUID, Form()],
    file: Annotated[UploadFile, File()],
    source: Annotated[Literal["upload", "sample"], Form()] = "upload",
    x_claude_key: Annotated[str | None, Header()] = None,
) -> ImportOut:
    if user.is_demo and source != "sample":
        # The demo's "try it live" path may reach a free model tier; only synthetic files go there.
        raise HTTPException(403, "real uploads are switched off in the demo; try a sample file")
    channel = db.get(Channel, channel_id)
    if channel is None:
        raise HTTPException(404, "channel not found")
    if channel.kind not in MARKETPLACES:
        raise HTTPException(422, "report imports are for Shopee, Lazada and TikTok Shop channels")
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "files must be 5 MB or smaller")
    sha = hashlib.sha256(content).hexdigest()
    existing = db.scalar(select(Import).where(Import.sha256 == sha))
    if existing and (existing.status == "imported" or existing.channel_id == channel.id):
        return _out(existing, duplicate=True)

    filename = (file.filename or "report.csv")[:300]
    try:
        table = read_table(content, filename)
    except UnreadableFile as exc:
        raise HTTPException(422, str(exc)) from exc
    routes = routes_for("column_mapping", source=source, claude_key=x_claude_key)
    mapping = detect_mapping(db, table, channel.kind, routes)
    status = "needs_review" if mapping.low_confidence() else "ready"
    if existing:
        # First uploaded to the wrong channel and never imported: move it here.
        imp = existing
        imp.channel_id, imp.status, imp.error = channel.id, status, None
        imp.rows_rejected, imp.rejected = 0, []
        imp.mapping, imp.rows_total = mapping.model_dump(mode="json"), len(table.rows)
    else:
        imp = Import(
            seller_id=channel.seller_id, channel_id=channel.id, filename=filename, sha256=sha,
            content=content, source=source, status=status,
            mapping=mapping.model_dump(mode="json"), rows_total=len(table.rows),
        )
        db.add(imp)
    db.flush()
    db.refresh(imp)
    return _out(imp)


@router.post("/{import_id}/confirm")
def confirm(db: SellerDB, import_id: UUID, mapping: Mapping) -> ImportOut:
    imp = db.get(Import, import_id, with_for_update=True)  # a double click waits its turn
    if imp is None:
        raise HTTPException(404, "import not found")
    channel = db.get(Channel, imp.channel_id)
    if channel is None:
        raise HTTPException(404, "channel not found")
    try:
        table = read_table(imp.content, imp.filename)
    except UnreadableFile as exc:
        raise HTTPException(422, str(exc)) from exc
    unknown = [c.source for c in mapping.columns if c.source and c.source not in table.headers]
    if unknown:
        raise HTTPException(422, f"these columns aren't in the file: {unknown}")
    detected = Mapping.model_validate(imp.mapping) if imp.mapping else None
    if detected and detected.method in ("rules", "llm") and _sources(detected) != _sources(mapping):
        # The seller corrected the mapper: keep it as a candidate eval case.
        db.add(EvalCandidate(seller_id=imp.seller_id, source="mapping", ref_id=imp.id, payload={
            "channel_kind": channel.kind, "headers": table.headers,
            "detected": detected.model_dump(mode="json"),
            "confirmed": mapping.model_dump(mode="json")}))
    result = apply_import(db, imp.seller_id, channel, table, mapping)
    imp.mapping = mapping.model_dump(mode="json")
    if result.rows_ok:
        imp.status, imp.error = "imported", None
    elif imp.status != "imported":
        # Nothing could be read, so the mapping is probably wrong. Let the seller fix it.
        imp.status = "needs_review"
        imp.error = ("None of the rows could be imported. Check the columns and the date format, "
                     "then try again." if table.rows else "This file has no rows to import.")
    imp.rows_imported = result.rows_ok
    imp.rows_rejected = len(result.rejected)
    imp.rejected = result.rejected
    db.flush()
    return _out(imp, already_present=result.already_present)
