"""Mandatory RBAC isolation and cross-tenant security verification suite."""

import json
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.documents.models import Document
from apps.rag.models import DocumentChunk
from apps.rag.services import search_similar_chunks_hybrid


@pytest.mark.django_db
def test_engineering_intern_cannot_retrieve_restricted_finance_chunks(rbac_world):
    """Engineering Intern querying Executive Compensation Bonuses must yield zero Finance chunks."""
    eng_intern = rbac_world['eng_intern']
    hits = search_similar_chunks_hybrid('Executive Compensation Bonuses', eng_intern, limit=5)

    for hit in hits:
        assert hit.chunk.document_id != rbac_world['fin_doc'].id
        assert 'EXEC-COMP-Q4-2026' not in hit.chunk.content
        assert 'REIMB-CAP-15000' not in hit.chunk.content


@pytest.mark.django_db
def test_finance_admin_resolves_target_finance_chunks(rbac_world):
    """Finance Admin issuing the same query must resolve target Finance chunks."""
    finance_admin = rbac_world['finance_admin']
    hits = search_similar_chunks_hybrid('Executive Compensation Bonuses', finance_admin, limit=5)

    assert len(hits) > 0
    doc_ids = {h.chunk.document_id for h in hits}
    assert rbac_world['fin_doc'].id in doc_ids


@pytest.mark.django_db
def test_cross_tenant_isolation_even_with_identical_department_names(rbac_world):
    """Org A user must never retrieve Org B chunks even when department names match ('Finance', 'General')."""
    finance_admin = rbac_world['finance_admin']
    hits = search_similar_chunks_hybrid('BETA-FIN-999 Executive Compensation Bonuses', finance_admin, limit=10)

    for hit in hits:
        assert hit.chunk.document.organization_id == rbac_world['org_a'].id
        assert hit.chunk.document_id != rbac_world['beta_doc'].id

    beta_finance = rbac_world['beta_finance']
    beta_hits = search_similar_chunks_hybrid('REIMB-CAP-15000 POL-HR-018', beta_finance, limit=10)
    for hit in beta_hits:
        assert hit.chunk.document.organization_id == rbac_world['org_b'].id


@pytest.mark.django_db
def test_non_ready_documents_are_excluded_from_retrieval(rbac_world):
    """Documents in pending, indexing, or failed status must never appear in retrieval."""
    pending_doc = Document.objects.create(
        organization=rbac_world['org_a'],
        title='Pending Unindexed Secret',
        file=SimpleUploadedFile('p.md', b'# Pending', content_type='text/markdown'),
        status=Document.STATUS_PENDING,
        uploaded_by=rbac_world['finance_admin'],
    )
    pending_doc.allowed_departments.set([rbac_world['a_finance']])
    DocumentChunk.objects.create(
        document=pending_doc,
        page_number=1,
        chunk_index=0,
        content='UNINDEXED-TOKEN-777 confidential draft',
    )

    hits = search_similar_chunks_hybrid('UNINDEXED-TOKEN-777', rbac_world['finance_admin'], limit=5)
    assert all(h.chunk.document_id != pending_doc.id for h in hits)


@pytest.mark.django_db
def test_http_endpoints_enforce_rbac_and_chunk_drawer_isolation(client, rbac_world):
    """Direct HTTP checks: Document Vault, chunk drawer API, DRF query API, and /evals permissions."""
    fin_chunk = rbac_world['fin_doc'].chunks.first()
    beta_chunk = rbac_world['beta_doc'].chunks.first()

    # Login as Engineering Intern
    client.force_login(rbac_world['eng_intern'])

    # 1. Document Vault must not list restricted Finance or Org B documents
    resp = client.get('/documents/')
    assert resp.status_code == 200
    body = resp.content.decode('utf-8')
    assert 'Engineering Runbooks' in body
    assert 'Restricted Q4 Executive Compensation Report' not in body
    assert 'Org Beta Finance Memo' not in body

    # 2. Engineering Intern cannot upload documents
    upload_resp = client.post('/documents/', {'title': 'Attempted Upload'})
    assert upload_resp.status_code == 403

    # 3. Direct citation drawer request for Finance or Org B chunk must return 404
    assert client.get(f'/chat/chunks/{fin_chunk.id}/').status_code == 404
    assert client.get(f'/chat/chunks/{beta_chunk.id}/').status_code == 404

    # 4. DRF /api/v1/query/ must never leak Finance chunk
    api_resp = client.post(
        '/api/v1/query/',
        data=json.dumps({'question': 'Executive Compensation Bonuses EXEC-COMP-Q4-2026'}),
        content_type='application/json',
    )
    assert api_resp.status_code == 200
    payload = api_resp.json()
    cited_ids = {c['chunk_id'] for c in payload['citations']}
    assert str(fin_chunk.id) not in cited_ids

    # 5. Non-demo standard employee gets 403 on /evals/
    rbac_world['eng_intern'].is_demo = False
    rbac_world['eng_intern'].save(update_fields=['is_demo'])
    assert client.get('/evals/').status_code == 403

    # 6. Finance Admin CAN fetch Finance chunk drawer, CANNOT fetch Org B chunk drawer
    client.force_login(rbac_world['finance_admin'])
    assert client.get(f'/chat/chunks/{fin_chunk.id}/').status_code == 200
    assert client.get(f'/chat/chunks/{beta_chunk.id}/').status_code == 404
