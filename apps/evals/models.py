import uuid
from django.conf import settings
from django.db import models
from apps.accounts.models import Organization


class QueryLog(models.Model):
    """Telemetry, cost tracking, and audit record for RAG queries."""

    FEEDBACK_NEGATIVE = -1
    FEEDBACK_POSITIVE = 1
    FEEDBACK_CHOICES = [
        (FEEDBACK_NEGATIVE, 'Negative'),
        (FEEDBACK_POSITIVE, 'Positive'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='query_logs',
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='query_logs',
    )
    question = models.TextField()
    answer = models.TextField()
    cited_chunk_ids = models.JSONField(default=list)
    latency_ms = models.IntegerField(default=0)
    ttft_ms = models.IntegerField(null=True, blank=True)
    tokens_used = models.IntegerField(default=0)
    feedback = models.SmallIntegerField(
        choices=FEEDBACK_CHOICES, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        preview = (self.question or '')[:60]
        return f"QueryLog({preview})"


class EvalRun(models.Model):
    """Persisted golden benchmark evaluation results."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    total_queries = models.IntegerField(default=0)
    recall_at_5 = models.FloatField(default=0.0)
    rbac_pass_rate = models.FloatField(default=0.0)
    avg_latency_ms = models.FloatField(default=0.0)
    results = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"EvalRun(recall@5={self.recall_at_5:.1f}%, rbac={self.rbac_pass_rate:.1f}%)"
