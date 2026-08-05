revision = "20260303_0007"
down_revision = "20260303_0006"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.add_column("llm_models", sa.Column("model_type", sa.String(length=20), nullable=True))
    op.add_column("llm_models", sa.Column("context_size", sa.Integer(), nullable=True))
    op.add_column("llm_models", sa.Column("input_cost", sa.Float(), nullable=True))
    op.add_column("llm_models", sa.Column("output_cost", sa.Float(), nullable=True))
    op.add_column("llm_models", sa.Column("embedding_dimension", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_models", "embedding_dimension")
    op.drop_column("llm_models", "output_cost")
    op.drop_column("llm_models", "input_cost")
    op.drop_column("llm_models", "context_size")
    op.drop_column("llm_models", "model_type")
