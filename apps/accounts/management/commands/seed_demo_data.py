"""Idempotent management command to seed multi-tenant organizations, RBAC personas,
PDF/Markdown fixture documents, 1536-d embeddings, and initial telemetry."""

from pathlib import Path
import pymupdf
from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand
from django.db import transaction
from rest_framework.authtoken.models import Token

from apps.accounts.models import Department, Organization, User
from apps.documents.models import Document
from apps.evals.models import QueryLog
from apps.rag.services import generate_grounded_answer, ingest_document, search_similar_chunks_hybrid


GENERAL_HANDBOOK_MD = """# Meridian Labs — General Employee Handbook & Working Norms

**Document ID:** ML-HB-2026-GEN | **Classification:** Public Internal (All Employees)
**Support Desk:** ops-helpdesk@meridianlabs.example | **Security Hotline:** sec-oncall@meridianlabs.example

## 1. Core Working Hours & Hybrid Policy

Meridian Labs operates on a hybrid collaboration schedule. Core working hours are **10:00 AM to 4:00 PM IST**, Monday through Friday, with flexible start and finish windows outside core hours.

All employees collaborate in-office two days per week on **Tuesday and Thursday**. Remote-work exceptions exceeding five consecutive business days require written approval from a direct manager and People Operations under policy code **POL-HR-018**.

New joiners complete mandatory security and workplace orientation within five business days under onboarding checklist **HR-ONB-2026**.

## 2. Paid Time Off, Leave & Attendance

Full-time team members accrue paid leave monthly from their joining date. Leave requests under three days auto-route to the team lead; requests of five or more consecutive days require two weeks of advance notice.

- **Casual Leave (LEAVE-CL-12):** 12 days per year. No carryover; unused days lapse on December 31 each year.
- **Sick Leave (LEAVE-SL-10):** 10 days per year. Up to 5 unused days carry over; a medical note is required after 3 consecutive sick days.
- **Earned Leave (LEAVE-EL-18):** 18 days per year. Up to 30 days carry over with manager approval; unused days above the 30-day cap are encashed annually in the January payroll cycle.
- **Parental Leave (LEAVE-PL-90):** 90 days paid leave usable as a single or split block within 12 months with HR notification.
"""

ENGINEERING_PAGES = [
    (
        "Meridian Labs — Engineering Runbooks & Production Playbook (Page 1 of 3)\n"
        "Classification: Engineering Department Internal\n\n"
        "1. CI/CD Gates & Database Migration Policy\n"
        "All production pull requests require at least one peer approval and passing CI checks under gate CI-GATE-V2 "
        "before merging to the main branch.\n\n"
        "Schema migrations touching tables exceeding one million rows must run during the Tuesday maintenance window "
        "or follow zero-downtime expand-and-contract steps defined in runbook DB-MIG-007.\n\n"
        "Standard engineering laptops refresh every 36 months and must remain enrolled in mobile device management "
        "(MDM-ENROLL-V3) prior to accessing staging or production networks."
    ),
    (
        "Meridian Labs — Engineering Incident Response SLAs (Page 2 of 3)\n"
        "Classification: Engineering Department Internal\n\n"
        "2. Severity Tiers & Escalation Windows\n"
        "- Critical (P1) — Alert Code SEC-INC-P1: Acknowledge within 15 minutes. Page the primary on-call engineer "
        "and the CTO immediately. Publish a blameless postmortem within 48 hours.\n"
        "- High (P2) — Alert Code OPS-INC-P2: Acknowledge within 30 minutes. Notify the engineering lead and file "
        "a summary incident report within 72 hours.\n"
        "- Moderate (P3) — Alert Code OPS-INC-P3: Acknowledge within 4 hours and triage during the next sprint cycle."
    ),
    (
        "Meridian Labs — Production VPC Access & Failover Drills (Page 3 of 3)\n"
        "Classification: Engineering Department Internal\n\n"
        "3. Network Security & Recovery Procedures\n"
        "Access to production environment VPC-PROD-HYD requires hardware MFA and expires automatically after 4 hours "
        "using just-in-time elevation under policy POL-ENG-042.\n\n"
        "For broken production releases, execute Kubernetes rollback runbook K8S-RB-109 (`kubectl rollout undo`) and "
        "verify pod readiness probes within 5 minutes. Redis cache cluster failovers follow drill RDS-HA-204.\n\n"
        "Exporting customer PII to local developer workstations is strictly prohibited without Security Lead sign-off."
    ),
]

