"""add place name search (pg_trgm + unaccent)

Name search for the hybrid retriever: typo- and accent-tolerant matching of place names,
so "Sidi Bou Sayed" or "sidi bou said" find "Sidi Bou Saïd". No data is changed: this
adds two extensions, one helper function and one index.

Revision ID: b7e1f4a2c9d0
Revises: 4925a5cda48d
Create Date: 2026-12-17 20:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7e1f4a2c9d0'
down_revision: Union[str, None] = '4925a5cda48d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Supabase keeps extensions in their own "extensions" schema (on the default search
    # path there); a plain Postgres uses the default schema.
    bind = op.get_bind()
    has_extensions_schema = bind.execute(
        sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'extensions'")
    ).scalar() is not None
    where = " WITH SCHEMA extensions" if has_extensions_schema else ""
    op.execute(f"CREATE EXTENSION IF NOT EXISTS pg_trgm{where}")
    op.execute(f"CREATE EXTENSION IF NOT EXISTS unaccent{where}")

    # unaccent() is not IMMUTABLE, so it can't be used in an index. This wrapper names the
    # dictionary explicitly, which makes it safe to mark IMMUTABLE. The extension may live
    # in "public" (local Postgres) or "extensions" (Supabase), so look its schema up.
    schema = bind.execute(
        sa.text(
            "SELECT n.nspname FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'unaccent'"
        )
    ).scalar_one()
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION public.f_unaccent(text) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
        AS $$ SELECT {schema}.unaccent('{schema}.unaccent'::regdictionary, $1) $$
        """
    )

    trgm_schema = bind.execute(
        sa.text(
            "SELECT n.nspname FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'pg_trgm'"
        )
    ).scalar_one()
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_places_name_trgm ON places "
        f"USING gin (public.f_unaccent(lower(name)) {trgm_schema}.gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_places_name_trgm")
    op.execute("DROP FUNCTION IF EXISTS public.f_unaccent(text)")
    # pg_trgm and unaccent are left installed: other objects may use them.
