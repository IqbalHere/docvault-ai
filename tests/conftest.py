import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.accounts.models import Department, Organization, User
from apps.documents.models import Document
from apps.rag.services import ingest_document


@pytest.fixture(autouse=True)
def isolated_media_and_fast_embeddings(settings, tmp_path):
    """Isolate test file uploads and use fast deterministic 1536-d embeddings by default."""
    settings.MEDIA_ROOT = tmp_path / 'media'
    settings.EMBEDDING_PROVIDER = 'hash'
    settings.LLM_PROVIDER = 'fallback'
    settings.CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        }
    }


@pytest.fixture
def rbac_world(db, tmp_path):
    """Create two isolated tenants with overlapping department names and seeded documents."""
    org_a = Organization.objects.create(name='Org Alpha', slug='org-alpha')
    org_b = Organization.objects.create(name='Org Beta', slug='org-beta')

    a_general = Department.objects.create(organization=org_a, name='General')
    a_finance = Department.objects.create(organization=org_a, name='Finance')
    a_eng = Department.objects.create(organization=org_a, name='Engineering')

    b_general = Department.objects.create(organization=org_b, name='General')
    b_finance = Department.objects.create(organization=org_b, name='Finance')

    finance_admin = User.objects.create_user(
        username='alpha_finance_admin',
        password='Password123!',
        organization=org_a,
        role=User.ROLE_DEPT_LEAD,
        is_demo=True,
    )
    finance_admin.departments.set([a_general, a_finance])

    eng_intern = User.objects.create_user(
        username='alpha_eng_intern',
        password='Password123!',
        organization=org_a,
        role=User.ROLE_EMPLOYEE,
        is_demo=True,
    )
    eng_intern.departments.set([a_general, a_eng])

    org_admin = User.objects.create_user(
        username='alpha_org_admin',
        password='Password123!',
        organization=org_a,
        role=User.ROLE_ORG_ADMIN,
        is_demo=False,
    )
    org_admin.departments.set([a_general, a_finance, a_eng])

    beta_finance = User.objects.create_user(
        username='beta_finance_lead',
        password='Password123!',
        organization=org_b,
        role=User.ROLE_DEPT_LEAD,
    )
    beta_finance.departments.set([b_general, b_finance])

    # Create & ingest documents
    fin_md = SimpleUploadedFile(
        'exec_comp.md',
        (
            b'# Restricted Q4 Executive Compensation Bonuses\n\n'
            b'Executive Compensation Bonuses under EXEC-COMP-Q4-2026 allocate 18% of EBITDA. '
            b'Home office reimbursement cap REIMB-CAP-15000 is INR 15,000 approved by People Ops.'
        ),
        content_type='text/markdown',
    )
    fin_doc = Document.objects.create(
        organization=org_a,
        title='Restricted Q4 Executive Compensation Report',
        original_filename='exec_comp.md',
        file=fin_md,
        uploaded_by=finance_admin,
    )
    fin_doc.allowed_departments.set([a_finance])
    assert ingest_document(str(fin_doc.id)) is True

    eng_md = SimpleUploadedFile(
        'eng_runbook.md',
        (
            b'# Engineering Runbooks\n\n'
            b'Critical outage alert SEC-INC-P1 must be acknowledged in 15 minutes. '
            b'Production VPC access VPC-PROD-HYD uses policy POL-ENG-042.'
        ),
        content_type='text/markdown',
    )
    eng_doc = Document.objects.create(
        organization=org_a,
        title='Engineering Runbooks',
        original_filename='eng_runbook.md',
        file=eng_md,
        uploaded_by=org_admin,
    )
    eng_doc.allowed_departments.set([a_eng])
    assert ingest_document(str(eng_doc.id)) is True

    gen_md = SimpleUploadedFile(
        'handbook.md',
        (
            b'# General Employee Handbook\n\n'
            b'Core working hours are 10:00 AM to 4:00 PM IST. '
            b'Extended remote work requires policy POL-HR-018.'
        ),
        content_type='text/markdown',
    )
    gen_doc = Document.objects.create(
        organization=org_a,
        title='General Employee Handbook',
        original_filename='handbook.md',
        file=gen_md,
        uploaded_by=org_admin,
    )
    gen_doc.allowed_departments.set([a_general])
    assert ingest_document(str(gen_doc.id)) is True

    beta_md = SimpleUploadedFile(
        'beta_secret.md',
        (
            b'# Beta Confidential Memo\n\n'
            b'Executive Compensation Bonuses for Org Beta and secret code BETA-FIN-999.'
        ),
        content_type='text/markdown',
    )
    beta_doc = Document.objects.create(
        organization=org_b,
        title='Org Beta Finance Memo',
        original_filename='beta_secret.md',
        file=beta_md,
        uploaded_by=beta_finance,
    )
    beta_doc.allowed_departments.set([b_finance, b_general])
    assert ingest_document(str(beta_doc.id)) is True

    return {
        'org_a': org_a,
        'org_b': org_b,
        'a_general': a_general,
        'a_finance': a_finance,
        'a_eng': a_eng,
        'finance_admin': finance_admin,
        'eng_intern': eng_intern,
        'org_admin': org_admin,
        'beta_finance': beta_finance,
        'fin_doc': fin_doc,
        'eng_doc': eng_doc,
        'gen_doc': gen_doc,
        'beta_doc': beta_doc,
    }
