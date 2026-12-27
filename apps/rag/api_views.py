import time
import redis
from django.conf import settings
from django.db import connection
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.evals.models import QueryLog
from .ratelimit import check_demo_rate_limit
from .serializers import RagQueryRequestSerializer
from .services import generate_grounded_answer, search_similar_chunks_hybrid


@api_view(['GET'])
@permission_classes([AllowAny])
def health_check(request):
    """System health check verifying PostgreSQL, pgvector extension, and Redis."""
    db_status = 'ok'
    pgvector_status = 'ok'
    redis_status = 'ok'
    overall_ok = True

    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            row = cursor.fetchone()
            if not row:
                pgvector_status = 'missing'
                overall_ok = False
    except Exception as exc:
        db_status = f'error: {exc}'
        pgvector_status = 'unknown'
        overall_ok = False

    try:
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0)
        if not client.ping():
            redis_status = 'unavailable'
            overall_ok = False
    except Exception as exc:
        redis_status = f'error: {exc}'
        overall_ok = False

    payload = {
        'status': 'ok' if overall_ok else 'degraded',
        'database': db_status,
        'pgvector': pgvector_status,
        'redis': redis_status,
    }
    return Response(
        payload,
        status=status.HTTP_200_OK if overall_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class RagQueryAPIView(APIView):
    """RBAC-scoped programmatic RAG query endpoint (Token or Session auth)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RagQueryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        rate_result = check_demo_rate_limit(request, request.user)
        if not rate_result.allowed:
            return Response(
                {
                    'detail': (
                        f'Demo rate limit exceeded ({rate_result.limit} queries/hour). '
                        f'Retry after {rate_result.retry_after_seconds} seconds.'
                    )
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={'Retry-After': str(rate_result.retry_after_seconds)},
            )

        question = serializer.validated_data['question']
        limit = serializer.validated_data.get('limit', 5)

        started = time.perf_counter()
        hits = search_similar_chunks_hybrid(question, request.user, limit=limit)
        answer, tokens_used = generate_grounded_answer(question, hits)
        latency_ms = int((time.perf_counter() - started) * 1000)

        citations = [hit.to_citation_dict() for hit in hits]
        log_entry = QueryLog.objects.create(
            user=request.user,
            organization=request.user.organization,
            question=question,
            answer=answer,
            cited_chunk_ids=[c['chunk_id'] for c in citations],
            latency_ms=latency_ms,
            ttft_ms=latency_ms,
            tokens_used=tokens_used,
        )

        return Response(
            {
                'query_log_id': str(log_entry.id),
                'question': question,
                'answer': answer,
                'citations': citations,
                'latency_ms': latency_ms,
                'tokens_used': tokens_used,
            },
            status=status.HTTP_200_OK,
        )