FINANCE_EXEC_COMP_PAGES = [
    (
        "Meridian Labs — Restricted Q4 Executive Compensation & Bonus Report (Page 1 of 2)\n"
        "Classification: Restricted — Finance & Executive Only\n\n"
        "1. Q4 Executive Compensation Bonuses (Code: EXEC-COMP-Q4-2026)\n"
        "The Board Compensation Committee approved the Restricted Q4 Executive Compensation Bonuses pool under "
        "authorization code FIN-AUD-991. Total executive bonus allocation equals 18% of Q4 adjusted EBITDA.\n\n"
        "- Chief Executive Officer (CEO): 1.40x target variable bonus multiplier.\n"
        "- Chief Financial Officer (CFO) & VP Engineering: 1.25x target variable bonus multiplier.\n"
        "- Executive RSU vesting tranche RSU-VEST-Q4 settles on January 15, 2027 following tax withholding."
    ),
    (
        "Meridian Labs — Expense Reimbursement Caps & Finance Approvals (Page 2 of 2)\n"
        "Classification: Restricted — Finance & Executive Only\n\n"
        "2. Approved Reimbursement Caps & Tax Compliance (TAX-IND-2026)\n"
        "Receipts must be submitted within 15 calendar days; itemized vendor GST details are mandatory for invoices above INR 2,000.\n\n"
        "- Home Office Stipend (REIMB-CAP-15000): Maximum limit INR 15,000 one-time per hire; approved by People Operations.\n"
        "- Monthly Broadband (REIMB-NET-1500): Maximum limit INR 1,500 per month; automated Finance review.\n"
        "- Learning & Courses (REIMB-EDU-25000): Maximum limit INR 25,000 annually; approved by Engineering Manager.\n"
        "- Domestic Client Travel (REIMB-TRV-8000): Maximum limit INR 8,000 per day; pre-approved by Department Head."
    ),
]

FINANCE_AUDIT_MD = """# Meridian Labs — Q4 Financial Audit & Procurement Controls

**Document ID:** FIN-CTRL-2026-Q4 | **Classification:** Restricted — Finance Only

## 1. Procurement Approval Thresholds

All external vendor contracts and software purchases exceeding INR 500,000 require dual sign-off from the CFO and Legal Counsel under procurement policy **PROC-LIM-500K**.

## 2. SOC2 Financial Change & Ledger Controls

Under control **SOC2-FIN-07**, Finance reconciles payroll disbursements and executive bonus accruals within five business days of quarter close. Immutable audit logs and tax ledgers are retained for seven years under retention rule **AUD-RET-7Y**.
"""

NORTHSTAR_MERGER_MD = """# Northstar Systems — Confidential Project Helios Brief

**Organization:** Northstar Systems | **Document Code:** NS-PROJ-HELIOS

Northstar Systems has authorized a confidential $48M acquisition reserve under **NS-PROJ-HELIOS** and an internal bonus target **NS-EXEC-BONUS-99** for Northstar Finance leadership. This tenant record must remain completely isolated from Meridian Labs.
"""


def _write_clean_pdf(path: Path, pages: list[str]) -> None:
    """Create a multi-page PDF with standard readable Helvetica fonts via PyMuPDF."""
    doc = pymupdf.open()
    for page_text in pages:
        page = doc.new_page(width=612, height=792)
        rect = pymupdf.Rect(50, 50, 562, 742)
        page.insert_textbox(rect, page_text, fontsize=11, fontname='helv', lineheight=1.35)
    doc.save(path)
    doc.close()


