"""Choose a mapping: a layout we already know, else rules, else a model if rules aren't sure."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from kita.ai.router import AllRoutesFailed, Route
from kita.imports.fingerprint import fingerprint
from kita.imports.llm_mapper import llm_mapping
from kita.imports.read import Table
from kita.imports.rules_mapper import rules_mapping
from kita.imports.schema import CONFIDENCE_THRESHOLD, ColumnMapping, Mapping, TargetField
from kita.models import ColumnMappingRow


def builtin_mapping(table: Table, channel_kind: str) -> Mapping | None:
    from kita.demo.reports import BASE_LAYOUTS

    layout = BASE_LAYOUTS.get(channel_kind)
    if layout is None:
        return None
    headers = list(layout.headers.values()) + layout.extra
    if fingerprint(headers) != fingerprint(table.headers):
        return None
    return Mapping(
        columns=[
            ColumnMapping(field=f, source=layout.headers.get(f), negate=f in layout.negate,
                          confidence=1.0 if f in layout.headers else 0.0)
            for f in TargetField
        ],
        date_format=layout.date_format,
        header_row=table.header_row,
        method="known",
    )


def detect_mapping(db: Session, table: Table, channel_kind: str, routes: list[Route]) -> Mapping:
    fp = fingerprint(table.headers)
    saved = db.scalar(
        select(ColumnMappingRow).where(
            ColumnMappingRow.channel_kind == channel_kind,
            ColumnMappingRow.fingerprint == fp,
            ColumnMappingRow.confirmed.is_(True),
        )
    )
    if saved:
        m = Mapping.model_validate(saved.mapping)
        return m.model_copy(update={"method": "known", "header_row": table.header_row})
    known = builtin_mapping(table, channel_kind)
    if known:
        return known
    rules = rules_mapping(table)
    if rules.min_required_confidence() >= CONFIDENCE_THRESHOLD or not routes:
        return rules
    try:
        llm = llm_mapping(table, channel_kind, routes)
    except AllRoutesFailed:
        return rules
    return llm if llm.min_required_confidence() >= rules.min_required_confidence() else rules
