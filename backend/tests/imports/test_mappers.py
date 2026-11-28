import json
import random
from datetime import date

from kita.ai.router import Route
from kita.demo.reports import BASE_LAYOUTS, render, settlement_rows, variant
from kita.demo.types import GroundTruth
from kita.imports.detect import builtin_mapping
from kita.imports.llm_mapper import llm_mapping, masked_samples
from kita.imports.read import read_table
from kita.imports.rules_mapper import rules_mapping
from kita.imports.schema import TargetField
from tests.ai.fakes import FakeProvider

NOV = date(2026, 11, 1)


def test_header_row_skips_preamble_and_bom() -> None:
    content = "﻿Settlement report\n,,\nOrder ID,Date,Price,Fee,Net\nA1,2026-11-01,100.00,-5.00,95.00\n"
    t = read_table(content.encode("utf-8"), "x.csv")
    assert t.header_row == 2 and t.headers[0] == "Order ID" and t.rows == [["A1", "2026-11-01", "100.00", "-5.00", "95.00"]]


def test_base_layouts_are_known(demo_truth: GroundTruth) -> None:
    for kind in ("shopee", "lazada", "tiktok"):
        rows = settlement_rows(demo_truth, kind, NOV)
        fmt = "xlsx" if kind == "lazada" else "csv"
        t = read_table(render(rows, BASE_LAYOUTS[kind], fmt), f"x.{fmt}")
        m = builtin_mapping(t, kind)
        assert m is not None and m.method == "known" and not m.low_confidence()


def test_rules_mapper_gets_base_layout_right(demo_truth: GroundTruth) -> None:
    rows = settlement_rows(demo_truth, "shopee", NOV)
    t = read_table(render(rows, BASE_LAYOUTS["shopee"]), "x.csv")
    m = rules_mapping(t)
    for f, header in BASE_LAYOUTS["shopee"].headers.items():
        assert m.get(f).source == header, f  # type: ignore[union-attr]
    assert m.date_format == "%Y-%m-%d"


def test_rules_mapper_infers_negate_for_positive_fees(demo_truth: GroundTruth) -> None:
    rows = settlement_rows(demo_truth, "lazada", NOV)
    t = read_table(render(rows, BASE_LAYOUTS["lazada"], "xlsx"), "x.xlsx")
    m = rules_mapping(t)
    assert m.get(TargetField.commission).negate is True  # type: ignore[union-attr]
    assert m.get(TargetField.gross).negate is False  # type: ignore[union-attr]


def test_llm_mapper_rejects_invented_headers_then_falls_back(demo_truth: GroundTruth) -> None:
    rows = settlement_rows(demo_truth, "shopee", NOV)
    layout, truth_map = variant(BASE_LAYOUTS["shopee"], random.Random(1), rows)
    t = read_table(render(rows, layout), "v.csv")

    def answer(cols: dict[TargetField, str | None]) -> str:
        return json.dumps({
            "columns": [{"field": f.value, "source": cols.get(f), "negate": f in layout.negate, "confidence": 0.95} for f in TargetField],
            "date_format": layout.date_format,
        })

    invented = {**truth_map, TargetField.net: "Totally Made Up"}
    bad = FakeProvider("bad", [answer(invented), answer(invented)])
    good = FakeProvider("good", [answer(truth_map)])
    m = llm_mapping(t, "shopee", [Route(bad, "bad"), Route(good, "good")])
    assert m.route == "good" and m.method == "llm"
    assert all(m.get(f).source == h for f, h in truth_map.items())  # type: ignore[union-attr]


def test_pii_columns_are_masked() -> None:
    from kita.imports.read import Table

    t = Table(headers=["Order ID", "Buyer Name", "Contact Number", "Net"], rows=[["A1", "Juan", "0917", "1.00"]], header_row=0)
    assert masked_samples(t) == [["A1", "<masked>", "<masked>", "1.00"]]
