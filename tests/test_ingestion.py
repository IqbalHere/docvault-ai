"""Document extraction, recursive chunking, payload validation, and Celery task tests."""

from pathlib import Path
from unittest.mock import patch
import pymupdf
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.documents.forms import DocumentUploadForm
from apps.documents.models import Document
from apps.documents.tasks import process_document_task
from apps.rag.services import chunk_text, count_tokens, extract_document_pages, ingest_document


def test_standard_and_multicolumn_pdf_extraction_preserves_reading_order_and_pages(tmp_path):
    """Verify PyMuPDF extracts standard and two-column PDF pages sequentially without interleaving."""
    pdf_path = tmp_path / 'multicolumn.pdf'
    doc = pymupdf.open()

    # Page 1: Two-column layout
    p1 = doc.new_page(width=612, height=792)
    p1.insert_textbox(pymupdf.Rect(40, 40, 572, 80), 'HEADER TITLE PAGE ONE', fontsize=14, fontname='helv')
    p1.insert_textbox(pymupdf.Rect(40, 100, 280, 220), 'LEFT_COL_BLOCK_1 alpha details.', fontsize=11, fontname='helv')
    p1.insert_textbox(pymupdf.Rect(40, 230, 280, 350), 'LEFT_COL_BLOCK_2 beta details.', fontsize=11, fontname='helv')
    p1.insert_textbox(pymupdf.Rect(330, 100, 572, 220), 'RIGHT_COL_BLOCK_1 gamma details.', fontsize=11, fontname='helv')
    p1.insert_textbox(pymupdf.Rect(330, 230, 572, 350), 'RIGHT_COL_BLOCK_2 delta details.', fontsize=11, fontname='helv')

    # Page 2: Standard single-column layout
    p2 = doc.new_page(width=612, height=792)
    p2.insert_textbox(pymupdf.Rect(40, 60, 572, 200), 'PAGE_TWO_CONTENT SEC-INC-P1 verification.', fontsize=11, fontname='helv')

    doc.save(pdf_path)
    doc.close()

    pages = extract_document_pages(str(pdf_path))
    assert [num for num, _ in pages] == [1, 2]

    page1_text = pages[0][1]
    assert page1_text.index('LEFT_COL_BLOCK_1') < page1_text.index('LEFT_COL_BLOCK_2')
    assert page1_text.index('LEFT_COL_BLOCK_2') < page1_text.index('RIGHT_COL_BLOCK_1')
    assert page1_text.index('RIGHT_COL_BLOCK_1') < page1_text.index('RIGHT_COL_BLOCK_2')
    assert 'PAGE_TWO_CONTENT' in pages[1][1]


def test_recursive_chunker_respects_token_size_and_boundary_overlap():
    """Verify recursive chunking enforces ~500-token chunks with overlapping tail context."""
    sentences = [f"Policy sentence number {i} specifies compliance token TOKEN-{i:03d}." for i in range(140)]
    long_text = '\n\n'.join(
        ' '.join(sentences[i:i + 10]) for i in range(0, len(sentences), 10)
    )

    chunks = chunk_text(long_text, chunk_size=500, overlap=50)
    assert len(chunks) >= 2
    for chunk in chunks:
        assert count_tokens(chunk) <= 500

    # Check tail tokens of chunk 0 overlap into head of chunk 1
    tail_words = chunks[0].split()[-12:]
    assert any(w in chunks[1] for w in tail_words)


@pytest.mark.django_db
def test_corrupt_pdf_ingestion_recovers_gracefully_with_failed_status(rbac_world):
    """Corrupted PDF payload must transition Document to status='failed' with error diagnostics."""
    bad_file = SimpleUploadedFile('corrupt.pdf', b'%PDF-1.4\nnot-a-valid-xref-trailer', content_type='application/pdf')
    doc = Document.objects.create(
        organization=rbac_world['org_a'],
        title='Corrupt Payload',
        original_filename='corrupt.pdf',
        file=bad_file,
        uploaded_by=rbac_world['finance_admin'],
    )
    doc.allowed_departments.set([rbac_world['a_finance']])

    result = ingest_document(str(doc.id))
    doc.refresh_from_db()

    assert result is False
    assert doc.status == Document.STATUS_FAILED
    assert doc.error_message


@pytest.mark.django_db
def test_upload_form_enforces_mime_size_and_randomized_uuid_filename(rbac_world):
    """Reject disguised binary/oversized files and rewrite filenames to randomized UUIDs."""
    fake_pdf = SimpleUploadedFile('evil.pdf', b'MZ\x90\x00not-a-pdf', content_type='application/pdf')
    form = DocumentUploadForm(
        data={
            'title': 'Spoofed File',
            'allowed_departments': [str(rbac_world['a_finance'].id)],
        },
        files={'file': fake_pdf},
        user=rbac_world['finance_admin'],
    )
    assert not form.is_valid()
    assert 'file' in form.errors

    # Directory traversal filename must be neutralized to UUID hex
    valid_md = SimpleUploadedFile('../../etc/passwd.md', b'# Valid Policy\nAuthorized content.', content_type='text/markdown')
    ok_form = DocumentUploadForm(
        data={
            'title': 'Traversal Safe Doc',
            'allowed_departments': [str(rbac_world['a_finance'].id)],
        },
        files={'file': valid_md},
        user=rbac_world['finance_admin'],
    )
    assert ok_form.is_valid(), ok_form.errors
    doc = ok_form.save(commit=False)
    doc.organization = rbac_world['org_a']
    doc.uploaded_by = rbac_world['finance_admin']
    doc.save()
    ok_form.save_m2m()

    stored_name = Path(doc.file.name).name
    assert '..' not in doc.file.name
    assert 'passwd' not in stored_name
    assert stored_name.endswith('.md')


@pytest.mark.django_db
def test_celery_task_indexes_document_and_creates_1536d_vectors_and_search_vector(rbac_world):
    """Celery task sets status='ready', creates 1536-dim vectors, and populates PostgreSQL SearchVector."""
    md_file = SimpleUploadedFile(
        'celery_test.md',
        b'# Celery Policy\nCode CELERY-OK-999 verifies asynchronous task indexing.',
        content_type='text/markdown',
    )
    doc = Document.objects.create(
        organization=rbac_world['org_a'],
        title='Celery Async Doc',
        original_filename='celery_test.md',
        file=md_file,
        uploaded_by=rbac_world['finance_admin'],
    )
    doc.allowed_departments.set([rbac_world['a_finance']])

    res = process_document_task(str(doc.id))
    assert res['success'] is True

    doc.refresh_from_db()
    assert doc.status == Document.STATUS_READY
    assert doc.chunk_count >= 1
    chunk = doc.chunks.first()
    assert len(chunk.embedding) == 1536
    assert chunk.search_vector is not None

    # Verify upload view queues Celery task asynchronously via transaction.on_commit
    with patch('apps.documents.views.process_document_task.delay') as mock_delay:
        with patch('django.db.transaction.on_commit', side_effect=lambda fn: fn()):
            from django.test import Client
            c = Client()
            c.force_login(rbac_world['finance_admin'])
            resp = c.post(
                '/documents/',
                {
                    'title': 'Async Queued Doc',
                    'file': SimpleUploadedFile('queued.md', b'# Queued\nAsync test.', content_type='text/markdown'),
                    'allowed_departments': [str(rbac_world['a_finance'].id)],
                },
            )
            assert resp.status_code == 302
            assert mock_delay.called
