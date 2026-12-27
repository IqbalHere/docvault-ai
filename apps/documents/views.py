from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from apps.accounts.models import User
from .forms import DocumentUploadForm
from .models import Document
from .tasks import process_document_task


def _get_visible_documents_queryset(user):
    """Scope visible documents strictly to user's organization and authorized departments."""
    if not user.organization_id:
        return Document.objects.none()
    qs = (
        Document.objects.filter(organization=user.organization)
        .select_related('uploaded_by', 'organization')
        .prefetch_related('allowed_departments')
    )
    if user.is_superuser or user.role == User.ROLE_ORG_ADMIN:
        return qs
    user_depts = user.departments.all()
    if not user_depts.exists():
        return Document.objects.none()
    return qs.filter(allowed_departments__in=user_depts).distinct()


@login_required
def document_list(request):
    """Document Vault interface with RBAC-scoped listing and async Celery uploads."""
    documents = _get_visible_documents_queryset(request.user)
    has_active_jobs = documents.filter(
        status__in=[Document.STATUS_PENDING, Document.STATUS_INDEXING]
    ).exists()

    if request.method == 'POST':
        if not request.user.can_upload_documents:
            return HttpResponseForbidden(
                'Your role is read-only and cannot upload or tag documents.'
            )
        form = DocumentUploadForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            uploaded_file = form.cleaned_data['file']
            doc = form.save(commit=False)
            doc.organization = request.user.organization
            doc.uploaded_by = request.user
            doc.original_filename = uploaded_file.name
            doc.file_size = uploaded_file.size
            doc.mime_type = getattr(form, 'detected_mime_type', '')
            doc.status = Document.STATUS_PENDING
            doc.save()
            form.save_m2m()

            doc_id = str(doc.id)
            transaction.on_commit(lambda: process_document_task.delay(doc_id))
            messages.success(
                request,
                f'"{doc.title}" queued for asynchronous extraction and indexing.',
            )
            return redirect('document_list')
    else:
        form = DocumentUploadForm(user=request.user) if request.user.can_upload_documents else None

    return render(
        request,
        'documents/document_list.html',
        {
            'documents': documents,
            'form': form,
            'has_active_jobs': has_active_jobs,
        },
    )


@login_required
def document_status_partial(request):
    """HTMX partial returning live status rows (Pending -> Indexing -> Ready / Failed)."""
    documents = _get_visible_documents_queryset(request.user)
    has_active_jobs = documents.filter(
        status__in=[Document.STATUS_PENDING, Document.STATUS_INDEXING]
    ).exists()
    return render(
        request,
        'documents/partials/document_rows.html',
        {
            'documents': documents,
            'has_active_jobs': has_active_jobs,
        },
    )


@login_required
@require_POST
def retry_document(request, doc_id):
    """Retry asynchronous ingestion for a failed document."""
    if not request.user.can_upload_documents:
        return HttpResponseForbidden('Permission denied.')

    doc = get_object_or_404(_get_visible_documents_queryset(request.user), id=doc_id)
    doc.status = Document.STATUS_PENDING
    doc.error_message = ''
    doc.save(update_fields=['status', 'error_message', 'updated_at'])
    transaction.on_commit(lambda: process_document_task.delay(str(doc.id)))
    messages.info(request, f'Retrying ingestion for "{doc.title}".')
    return redirect('document_list')


@login_required
@require_POST
def delete_document(request, doc_id):
    """Delete a document and its underlying file/chunks."""
    if not request.user.can_upload_documents:
        return HttpResponseForbidden('Permission denied.')

    doc = get_object_or_404(_get_visible_documents_queryset(request.user), id=doc_id)
    title = doc.title
    if doc.file:
        doc.file.delete(save=False)
    doc.delete()
    messages.success(request, f'Deleted "{title}".')
    return redirect('document_list')
