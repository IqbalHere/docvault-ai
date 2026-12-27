import uuid
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from pgvector.django import HnswIndex, VectorField
from apps.documents.models import Document


class DocumentChunk(models.Model):
    """Chunked document representation with 1536-dim dense vector & PostgreSQL FTS vector."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        Document, on_delete=models.CASCADE, related_name='chunks'
    )
    page_number = models.IntegerField(default=1)
    chunk_index = models.IntegerField(default=0)
    content = models.TextField()
    embedding = VectorField(dimensions=1536, null=True, blank=True)
    search_vector = SearchVectorField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['page_number', 'chunk_index']
        indexes = [
            HnswIndex(
                name='chunk_embedding_hnsw_idx',
                fields=['embedding'],
                m=16,
                ef_construction=64,
                opclasses=['vector_cosine_ops'],
            ),
            GinIndex(
                name='chunk_search_vector_gin_idx',
                fields=['search_vector'],
            ),
        ]

    def __str__(self) -> str:
        return f"{self.document.title} [p.{self.page_number} #{self.chunk_index}]"
