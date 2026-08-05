revision = "20260415_0015"
down_revision = "20260415_0014"
branch_labels = None
depends_on = None

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    op.create_table(
        "benchmark_suites",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("suite_name", sa.String(length=120), nullable=False),
        sa.Column("suite_version", sa.String(length=40), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("revision_under_test", sa.String(length=128), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_benchmark_suites_tenant_id", "benchmark_suites", ["tenant_id"], unique=False)
    op.create_index("ix_benchmark_suites_suite_name", "benchmark_suites", ["suite_name"], unique=False)
    op.create_index("ix_benchmark_suites_suite_version", "benchmark_suites", ["suite_version"], unique=False)
    op.create_index("ix_benchmark_suites_revision_under_test", "benchmark_suites", ["revision_under_test"], unique=False)
    op.create_index(
        "ix_benchmark_suites_tenant_name_version",
        "benchmark_suites",
        ["tenant_id", "suite_name", "suite_version"],
        unique=True,
    )

    op.create_table(
        "benchmark_cases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("suite_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("case_key", sa.String(length=120), nullable=False),
        sa.Column("scenario_type", sa.String(length=40), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("expected_document_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("expected_citations", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("expected_sections", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("required_acl_tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("target_answer_constraints", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("content_family", sa.String(length=40), nullable=True),
        sa.Column("retrieval_revision", sa.String(length=128), nullable=True),
        sa.Column("index_revision", sa.String(length=128), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["suite_id"], ["benchmark_suites.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_benchmark_cases_suite_id", "benchmark_cases", ["suite_id"], unique=False)
    op.create_index("ix_benchmark_cases_tenant_id", "benchmark_cases", ["tenant_id"], unique=False)
    op.create_index("ix_benchmark_cases_case_key", "benchmark_cases", ["case_key"], unique=False)
    op.create_index("ix_benchmark_cases_scenario_type", "benchmark_cases", ["scenario_type"], unique=False)
    op.create_index("ix_benchmark_cases_content_family", "benchmark_cases", ["content_family"], unique=False)
    op.create_index("ix_benchmark_cases_retrieval_revision", "benchmark_cases", ["retrieval_revision"], unique=False)
    op.create_index("ix_benchmark_cases_index_revision", "benchmark_cases", ["index_revision"], unique=False)
    op.create_index("ix_benchmark_cases_suite_case_key", "benchmark_cases", ["suite_id", "case_key"], unique=True)

    op.create_table(
        "benchmark_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("suite_id", sa.String(length=36), nullable=False),
        sa.Column("suite_version", sa.String(length=40), nullable=False),
        sa.Column("retrieval_revision", sa.String(length=128), nullable=True),
        sa.Column("index_revision", sa.String(length=128), nullable=True),
        sa.Column("run_status", sa.String(length=30), nullable=False),
        sa.Column("total_cases", sa.Integer(), nullable=False),
        sa.Column("passed_cases", sa.Integer(), nullable=False),
        sa.Column("summary_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["suite_id"], ["benchmark_suites.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_benchmark_runs_tenant_id", "benchmark_runs", ["tenant_id"], unique=False)
    op.create_index("ix_benchmark_runs_suite_id", "benchmark_runs", ["suite_id"], unique=False)
    op.create_index("ix_benchmark_runs_retrieval_revision", "benchmark_runs", ["retrieval_revision"], unique=False)
    op.create_index("ix_benchmark_runs_index_revision", "benchmark_runs", ["index_revision"], unique=False)
    op.create_index("ix_benchmark_runs_run_status", "benchmark_runs", ["run_status"], unique=False)
    op.create_index(
        "ix_benchmark_runs_tenant_suite_created",
        "benchmark_runs",
        ["tenant_id", "suite_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "benchmark_run_case_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("case_id", sa.String(length=36), nullable=False),
        sa.Column("retrieval_log_id", sa.String(length=36), nullable=True),
        sa.Column("recall_at_k", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("mrr", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("ndcg", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("groundedness", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("citation_precision", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("failure_categories", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("details_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["benchmark_runs.id"]),
        sa.ForeignKeyConstraint(["case_id"], ["benchmark_cases.id"]),
        sa.ForeignKeyConstraint(["retrieval_log_id"], ["retrieval_logs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_benchmark_run_case_results_run_id", "benchmark_run_case_results", ["run_id"], unique=False)
    op.create_index("ix_benchmark_run_case_results_case_id", "benchmark_run_case_results", ["case_id"], unique=False)
    op.create_index(
        "ix_benchmark_run_case_results_retrieval_log_id",
        "benchmark_run_case_results",
        ["retrieval_log_id"],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_run_case_results_run_case",
        "benchmark_run_case_results",
        ["run_id", "case_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_benchmark_run_case_results_run_case", table_name="benchmark_run_case_results")
    op.drop_index("ix_benchmark_run_case_results_retrieval_log_id", table_name="benchmark_run_case_results")
    op.drop_index("ix_benchmark_run_case_results_case_id", table_name="benchmark_run_case_results")
    op.drop_index("ix_benchmark_run_case_results_run_id", table_name="benchmark_run_case_results")
    op.drop_table("benchmark_run_case_results")

    op.drop_index("ix_benchmark_runs_tenant_suite_created", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_run_status", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_index_revision", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_retrieval_revision", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_suite_id", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_tenant_id", table_name="benchmark_runs")
    op.drop_table("benchmark_runs")

    op.drop_index("ix_benchmark_cases_suite_case_key", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_index_revision", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_retrieval_revision", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_content_family", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_scenario_type", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_case_key", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_tenant_id", table_name="benchmark_cases")
    op.drop_index("ix_benchmark_cases_suite_id", table_name="benchmark_cases")
    op.drop_table("benchmark_cases")

    op.drop_index("ix_benchmark_suites_tenant_name_version", table_name="benchmark_suites")
    op.drop_index("ix_benchmark_suites_revision_under_test", table_name="benchmark_suites")
    op.drop_index("ix_benchmark_suites_suite_version", table_name="benchmark_suites")
    op.drop_index("ix_benchmark_suites_suite_name", table_name="benchmark_suites")
    op.drop_index("ix_benchmark_suites_tenant_id", table_name="benchmark_suites")
    op.drop_table("benchmark_suites")
