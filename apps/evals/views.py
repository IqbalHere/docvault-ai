import json
import math
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Q, Sum
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST
from apps.accounts.models import User
from .models import EvalRun, QueryLog


@login_required
def eval_dashboard(request):
    """RAG Evaluation & Observability Dashboard (/evals)."""
    if not request.user.can_view_evals:
        return HttpResponseForbidden(
            'Observability dashboard requires Admin, Department Lead, or Demo permissions.'
        )

    logs_qs = QueryLog.objects.select_related('user', 'organization')
    if not request.user.is_superuser and request.user.organization_id:
        logs_qs = logs_qs.filter(
            Q(organization=request.user.organization) | Q(user=request.user)
        )

    feedback_filter = request.GET.get('feedback', 'all').strip().lower()
    search_q = request.GET.get('q', '').strip()

    agg = logs_qs.aggregate(
        avg_latency=Avg('latency_ms'),
        avg_ttft=Avg('ttft_ms'),
        total_tokens=Sum('tokens_used'),
    )
    total_queries = logs_qs.count()
    latencies = sorted(logs_qs.values_list('latency_ms', flat=True))
    p95_latency = 0
    if latencies:
        idx = max(0, min(len(latencies) - 1, math.ceil(0.95 * len(latencies)) - 1))
        p95_latency = latencies[idx]

    positive_count = logs_qs.filter(feedback=QueryLog.FEEDBACK_POSITIVE).count()
    negative_count = logs_qs.filter(feedback=QueryLog.FEEDBACK_NEGATIVE).count()
    rated_total = positive_count + negative_count
    positive_ratio = round((positive_count / rated_total) * 100, 1) if rated_total else None

    filtered_logs = logs_qs
    if feedback_filter == '1':
        filtered_logs = filtered_logs.filter(feedback=QueryLog.FEEDBACK_POSITIVE)
    elif feedback_filter == '-1':
        filtered_logs = filtered_logs.filter(feedback=QueryLog.FEEDBACK_NEGATIVE)
    elif feedback_filter == 'unrated':
        filtered_logs = filtered_logs.filter(feedback__isnull=True)

    if search_q:
        filtered_logs = filtered_logs.filter(
            Q(question__icontains=search_q) | Q(answer__icontains=search_q)
        )

    latest_eval = EvalRun.objects.first()
    eval_history = EvalRun.objects.all()[:5]

    return render(
        request,
        'evals/dashboard.html',
        {
            'total_queries': total_queries,
            'avg_latency_ms': round(agg['avg_latency'] or 0),
            'avg_ttft_ms': round(agg['avg_ttft'] or 0),
            'p95_latency_ms': p95_latency,
            'total_tokens': agg['total_tokens'] or 0,
            'positive_count': positive_count,
            'negative_count': negative_count,
            'positive_ratio': positive_ratio,
            'logs': filtered_logs[:50],
            'feedback_filter': feedback_filter,
            'search_q': search_q,
            'latest_eval': latest_eval,
            'eval_history': eval_history,
        },
    )


@login_required
@require_POST
def submit_feedback(request, log_id):
    """Persist +1 / -1 user feedback rating on a QueryLog record."""
    log_entry = get_object_or_404(QueryLog, id=log_id)

    is_owner = log_entry.user_id == request.user.id
    is_org_admin = (
        request.user.role == User.ROLE_ORG_ADMIN
        and log_entry.organization_id == request.user.organization_id
    )
    if not (is_owner or is_org_admin or request.user.is_superuser):
        return HttpResponseForbidden('You cannot rate another user query log.')

    raw_val = request.POST.get('feedback')
    if raw_val is None and request.content_type and 'application/json' in request.content_type:
        try:
            body = json.loads(request.body.decode('utf-8') or '{}')
            raw_val = body.get('feedback')
        except json.JSONDecodeError:
            return HttpResponseBadRequest('Invalid JSON.')

    try:
        val = int(raw_val)
    except (TypeError, ValueError):
        return HttpResponseBadRequest('Feedback must be 1 or -1.')

    if val not in (QueryLog.FEEDBACK_POSITIVE, QueryLog.FEEDBACK_NEGATIVE):
        return HttpResponseBadRequest('Feedback must be 1 or -1.')

    log_entry.feedback = val
    log_entry.save(update_fields=['feedback'])

    if 'application/json' in (request.headers.get('Accept') or '') or (
        request.content_type and 'application/json' in request.content_type
    ):
        return JsonResponse({'query_log_id': str(log_entry.id), 'feedback': log_entry.feedback})

    return render(request, 'evals/partials/feedback_controls.html', {'log': log_entry})
