import logging
from celery import shared_task
from apps.rag.services import ingest_document

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=2, default_retry_delay=5)
def process_document_task(self, document_id: str) -> dict:
    """Asynchronous Celery worker task for parsing, chunking, embedding, and indexing a document."""
    logger.info('Starting async ingestion for document_id=%s', document_id)
    success = ingest_document(document_id)
    return {'document_id': document_id, 'success': success}
