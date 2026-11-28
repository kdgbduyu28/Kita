"""Canonical ledger tables with forced RLS.

Revision ID: 0002
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

from kita.models.enums import (  # noqa: E402
    ChannelKind,
    EventType,
    OrderStatus,
    PaymentMethod,
    PayoutDestination,
    check_in,
)
from kita.models.ledger import SELLER_TABLES  # noqa: E402

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SELLER = "seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE kita.channels (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          kind varchar(20) NOT NULL CONSTRAINT ck_channels_kind CHECK ({check_in("kind", ChannelKind)}),
          display_name varchar(120) NOT NULL,
          status varchar(20) NOT NULL DEFAULT 'active',
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE kita.products (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          name varchar(300) NOT NULL,
          sku_base varchar(80) NOT NULL
        );
        CREATE TABLE kita.listings (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          channel_id uuid NOT NULL REFERENCES kita.channels(id) ON DELETE CASCADE,
          external_id varchar(120) NOT NULL,
          title varchar(500) NOT NULL,
          sku varchar(120) NOT NULL,
          price_centavos bigint NOT NULL,
          CONSTRAINT uq_listings_channel_id UNIQUE (channel_id, external_id)
        );
        CREATE TABLE kita.orders (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          channel_id uuid NOT NULL REFERENCES kita.channels(id) ON DELETE CASCADE,
          external_id varchar(120) NOT NULL,
          placed_at timestamptz NOT NULL,
          placed_on date NOT NULL,
          delivered_on date,
          completed_on date,
          status varchar(20) NOT NULL
            CONSTRAINT ck_orders_status CHECK ({check_in("status", OrderStatus)}),
          payment_method varchar(10) NOT NULL
            CONSTRAINT ck_orders_payment_method CHECK ({check_in("payment_method", PaymentMethod)}),
          gross_centavos bigint NOT NULL,
          platform_voucher_centavos bigint NOT NULL DEFAULT 0,
          CONSTRAINT uq_orders_channel_id UNIQUE (channel_id, external_id)
        );
        CREATE INDEX ix_orders_seller_placed_on ON kita.orders(seller_id, placed_on);
        CREATE TABLE kita.order_lines (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          order_id uuid NOT NULL REFERENCES kita.orders(id) ON DELETE CASCADE,
          listing_id uuid NOT NULL REFERENCES kita.listings(id) ON DELETE CASCADE,
          qty integer NOT NULL CONSTRAINT ck_order_lines_qty_positive CHECK (qty > 0),
          unit_price_centavos bigint NOT NULL
        );
        CREATE INDEX ix_order_lines_order_id ON kita.order_lines(order_id);
        CREATE TABLE kita.payouts (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          channel_id uuid NOT NULL REFERENCES kita.channels(id) ON DELETE CASCADE,
          external_id varchar(120) NOT NULL,
          paid_on date NOT NULL,
          amount_centavos bigint NOT NULL,
          destination varchar(10) NOT NULL
            CONSTRAINT ck_payouts_destination CHECK ({check_in("destination", PayoutDestination)}),
          reference varchar(120) NOT NULL,
          CONSTRAINT uq_payouts_channel_id UNIQUE (channel_id, external_id)
        );
        CREATE TABLE kita.money_events (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          channel_id uuid NOT NULL REFERENCES kita.channels(id) ON DELETE CASCADE,
          order_id uuid REFERENCES kita.orders(id) ON DELETE CASCADE,
          payout_id uuid REFERENCES kita.payouts(id) ON DELETE SET NULL,
          type varchar(30) NOT NULL CONSTRAINT ck_money_events_type CHECK ({check_in("type", EventType)}),
          amount_centavos bigint NOT NULL,
          occurred_on date NOT NULL,
          external_key varchar(200) NOT NULL,
          meta jsonb NOT NULL DEFAULT '{{}}',
          CONSTRAINT uq_money_events_channel_id UNIQUE (channel_id, external_key)
        );
        CREATE INDEX ix_money_events_seller_day ON kita.money_events(seller_id, occurred_on, id);
        CREATE INDEX ix_money_events_order_id ON kita.money_events(order_id);
        CREATE INDEX ix_money_events_payout_id ON kita.money_events(payout_id);
        CREATE TABLE kita.bank_transactions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          {SELLER},
          account varchar(10) NOT NULL
            CONSTRAINT ck_bank_transactions_account CHECK ({check_in("account", PayoutDestination)}),
          posted_on date NOT NULL,
          amount_centavos bigint NOT NULL,
          description varchar(300) NOT NULL,
          reference varchar(120),
          external_key varchar(200) NOT NULL,
          CONSTRAINT uq_bank_transactions_seller_id UNIQUE (seller_id, account, external_key)
        );
        """
    )
    for table in SELLER_TABLES:
        op.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_seller_id ON kita.{table}(seller_id)")
        enable_seller_rls(table)


def downgrade() -> None:
    for table in reversed(SELLER_TABLES):
        op.execute(f"DROP TABLE kita.{table}")
