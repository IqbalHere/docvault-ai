import json
import time
from asgiref.sync import sync_to_async
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from apps.evals.models import QueryLog
from .ratelimit import check_demo_rate_limit
from .services import (
    count_tokens,
    get_authorized_chunks_queryset,
    search_similar_chunks_hybrid,
    stream_grounded_answer,
)


def _get_persona_prompts(user) -> list[str]:
    """Suggested prompts that demonstrate RBAC and Hybrid Search capabilities."""
    dept_names = {d.lower() for d in user.departments.values_list('name', flat=True)}
    prompts = [
        'What are our core working hours and policy code for extended remote work?',
        'How quickly must we acknowledge a P1 critical production incident?',
        'Who receives Executive Compensation Bonuses for Q4 and what is EXEC-COMP-Q4-2026?',
        'What is the reimbursement cap for REIMB-CAP-15000 and who approves it?',
    ]
    if 'engineering' in dept_names and 'finance' not in dept_names:
        prompts.append('Which hardware MFA policy governs VPC-PROD-HYD access?')
    return prompts


@login_required
def chat_workspace(request):
    """Conversational RAG workspace with SSE streaming and slide-out citations."""
    recent_logs = (
        QueryLog.objects.filter(user=request.user)
        .order_by('-created_at')[:5]
    )
    user_departments = list(request.user.departments.values_list('name', flat=True))
    return render(
        request,
        'rag/chat.html',
        {
            'recent_logs': recent_logs,
            'user_departments': user_departments,
            'sample_prompts': _get_persona_prompts(request.user),
        },
    )


async def chat_stream(request):
    """Async Server-Sent Events (SSE) endpoint streaming grounded RAG responses."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed. Use POST.'}, status=405)

    user = await request.auser()
    if not user or not user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)

    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Invalid JSON payload.'}, status=400)
        question = (payload.get('question') or payload.get('q') or '').strip()
    else:
        question = (request.POST.get('question') or request.POST.get('q') or '').strip()

    if not question:
        return JsonResponse({'error': 'Question cannot be empty.'}, status=400)
    if len(question) > 2000:
        return JsonResponse({'error': 'Question exceeds 2000 character limit.'}, status=400)

    rate_result = await sync_to_async(check_demo_rate_limit)(request, user)
    if not rate_result.allowed:
        return JsonResponse(
            {
                'error': (
                    f'Demo rate limit exceeded ({rate_result.limit} queries/hour). '
                    f'Try again in {rate_result.retry_after_seconds} seconds.'
                ),
                'retry_after_seconds': rate_result.retry_after_seconds,
            },
            status=429,
            headers={'Retry-After': str(rate_result.retry_after_seconds)},
        )

    started = time.perf_counter()

    def _retrieve_and_serialize():
        found_hits = search_similar_chunks_hybrid(question, user, limit=5)
        return found_hits, [h.to_citation_dict() for h in found_hits]

    hits, citations = await sync_to_async(_retrieve_and_serialize)()
    retrieval_ms = int((time.perf_counter() - started) * 1000)
    user_id = user.id
    organization_id = user.organization_id

    def _format_sse(event: str, data: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(data)}\n\n"

    async def event_stream():
        yield _format_sse(
            'citations',
            {
                'citations': citations,
                'retrieval_ms': retrieval_ms,
                'rate_remaining': rate_result.remaining,
            },
        )

        answer_parts: list[str] = []
        ttft_ms: int | None = None
        reported_tokens: int | None = None

        async for token, total_tokens in stream_grounded_answer(question, hits):
            if token:
                if ttft_ms is None:
                    ttft_ms = int((time.perf_counter() - started) * 1000)
                answer_parts.append(token)
                yield _format_sse('token', {'delta': token})
            if total_tokens is not None:
                reported_tokens = total_tokens

        full_answer = ''.join(answer_parts).strip()
        total_latency_ms = int((time.perf_counter() - started) * 1000)
        if ttft_ms is None:
            ttft_ms = total_latency_ms
        if reported_tokens is None:
            reported_tokens = count_tokens(question) + count_tokens(full_answer)

        cited_ids = [c['chunk_id'] for c in citations]
        log_entry = await sync_to_async(QueryLog.objects.create)(
            user_id=user_id,
            organization_id=organization_id,
            question=question,
            answer=full_answer,
            cited_chunk_ids=cited_ids,
            latency_ms=total_latency_ms,
            ttft_ms=ttft_ms,
            tokens_used=reported_tokens,
        )

        yield _format_sse(
            'done',
            {
                'query_log_id': str(log_entry.id),
                'latency_ms': total_latency_ms,
                'ttft_ms': ttft_ms,
                'tokens_used': reported_tokens,
                'citations': citations,
            },
        )

    response = StreamingHttpResponse(event_stream(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache, no-transform'
    response['X-Accel-Buffering'] = 'no'
    return response


@login_required
def chunk_detail(request, chunk_id):
    """RBAC-enforced citation drawer payload returning verbatim chunk text and metadata."""
    authorized = get_authorized_chunks_queryset(request.user).select_related(
        'document', 'document__organization'
    ).prefetch_related('document__allowed_departments')
    chunk = get_object_or_404(authorized, id=chunk_id)

    data = {
        'chunk_id': str(chunk.id),
        'document_id': str(chunk.document_id),
        'document_title': chunk.document.title,
        'organization': chunk.document.organization.name,
        'departments': list(chunk.document.allowed_departments.values_list('name', flat=True)),
        'page_number': chunk.page_number,
        'chunk_index': chunk.chunk_index,
        'content': chunk.content,
        'created_at': chunk.document.created_at.isoformat(),
    }
    return JsonResponse(data)
