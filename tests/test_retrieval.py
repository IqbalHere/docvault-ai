"""Hybrid Search (HNSW + GIN + RRF), SSE streaming, rate limiting, and eval tests."""

import json
import pytest
from asgiref.sync import async_to_sync
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.documents.models import Document
from apps.evals.models import QueryLog
from apps.rag.services import ingest_document, search_similar_chunks_hybrid


async def _collect_streaming_response(resp) -> str:
    """Drain an async or sync StreamingHttpResponse into UTF-8 text."""
    chunks = []
    if getattr(resp, 'is_async', False):
        async for chunk in resp.streaming_content:
            chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode('utf-8'))
    else:
        for chunk in resp:
            chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode('utf-8'))
    return b''.join(chunks).decode('utf-8')


@pytest.mark.django_db
def test_hybrid_rrf_ranks_exact_alphanumeric_code_above_dense_only_distractors(rbac_world):
    """
    RRF combining pgvector HNSW + PostgreSQL GIN SearchVector must rank a chunk
    containing an exact code higher than semantically similar chunks without the code.
    """
    decoy_md = SimpleUploadedFile(
        'decoy.md',
        (
            b'# General Expense Policy Overview\n\n'
            b'Employees submit expense reimbursement forms for equipment, home office stipends, '
            b'and travel claims through the internal portal for finance review and approval.'
        ),
        content_type='text/markdown',
    )
    decoy_doc = Document.objects.create(
        organization=rbac_world['org_a'],
        title='Expense Overview Distractor',
        original_filename='decoy.md',
        file=decoy_md,
        uploaded_by=rbac_world['finance_admin'],
    )
    decoy_doc.allowed_departments.set([rbac_world['a_finance']])
    ingest_document(str(decoy_doc.id))

    hits = search_similar_chunks_hybrid(
        'What is the reimbursement cap REIMB-CAP-15000?',
        rbac_world['finance_admin'],
        limit=5,
    )
    assert len(hits) >= 1
    top_hit = hits[0]
    assert 'REIMB-CAP-15000' in top_hit.chunk.content
    assert top_hit.sparse_rank is not None
    assert top_hit.dense_rank is not None
    expected_rrf = (1.0 / (60 + top_hit.dense_rank)) + (1.0 / (60 + top_hit.sparse_rank))
    assert abs(top_hit.rrf_score - expected_rrf) < 1e-9


@pytest.mark.django_db
def test_sse_streaming_endpoint_logs_query_and_allows_feedback(client, rbac_world):
    """POST /chat/stream/ streams citations, tokens, done SSE events and persists QueryLog."""
    client.force_login(rbac_world['finance_admin'])

    resp = client.post(
        '/chat/stream/',
        data=json.dumps({'question': 'What is REIMB-CAP-15000?'}),
        content_type='application/json',
    )
    assert resp.status_code == 200
    assert 'text/event-stream' in resp['Content-Type']

    raw_stream = async_to_sync(_collect_streaming_response)(resp)
    assert 'event: citations' in raw_stream
    assert 'event: token' in raw_stream
    assert 'event: done' in raw_stream
    assert 'REIMB-CAP-15000' in raw_stream

    log = QueryLog.objects.filter(user=rbac_world['finance_admin']).first()
    assert log is not None
    assert len(log.cited_chunk_ids) >= 1

    fb_resp = client.post(
        f'/evals/feedback/{log.id}/',
        data=json.dumps({'feedback': 1}),
        content_type='application/json',
        HTTP_ACCEPT='application/json',
    )
    assert fb_resp.status_code == 200
    log.refresh_from_db()
    assert log.feedback == 1

    eval_resp = client.get('/evals/')
    assert eval_resp.status_code == 200
    assert 'REIMB-CAP-15000' in eval_resp.content.decode('utf-8')


@pytest.mark.django_db
def test_demo_rate_limit_blocks_after_20_queries_per_hour(client, rbac_world, settings):
    """Public demo profiles must enforce 20 queries/hour sliding window."""
    settings.DEMO_RATE_LIMIT_PER_HOUR = 3  # Exercise sliding window quickly in unit test
    client.force_login(rbac_world['eng_intern'])

    for _ in range(3):
        ok = client.post(
            '/api/v1/query/',
            data=json.dumps({'question': 'What is SEC-INC-P1?'}),
            content_type='application/json',
        )
        assert ok.status_code == 200

    blocked = client.post(
        '/api/v1/query/',
        data=json.dumps({'question': 'What is SEC-INC-P1?'}),
        content_type='application/json',
    )
    assert blocked.status_code == 429
    assert 'Retry-After' in blocked


@pytest.mark.django_db
def test_1_click_demo_login_and_health_endpoint(client, rbac_world, monkeypatch):
    """Verify POST /demo/login/<persona>/ and GET /api/health/ endpoints."""
    rbac_world['finance_admin'].username = 'finance_admin'
    rbac_world['finance_admin'].save(update_fields=['username'])

    assert client.get('/demo/login/finance-admin/').status_code == 405
    login_resp = client.post('/demo/login/finance-admin/')
    assert login_resp.status_code == 302
    assert login_resp.url == '/chat/'

    # Verify /api/health/ checks PostgreSQL + pgvector + Redis
    class _HealthyRedis:
        def ping(self):
            return True

    monkeypatch.setattr('apps.rag.api_views.redis.Redis.from_url', lambda *a, **kw: _HealthyRedis())
    health_resp = client.get('/api/health/')
    assert health_resp.status_code == 200
    assert health_resp.json() == {
        'status': 'ok',
        'database': 'ok',
        'pgvector': 'ok',
        'redis': 'ok',
    }
