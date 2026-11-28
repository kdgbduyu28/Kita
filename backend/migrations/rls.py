"""Helpers shared by migrations."""

from alembic import op

# NULLIF: once set in a pooled connection, the setting reads '' (not NULL) afterwards.
SELLER_SETTING = "NULLIF(current_setting('kita.seller_id', true), '')::uuid"


def enable_seller_rls(table: str, column: str = "seller_id", force: bool = True) -> None:
    """Enable RLS limiting app roles to one seller's rows.

    With force=True even the table owner is limited, so seller data can only be touched inside
    a seller scope. Foreign-key cascades still work, because referential actions bypass RLS.
    """
    op.execute(f"ALTER TABLE kita.{table} ENABLE ROW LEVEL SECURITY")
    if force:
        op.execute(f"ALTER TABLE kita.{table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY seller_isolation ON kita.{table} FOR ALL "
        f"USING ({column} = {SELLER_SETTING}) WITH CHECK ({column} = {SELLER_SETTING})"
    )
