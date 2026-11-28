import random
from datetime import date

from kita.demo.reports import BASE_LAYOUTS, render, sample_reports, settlement_rows, variant
from kita.demo.types import GroundTruth
from kita.imports.read import read_table
from kita.imports.schema import TargetField

NOV = date(2026, 11, 1)


def test_rows_net_is_sum_of_components(demo_truth: GroundTruth) -> None:
    rows = settlement_rows(demo_truth, "shopee", NOV)
    assert rows
    for r in rows:
        parts = sum(v for f, v in r.items() if f not in (TargetField.order_external_id, TargetField.settled_on, TargetField.net))
        assert parts == r[TargetField.net]


def test_lazada_xlsx_round_trips_with_preamble(demo_truth: GroundTruth) -> None:
    rows = settlement_rows(demo_truth, "lazada", NOV)
    table = read_table(render(rows, BASE_LAYOUTS["lazada"], "xlsx"), "statement.xlsx")
    assert table.header_row == 2
    assert table.headers[0] == "Order Number"
    assert len(table.rows) == len(rows)


def test_csv_has_bom_and_reads_cleanly(demo_truth: GroundTruth) -> None:
    content = render(settlement_rows(demo_truth, "tiktok", NOV), BASE_LAYOUTS["tiktok"])
    assert content.startswith(b"\xef\xbb\xbf")
    assert read_table(content, "x.csv").headers[0] == "Order/adjustment ID"


def test_variant_mapping_points_at_real_headers(demo_truth: GroundTruth) -> None:
    rows = settlement_rows(demo_truth, "shopee", NOV)
    for seed in range(10):
        layout, truth_map = variant(BASE_LAYOUTS["shopee"], random.Random(seed), rows)
        table = read_table(render(rows, layout), "v.csv")
        for f, header in truth_map.items():
            if header is not None:
                assert header in table.headers, (seed, f, header)


def test_sample_files(demo_truth: GroundTruth) -> None:
    assert set(sample_reports(demo_truth)) == {
        "shopee-income-nov-2026.csv",
        "lazada-statement-nov-2026.xlsx",
        "tiktok-settlement-nov-2026.csv",
        "shopee-income-new-layout.csv",
    }
