"""voyage vectors: 1024 numbers instead of 768

Step 20 t8 (C5). Vectors now come from Voyage (voyage-4, 1024 numbers) on the
server instead of Ollama's nomic-embed-text (768) on the laptop. Vectors from
two models can't be compared, so the old ones are emptied, not converted; the
backfill (C6) makes new ones. The text, the chunks and everything else stay.

Revision ID: ab1e9357f914
Revises: cf178ad5e2e1
Create Date: 2026-12-25 01:14:45.596204

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'ab1e9357f914'
down_revision: Union[str, Sequence[str], None] = 'cf178ad5e2e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("jobs", "text_chunks")     # both have embedding + embedding_model + an HNSW index


def _resize(size: int) -> None:
    """Empties every vector and makes the column hold `size` numbers, with its index rebuilt."""
    for table in TABLES:
        index = f"ix_{table}_embedding_hnsw"
        op.drop_index(index, table_name=table)                       # an index is built for one size; drop it first
        op.execute(f"UPDATE {table} SET embedding = NULL, embedding_model = NULL")
        # USING NULL: no old vector is carried over (a 768 can't become a 1024)
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector({size}) USING NULL")
        op.create_index(index, table, ["embedding"], postgresql_using="hnsw",
                        postgresql_ops={"embedding": "vector_cosine_ops"})


def upgrade() -> None:
    """768 (Ollama) -> 1024 (Voyage)."""
    _resize(1024)


def downgrade() -> None:
    """1024 -> 768. Vectors are emptied again; the laptop worker would have to remake them."""
    _resize(768)