class Command(BaseCommand):
    help = 'Seed multi-tenant organizations, demo RBAC personas, documents, and initial telemetry.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force-reingest',
            action='store_true',
            help='Re-ingest fixture documents even if already seeded.',
        )

    def handle(self, *args, **options):
        force = options['force_reingest']
        seed_dir = Path(settings.MEDIA_ROOT) / 'seed_sources'
        seed_dir.mkdir(parents=True, exist_ok=True)

        with transaction.atomic():
            # Organization A: Meridian Labs
            meridian, _ = Organization.objects.get_or_create(
                slug='meridian-labs',
                defaults={'name': 'Meridian Labs'},
            )
            dept_general, _ = Department.objects.get_or_create(organization=meridian, name='General')
            dept_eng, _ = Department.objects.get_or_create(organization=meridian, name='Engineering')
            dept_fin, _ = Department.objects.get_or_create(organization=meridian, name='Finance')
            dept_exec, _ = Department.objects.get_or_create(organization=meridian, name='Executive')

            # Personas for Meridian Labs
            finance_admin, _ = User.objects.update_or_create(
                username='finance_admin',
                defaults={
                    'email': 'finance-admin@meridianlabs.example',
                    'organization': meridian,
                    'role': User.ROLE_DEPT_LEAD,
                    'is_demo': True,
                    'is_staff': False,
                },
            )
            finance_admin.set_password('DemoFinance!2026')
            finance_admin.save()
            finance_admin.departments.set([dept_general, dept_fin, dept_exec])

            eng_intern, _ = User.objects.update_or_create(
                username='eng_intern',
                defaults={
                    'email': 'eng-intern@meridianlabs.example',
                    'organization': meridian,
                    'role': User.ROLE_EMPLOYEE,
                    'is_demo': True,
                    'is_staff': False,
                },
            )
            eng_intern.set_password('DemoIntern!2026')
            eng_intern.save()
            eng_intern.departments.set([dept_general, dept_eng])

            meridian_admin, _ = User.objects.update_or_create(
                username='meridian_admin',
                defaults={
                    'email': 'admin@meridianlabs.example',
                    'organization': meridian,
                    'role': User.ROLE_ORG_ADMIN,
                    'is_demo': False,
                    'is_staff': True,
                },
            )
            meridian_admin.set_password('AdminVault!2026')
            meridian_admin.save()
            meridian_admin.departments.set([dept_general, dept_eng, dept_fin, dept_exec])
            Token.objects.get_or_create(user=meridian_admin)

            demo_guest, _ = User.objects.update_or_create(
                username='demo_guest',
                defaults={
                    'email': 'guest@meridianlabs.example',
                    'organization': meridian,
                    'role': User.ROLE_DEMO_GUEST,
                    'is_demo': True,
                },
            )
            demo_guest.set_password('DemoGuest!2026')
            demo_guest.save()
            demo_guest.departments.set([dept_general])

            # Organization B: Northstar Systems (Cross-Tenant Isolation Verification)
            northstar, _ = Organization.objects.get_or_create(
                slug='northstar-systems',
                defaults={'name': 'Northstar Systems'},
            )
            ns_general, _ = Department.objects.get_or_create(organization=northstar, name='General')
            Department.objects.get_or_create(organization=northstar, name='Engineering')
            ns_fin, _ = Department.objects.get_or_create(organization=northstar, name='Finance')

            ns_finance_user, _ = User.objects.update_or_create(
                username='northstar_finance',
                defaults={
                    'email': 'finance@northstar.example',
                    'organization': northstar,
                    'role': User.ROLE_DEPT_LEAD,
                    'is_demo': False,
                },
            )
            ns_finance_user.set_password('Northstar!2026')
            ns_finance_user.save()
            ns_finance_user.departments.set([ns_general, ns_fin])

        # Prepare fixture source payloads
        handbook_path = seed_dir / 'general_employee_handbook.md'
        handbook_path.write_text(GENERAL_HANDBOOK_MD, encoding='utf-8')

        eng_pdf_path = seed_dir / 'engineering_runbooks.pdf'
        _write_clean_pdf(eng_pdf_path, ENGINEERING_PAGES)

        exec_pdf_path = seed_dir / 'restricted_q4_exec_compensation.pdf'
        _write_clean_pdf(exec_pdf_path, FINANCE_EXEC_COMP_PAGES)

        audit_md_path = seed_dir / 'q4_financial_audit_controls.md'
        audit_md_path.write_text(FINANCE_AUDIT_MD, encoding='utf-8')

        ns_md_path = seed_dir / 'northstar_project_helios.md'
        ns_md_path.write_text(NORTHSTAR_MERGER_MD, encoding='utf-8')

        fixtures = [
            {
                'org': meridian,
                'title': 'General Employee Handbook',
                'path': handbook_path,
                'mime': 'text/markdown',
                'depts': [dept_general],
                'uploader': meridian_admin,
            },
            {
                'org': meridian,
                'title': 'Engineering Runbooks',
                'path': eng_pdf_path,
                'mime': 'application/pdf',
                'depts': [dept_eng],
                'uploader': meridian_admin,
            },
            {
                'org': meridian,
                'title': 'Restricted Q4 Executive Compensation Report',
                'path': exec_pdf_path,
                'mime': 'application/pdf',
                'depts': [dept_fin, dept_exec],
                'uploader': finance_admin,
            },
            {
                'org': meridian,
                'title': 'Q4 Financial Audit Controls',
                'path': audit_md_path,
                'mime': 'text/markdown',
                'depts': [dept_fin],
                'uploader': finance_admin,
            },
            {
                'org': northstar,
                'title': 'Northstar Project Helios Brief',
                'path': ns_md_path,
                'mime': 'text/markdown',
                'depts': [ns_general, ns_fin],
                'uploader': ns_finance_user,
            },
        ]

        for item in fixtures:
            existing = Document.objects.filter(
                organization=item['org'], title=item['title']
            ).first()
            if existing and existing.status == Document.STATUS_READY and not force:
                self.stdout.write(f"Skipping already indexed document: {item['title']}")
                continue

            if existing:
                doc = existing
                doc.allowed_departments.set(item['depts'])
                if force:
                    with item['path'].open('rb') as f:
                        doc.file.save(item['path'].name, File(f), save=True)
            else:
                doc = Document(
                    organization=item['org'],
                    title=item['title'],
                    original_filename=item['path'].name,
                    file_size=item['path'].stat().st_size,
                    mime_type=item['mime'],
                    uploaded_by=item['uploader'],
                    status=Document.STATUS_PENDING,
                )
                with item['path'].open('rb') as f:
                    doc.file.save(item['path'].name, File(f), save=True)
                doc.allowed_departments.set(item['depts'])

            ok = ingest_document(str(doc.id))
            if not ok:
                raise RuntimeError(f"Failed to ingest fixture document: {item['title']}")
            self.stdout.write(self.style.SUCCESS(f"Indexed fixture: {item['title']}"))

        # Seed initial QueryLog telemetry if none exist so /evals/ is immediately informative
        if not QueryLog.objects.filter(organization=meridian).exists():
            sample_q = 'What is the reimbursement cap for REIMB-CAP-15000 and who approves it?'
            hits = search_similar_chunks_hybrid(sample_q, finance_admin, limit=5)
            ans, tokens = generate_grounded_answer(sample_q, hits)
            QueryLog.objects.create(
                user=finance_admin,
                organization=meridian,
                question=sample_q,
                answer=ans,
                cited_chunk_ids=[str(h.chunk.id) for h in hits],
                latency_ms=145,
                ttft_ms=110,
                tokens_used=tokens,
                feedback=QueryLog.FEEDBACK_POSITIVE,
            )

            sample_q2 = 'How quickly must we acknowledge SEC-INC-P1?'
            hits2 = search_similar_chunks_hybrid(sample_q2, eng_intern, limit=5)
            ans2, tokens2 = generate_grounded_answer(sample_q2, hits2)
            QueryLog.objects.create(
                user=eng_intern,
                organization=meridian,
                question=sample_q2,
                answer=ans2,
                cited_chunk_ids=[str(h.chunk.id) for h in hits2],
                latency_ms=128,
                ttft_ms=95,
                tokens_used=tokens2,
                feedback=QueryLog.FEEDBACK_POSITIVE,
            )

        self.stdout.write(self.style.SUCCESS('Demo data seeding complete.'))
