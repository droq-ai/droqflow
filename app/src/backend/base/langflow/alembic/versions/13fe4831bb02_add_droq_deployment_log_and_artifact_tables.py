"""Add Droq deployment log and artifact tables

Revision ID: 13fe4831bb02
Revises: 29a4dbb558e5
Create Date: 2025-11-04 08:00:29.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import sqlmodel
from alembic import op

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "13fe4831bb02"
down_revision: str | None = "29a4dbb558e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)  # type: ignore
    
    # Create enum types for PostgreSQL
    if "postgresql" in conn.dialect.name:
        # Create log_level_enum
        op.execute(sa.text(
            "DO $$ BEGIN "
            "CREATE TYPE log_level_enum AS ENUM ('INFO', 'WARNING', 'ERROR', 'DEBUG'); "
            "EXCEPTION WHEN duplicate_object THEN null; "
            "END $$;"
        ))
        
        # Create deployment_stage_enum
        op.execute(sa.text(
            "DO $$ BEGIN "
            "CREATE TYPE deployment_stage_enum AS ENUM ('VALIDATING', 'BUILDING', 'DEPLOYING', 'RUNNING', 'STOPPED', 'ERROR'); "
            "EXCEPTION WHEN duplicate_object THEN null; "
            "END $$;"
        ))
        
        # Create artifact_type_enum
        op.execute(sa.text(
            "DO $$ BEGIN "
            "CREATE TYPE artifact_type_enum AS ENUM ('MANIFEST', 'SCRIPT', 'METADATA', 'YAML'); "
            "EXCEPTION WHEN duplicate_object THEN null; "
            "END $$;"
        ))
        
        # Create storage_backend_enum
        op.execute(sa.text(
            "DO $$ BEGIN "
            "CREATE TYPE storage_backend_enum AS ENUM ('DATABASE', 'BLOB', 'LOCAL'); "
            "EXCEPTION WHEN duplicate_object THEN null; "
            "END $$;"
        ))
    
    # Use PostgreSQL's native ENUM types
    log_level_enum = postgresql.ENUM(
        "INFO", "WARNING", "ERROR", "DEBUG",
        name="log_level_enum",
        create_type=False,
    ) if "postgresql" in conn.dialect.name else sa.String(10)
    
    deployment_stage_enum = postgresql.ENUM(
        "VALIDATING", "BUILDING", "DEPLOYING", "RUNNING", "STOPPED", "ERROR",
        name="deployment_stage_enum",
        create_type=False,
    ) if "postgresql" in conn.dialect.name else sa.String(20)
    
    artifact_type_enum = postgresql.ENUM(
        "MANIFEST", "SCRIPT", "METADATA", "YAML",
        name="artifact_type_enum",
        create_type=False,
    ) if "postgresql" in conn.dialect.name else sa.String(20)
    
    storage_backend_enum = postgresql.ENUM(
        "DATABASE", "BLOB", "LOCAL",
        name="storage_backend_enum",
        create_type=False,
    ) if "postgresql" in conn.dialect.name else sa.String(20)
    
    # Create droq_deployment_log table
    if not migration.table_exists("droq_deployment_log", conn):
        op.create_table(
            "droq_deployment_log",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("deployment_id", sa.Uuid(), nullable=False),
            sa.Column("workflow_id", sa.Uuid(), nullable=False),
            sa.Column(
                "log_level",
                log_level_enum if "postgresql" in conn.dialect.name else sa.String(10),
                nullable=False,
            ),
            sa.Column(
                "stage",
                deployment_stage_enum if "postgresql" in conn.dialect.name else sa.String(20),
                nullable=False,
            ),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("details", sa.JSON(), nullable=True),
            sa.Column("timestamp", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["deployment_id"],
                ["droq_deployment.id"],
                name="fk_droq_deployment_log_deployment_id_droq_deployment",
            ),
            sa.ForeignKeyConstraint(
                ["workflow_id"],
                ["flow.id"],
                name="fk_droq_deployment_log_workflow_id_flow",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_droq_deployment_log"),
        )
        
        # Create indexes for droq_deployment_log
        op.create_index("ix_droq_deployment_log_deployment_id", "droq_deployment_log", ["deployment_id"])
        op.create_index("ix_droq_deployment_log_workflow_id", "droq_deployment_log", ["workflow_id"])
        op.create_index("ix_droq_deployment_log_timestamp", "droq_deployment_log", ["timestamp"])
        op.create_index("ix_droq_deployment_log_stage", "droq_deployment_log", ["stage"])
        op.create_index("ix_droq_deployment_log_level", "droq_deployment_log", ["log_level"])
    
    # Create droq_artifact table
    if not migration.table_exists("droq_artifact", conn):
        op.create_table(
            "droq_artifact",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("deployment_id", sa.Uuid(), nullable=False),
            sa.Column("workflow_id", sa.Uuid(), nullable=False),
            sa.Column(
                "artifact_type",
                artifact_type_enum if "postgresql" in conn.dialect.name else sa.String(20),
                nullable=False,
            ),
            sa.Column("file_path", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column(
                "storage_backend",
                storage_backend_enum if "postgresql" in conn.dialect.name else sa.String(20),
                nullable=False,
            ),
            sa.Column("storage_path", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column("content", sa.Text(), nullable=True),
            sa.Column("size", sa.Integer(), nullable=False),
            sa.Column("checksum", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["deployment_id"],
                ["droq_deployment.id"],
                name="fk_droq_artifact_deployment_id_droq_deployment",
            ),
            sa.ForeignKeyConstraint(
                ["workflow_id"],
                ["flow.id"],
                name="fk_droq_artifact_workflow_id_flow",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_droq_artifact"),
        )
        
        # Create indexes for droq_artifact
        op.create_index("ix_droq_artifact_deployment_id", "droq_artifact", ["deployment_id"])
        op.create_index("ix_droq_artifact_workflow_id", "droq_artifact", ["workflow_id"])
        op.create_index("ix_droq_artifact_type", "droq_artifact", ["artifact_type"])
        op.create_index("ix_droq_artifact_file_path", "droq_artifact", ["file_path"])


def downgrade() -> None:
    conn = op.get_bind()
    
    # Drop indexes first
    if migration.table_exists("droq_artifact", conn):
        op.drop_index("ix_droq_artifact_file_path", table_name="droq_artifact")
        op.drop_index("ix_droq_artifact_type", table_name="droq_artifact")
        op.drop_index("ix_droq_artifact_workflow_id", table_name="droq_artifact")
        op.drop_index("ix_droq_artifact_deployment_id", table_name="droq_artifact")
    
    if migration.table_exists("droq_deployment_log", conn):
        op.drop_index("ix_droq_deployment_log_level", table_name="droq_deployment_log")
        op.drop_index("ix_droq_deployment_log_stage", table_name="droq_deployment_log")
        op.drop_index("ix_droq_deployment_log_timestamp", table_name="droq_deployment_log")
        op.drop_index("ix_droq_deployment_log_workflow_id", table_name="droq_deployment_log")
        op.drop_index("ix_droq_deployment_log_deployment_id", table_name="droq_deployment_log")
    
    # Drop tables
    if migration.table_exists("droq_artifact", conn):
        op.drop_table("droq_artifact")
    
    if migration.table_exists("droq_deployment_log", conn):
        op.drop_table("droq_deployment_log")
    
    # Drop enum types for PostgreSQL
    if "postgresql" in conn.dialect.name:
        conn.execute(sa.text("DROP TYPE IF EXISTS storage_backend_enum"))
        conn.execute(sa.text("DROP TYPE IF EXISTS artifact_type_enum"))
        conn.execute(sa.text("DROP TYPE IF EXISTS deployment_stage_enum"))
        conn.execute(sa.text("DROP TYPE IF EXISTS log_level_enum"))

