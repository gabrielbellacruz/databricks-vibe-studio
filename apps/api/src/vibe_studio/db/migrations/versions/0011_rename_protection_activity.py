"""Renomeia Activity.kind 'protections_updated' -> 'protection_updated' (contrato; QA BUG-D)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE activities SET kind = 'protection_updated' WHERE kind = 'protections_updated'")


def downgrade() -> None:
    op.execute("UPDATE activities SET kind = 'protections_updated' WHERE kind = 'protection_updated'")
