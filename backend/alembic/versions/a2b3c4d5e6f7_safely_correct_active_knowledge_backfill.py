"""safely correct active_knowledge_version_id backfill

Revision ID: a2b3c4d5e6f7
Revises: f5a6b7c8d9e0
Create Date: 2026-10-24 23:45:00.000000

What this migration does
------------------------
In migration f5a6b7c8d9e0, active_knowledge_version_id was unconditionally backfilled
from published_version_id for all documents where published_version_id was not null.

However, publication in the governance lifecycle only signifies institutional review
approval, not that the extraction, structure-aware chunking, and indexing pipeline has
executed and succeeded.

This forward-only migration safely reconciles active_knowledge_version_id:
1. For any document where active_knowledge_version_id is set:
   If the target document version lacks verifiable proof of completed processing
   (i.e. status = 'completed' in processing_jobs AND at least one record in document_chunks),
   active_knowledge_version_id is safely reset to NULL.
   The document remains fully published in governance (published_version_id is untouched),
   but is not falsely advertised as verified active knowledge until processed and promoted.
2. For any published document where the published_version_id HAS verified completed
   processing and existing chunks, ensures active_knowledge_version_id is correctly set.
"""

from alembic import op
import sqlalchemy as sa


revision = "a2b3c4d5e6f7"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Reset active_knowledge_version_id to NULL where processing is unverified
    op.execute(
        """
        UPDATE documents
        SET active_knowledge_version_id = NULL
        WHERE active_knowledge_version_id IS NOT NULL
          AND (
              -- Must have a completed processing job
              NOT EXISTS (
                  SELECT 1 FROM processing_jobs pj
                  WHERE pj.document_version_id = documents.active_knowledge_version_id
                    AND pj.status = 'completed'
              )
              OR
              -- Must have extracted chunks
              NOT EXISTS (
                  SELECT 1 FROM document_chunks dc
                  WHERE dc.document_version_id = documents.active_knowledge_version_id
              )
          );
        """
    )

    # 2. Populate active_knowledge_version_id for any published documents that DO have
    # verified completed processing and chunks, if not already set.
    op.execute(
        """
        UPDATE documents d
        SET active_knowledge_version_id = d.published_version_id
        WHERE d.published_version_id IS NOT NULL
          AND d.active_knowledge_version_id IS NULL
          AND EXISTS (
              SELECT 1 FROM processing_jobs pj
              WHERE pj.document_version_id = d.published_version_id
                AND pj.status = 'completed'
          )
          AND EXISTS (
              SELECT 1 FROM document_chunks dc
              WHERE dc.document_version_id = d.published_version_id
          );
        """
    )


def downgrade() -> None:
    # Revert to unconditional published_version_id mapping
    op.execute(
        """
        UPDATE documents
        SET active_knowledge_version_id = published_version_id
        WHERE published_version_id IS NOT NULL;
        """
    )
