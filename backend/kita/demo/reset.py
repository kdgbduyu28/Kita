"""Rebuild the demo seller from scratch: `python -m kita.demo.reset [--seed N]`."""

import argparse
from uuid import UUID

from sqlalchemy import text

from kita.config import get_settings
from kita.db import system_session
from kita.demo.generate import generate
from kita.demo.seed import delete_demo, refresh_statistics, seed_demo
from kita.domain.reconciliation import run_reconciliation


def reset_demo(seed: int = 7, use_models: bool = False) -> tuple[UUID, dict[str, int]]:
    """use_models loads the local embedding model for product matching (the nightly job)."""
    settings = get_settings()
    truth = generate(seed)
    with system_session() as db:
        # Serialize concurrent resets (two cron runs, or a manual run during the nightly one).
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('kita-demo-reset'))"))
        delete_demo(db, [truth.slug])
        counts = seed_demo(db, truth, settings)
        refresh_statistics(db)
        seller_id = db.execute(text("SELECT current_setting('kita.seller_id')::uuid")).scalar_one()
        recon = run_reconciliation(db, seller_id, as_of=truth.end)
        counts["exceptions"] = recon.created
        from kita.domain.forecast import compute, store

        counts["forecasts"] = store(db, seller_id, compute(db))
        from kita.domain.matching import run_matching

        m = run_matching(db, seller_id, judge=None, use_embeddings=use_models)
        counts["matches_to_review"] = m.proposed
    return seller_id, counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    seller_id, counts = reset_demo(args.seed, use_models=True)
    print(f"Demo seller {seller_id} rebuilt:")
    for table, n in counts.items():
        print(f"  {table:<18} {n:>7,}")


if __name__ == "__main__":
    main()
