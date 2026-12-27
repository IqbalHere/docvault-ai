import uuid
from pathlib import Path
from django.conf import settings
from django.db import models
from django.utils import timezone
from apps.accounts.models import Department, Organization


def document_upload_path(instance, filename: str) -> str:
    """Generate a randomized UUID storage path to prevent directory traversal."""
    ext = Path(filename).suffix.lower()
    if ext not in {'.pdf', '.md'}:
        ext = ''
    now = timezone.now()
    return f"documents/{now:%Y/%m}/{uuid.uuid4().hex}{ext}"


class Document(models.Model):
    """Uploaded document metadata and asynchronous ingestion lifecycle."""

    STATUS_PENDING = 'pending'
    STATUS_INDEXING = 'indexing'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'

    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_INDEXING, 'Indexing'),
        (STATUS_READY, 'Ready'),
        (STATUS_FAILED, 'Failed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name='documents'
    )
    allowed_departments = models.ManyToManyField(
        Department, related_name='accessible_documents'
    )
    title = models.CharField(max_length=255)
    original_filename = models.CharField(max_length=255, blank=True, default='')
    file = models.FileField(upload_to=document_upload_path)
    file_size = models.PositiveIntegerField(default=0)
    mime_type = models.CharField(max_length=100, blank=True, default='')
    page_count = models.PositiveIntegerField(default=0)
    chunk_count = models.PositiveIntegerField(default=0)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    error_message = models.TextField(blank=True, null=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='uploaded_documents',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return self.title
