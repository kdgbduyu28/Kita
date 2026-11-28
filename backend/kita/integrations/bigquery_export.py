"""Export one seller's reconciled ledger to BigQuery (the free sandbox works).

    uv run --group bigquery python -m kita.integrations.bigquery_export \\
        --seller lakbay-bags --project my-gcp-project --dataset kita

Loads three tables, replacing them each run: payouts (with deposit match), money_events and
orders. Uses Application Default Credentials (`gcloud auth application-default login`).
"""

import argparse
from typing import Any

from sqlalchemy import select

from kita.db import seller_session, system_session
from kita.models import (
    BankTransaction,
    Channel,
    MoneyEvent,
    Order,
    Payout,
    PayoutDepositMatch,
    Seller,
)


def rows_for(seller_slug: str) -> dict[str, list[dict[str, Any]]]:
    with system_session() as db:
        sid = db.scalar(select(Seller.id).where(Seller.slug == seller_slug))
    if sid is None:
        raise SystemExit(f"no seller {seller_slug!r}")
    with seller_session(sid) as db:
        kinds = dict(db.execute(select(Channel.id, Channel.kind)).all())
        matches = {m.payout_id: (m.method, t.posted_on) for m, t in db.execute(
            select(PayoutDepositMatch, BankTransaction)
            .join(BankTransaction, BankTransaction.id == PayoutDepositMatch.bank_txn_id)).all()}
        payouts = [{
            "payout_id": str(p.id), "channel": kinds[p.channel_id], "external_id": p.external_id,
            "paid_on": p.paid_on.isoformat(), "amount_php": p.amount_centavos / 100,
            "deposit_method": matches[p.id][0] if p.id in matches else None,
            "deposit_posted_on": matches[p.id][1].isoformat() if p.id in matches else None,
        } for p in db.scalars(select(Payout))]
        events = [{
            "event_id": str(e.id), "channel": kinds[e.channel_id],
            "order_id": str(e.order_id) if e.order_id else None,
            "payout_id": str(e.payout_id) if e.payout_id else None, "type": e.type,
            "amount_php": e.amount_centavos / 100, "occurred_on": e.occurred_on.isoformat(),
        } for e in db.scalars(select(MoneyEvent))]
        orders = [{
            "order_id": str(o.id), "channel": kinds[o.channel_id], "external_id": o.external_id,
            "placed_on": o.placed_on.isoformat(), "status": o.status,
            "payment_method": o.payment_method, "gross_php": o.gross_centavos / 100,
        } for o in db.scalars(select(Order))]
    return {"payouts": payouts, "money_events": events, "orders": orders}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--seller", default="lakbay-bags")
    p.add_argument("--project", required=True)
    p.add_argument("--dataset", default="kita")
    args = p.parse_args()
    from google.cloud import bigquery

    client = bigquery.Client(project=args.project)
    client.create_dataset(args.dataset, exists_ok=True)
    config = bigquery.LoadJobConfig(autodetect=True, write_disposition="WRITE_TRUNCATE")
    for table, rows in rows_for(args.seller).items():
        job = client.load_table_from_json(rows, f"{args.project}.{args.dataset}.{table}",
                                          job_config=config)
        job.result()
        print(f"{table}: {len(rows):,} rows")


if __name__ == "__main__":
    main()
