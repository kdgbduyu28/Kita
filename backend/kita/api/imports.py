import hashlib
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from kita.ai.router import routes_for
from kita.auth.deps import CurrentUser, SellerDB
from kita.imports.detect import detect_mapping
from kita.imports.importer import apply_import
from kita.imports.read import Table, UnreadableFile, read_table
from kita.imports.repair import (
    RepairOutdated,
    RepairPlan,
    RepairRefused,
    apply_repair,
    plan_repair,
)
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


class EarlierImportOut(BaseModel):
    id: UUID
    channel_id: UUID
    filename: str
    rows_total: int
    created_at: datetime


class MissingRowOut(BaseModel):
    row: int
    order: str
    settled_on: date
    amount: int


class RepairOut(BaseModel):
    """An earlier import compared with the ledger. Lists are cut at 50; the counts are not."""

    import_id: UUID
    plan_id: str
    applied: bool
    rows_total: int
    rows_present: int
    rows_missing: int
    missing: list[MissingRowOut]
    change: int
    rows_conflicting: int
    conflicts: list[dict[str, Any]]
    rows_left_out: int
    left_out: list[dict[str, Any]]


class RepairIn(BaseModel):
    plan_id: str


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
def upload(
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
    content = file.file.read(MAX_BYTES + 1)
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


@router.get("/earlier")
def earlier_imports(db: SellerDB) -> list[EarlierImportOut]:
    """The latest 200 reports in the ledger. Whether one misses rows is only known by checking
    it, so this makes no claim about them."""
    rows = db.execute(
        select(Import.id, Import.channel_id, Import.filename, Import.rows_total,
               Import.created_at)  # not the files themselves
        .where(Import.status == "imported").order_by(Import.created_at.desc()).limit(200)
    ).all()
    return [EarlierImportOut(id=r.id, channel_id=r.channel_id, filename=r.filename,
                             rows_total=r.rows_total, created_at=r.created_at) for r in rows]


def _imported(db: SellerDB, import_id: UUID, *, lock: bool = False
              ) -> tuple[Import, Channel, Table, Mapping]:
    imp = db.get(Import, import_id, with_for_update=True if lock else None)
    channel = db.get(Channel, imp.channel_id) if imp else None
    if imp is None or channel is None:
        raise HTTPException(404, "import not found")
    if imp.status != "imported" or not imp.mapping:
        raise HTTPException(409, "this report hasn't been imported yet")
    try:
        table = read_table(imp.content, imp.filename)
    except UnreadableFile as exc:
        raise HTTPException(422, str(exc)) from exc
    return imp, channel, table, Mapping.model_validate(imp.mapping)


def _repair_out(imp: Import, plan: RepairPlan, *, applied: bool) -> RepairOut:
    return RepairOut(
        import_id=imp.id, plan_id=plan.id, applied=applied, rows_total=plan.rows_total,
        rows_present=plan.rows_present, rows_missing=len(plan.missing),
        missing=[MissingRowOut(row=m.row, order=m.order, settled_on=m.settled_on, amount=m.amount)
                 for m in plan.missing[:50]],
        change=plan.change, rows_conflicting=len(plan.conflicts), conflicts=plan.conflicts[:50],
        rows_left_out=len(plan.left_out), left_out=plan.left_out[:50],
    )


@router.get("/{import_id}/repair")
def check_import(db: SellerDB, import_id: UUID) -> RepairOut:
    """Compare an earlier import's stored file with the ledger. Changes nothing."""
    imp, channel, table, mapping = _imported(db, import_id)
    try:
        plan = plan_repair(db, channel, table, mapping)
    except RepairRefused as exc:
        raise HTTPException(422, str(exc)) from exc
    return _repair_out(imp, plan, applied=False)


@router.post("/{import_id}/repair")
def repair_import(db: SellerDB, import_id: UUID, body: RepairIn) -> RepairOut:
    """Add the rows the check found missing, in one transaction."""
    imp, channel, table, mapping = _imported(db, import_id, lock=True)
    try:
        plan = apply_repair(db, imp.seller_id, channel, imp.id, table, mapping, body.plan_id)
    except RepairRefused as exc:
        raise HTTPException(422, str(exc)) from exc
    except RepairOutdated as exc:
        raise HTTPException(409, str(exc)) from exc
    if plan.additions:
        imp.rows_total = plan.rows_total
        imp.rows_imported = plan.rows_present + len(plan.missing)
        imp.rejected = sorted(plan.left_out + plan.conflicts, key=lambda x: x["row"])
        imp.rows_rejected = len(imp.rejected)
        db.flush()
    return _repair_out(imp, plan, applied=bool(plan.additions))
