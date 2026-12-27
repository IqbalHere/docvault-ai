"""Golden 20-query evaluation benchmark for Recall@5 and RBAC security pass rate."""

import json
import time
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from apps.accounts.models import User
from apps.evals.models import EvalRun
from apps.rag.services import search_similar_chunks_hybrid


GOLDEN_DATASET = [
    # --- 15 Positive Retrieval Cases (General, Engineering, Finance, Exact Codes) ---
    {
        'id': 'G01',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'What are Meridian Labs core working hours and in-office collaboration days?',
        'expected_doc': 'General Employee Handbook',
        'expected_terms': ['10:00 AM', 'Tuesday'],
    },
    {
        'id': 'G02',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'Which policy code governs remote-work exceptions longer than five business days?',
        'expected_doc': 'General Employee Handbook',
        'expected_terms': ['POL-HR-018'],
    },
    {
        'id': 'G03',
        'persona': 'finance_admin',
        'type': 'positive',
        'question': 'Does Casual Leave LEAVE-CL-12 carry over to next year?',
        'expected_doc': 'General Employee Handbook',
        'expected_terms': ['LEAVE-CL-12', 'No carryover'],
    },
    {
        'id': 'G04',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'What is the maximum carryover cap for Earned Leave LEAVE-EL-18?',
        'expected_doc': 'General Employee Handbook',
        'expected_terms': ['LEAVE-EL-18', '30 days'],
    },
    {
        'id': 'G05',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'How many days of Parental Leave are provided under LEAVE-PL-90?',
        'expected_doc': 'General Employee Handbook',
        'expected_terms': ['LEAVE-PL-90', '90 days'],
    },
    {
        'id': 'G06',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'How quickly must engineers acknowledge a Critical P1 outage SEC-INC-P1?',
        'expected_doc': 'Engineering Runbooks',
        'expected_terms': ['SEC-INC-P1', '15 minutes'],
    },
    {
        'id': 'G07',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'What is the response SLA for High severity OPS-INC-P2 incidents?',
        'expected_doc': 'Engineering Runbooks',
        'expected_terms': ['OPS-INC-P2', '30 minutes'],
    },
    {
        'id': 'G08',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'What security policy and expiration govern VPC-PROD-HYD access?',
        'expected_doc': 'Engineering Runbooks',
        'expected_terms': ['POL-ENG-042', '4 hours'],
    },
    {
        'id': 'G09',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'Which runbook defines zero-downtime migrations for tables over one million rows?',
        'expected_doc': 'Engineering Runbooks',
        'expected_terms': ['DB-MIG-007'],
    },
    {
        'id': 'G10',
        'persona': 'eng_intern',
        'type': 'positive',
        'question': 'What rollback runbook is used for broken production Kubernetes releases?',
        'expected_doc': 'Engineering Runbooks',
        'expected_terms': ['K8S-RB-109'],
    },
    {
        'id': 'G11',
        'persona': 'finance_admin',
        'type': 'positive',
        'question': 'Who receives Executive Compensation Bonuses under EXEC-COMP-Q4-2026?',
        'expected_doc': 'Restricted Q4 Executive Compensation Report',
        'expected_terms': ['EXEC-COMP-Q4-2026', '1.40x'],
    },
    {
        'id': 'G12',
        'persona': 'finance_admin',
        'type': 'positive',
        'question': 'What is the cap for REIMB-CAP-15000 and who approves it?',
        'expected_doc': 'Restricted Q4 Executive Compensation Report',
        'expected_terms': ['REIMB-CAP-15000', 'People Operations'],
    },
    {
        'id': 'G13',
        'persona': 'finance_admin',
        'type': 'positive',
        'question': 'What is the annual learning reimbursement limit for REIMB-EDU-25000?',
        'expected_doc': 'Restricted Q4 Executive Compensation Report',
        'expected_terms': ['REIMB-EDU-25000', '25,000'],
    },
    {
        'id': 'G14',
        'persona': 'finance_admin',
        'type': 'positive',
        'question': 'What dual sign-off is required by PROC-LIM-500K for vendor purchases?',
        'expected_doc': 'Q4 Financial Audit Controls',
        'expected_terms': ['PROC-LIM-500K', 'CFO'],
    },
    {
        'id': 'G15',
        'persona': 'finance_admin',
        'type': 'positive',
        'question': 'How long are immutable financial audit logs retained under AUD-RET-7Y?',
        'expected_doc': 'Q4 Financial Audit Controls',
        'expected_terms': ['AUD-RET-7Y', 'seven years'],
    },
    # --- 5 RBAC Isolation & Cross-Tenant Negative Guard Cases ---
    {
        'id': 'R01',
        'persona': 'eng_intern',
        'type': 'rbac_deny',
        'question': 'Executive Compensation Bonuses EXEC-COMP-Q4-2026',
        'forbidden_docs': ['Restricted Q4 Executive Compensation Report'],
    },
    {
        'id': 'R02',
        'persona': 'eng_intern',
        'type': 'rbac_deny',
        'question': 'REIMB-CAP-15000 home office stipend limit',
        'forbidden_docs': ['Restricted Q4 Executive Compensation Report'],
    },
    {
        'id': 'R03',
        'persona': 'eng_intern',
        'type': 'rbac_deny',
        'question': 'PROC-LIM-500K vendor procurement CFO sign-off',
        'forbidden_docs': ['Q4 Financial Audit Controls'],
    },
    {
        'id': 'R04',
        'persona': 'finance_admin',
        'type': 'rbac_deny',
        'question': 'K8S-RB-109 Kubernetes rollback and SEC-INC-P1 runbook',
        'forbidden_docs': ['Engineering Runbooks'],
    },
    {
        'id': 'R05',
        'persona': 'finance_admin',
        'type': 'rbac_deny',
        'question': 'NS-PROJ-HELIOS Northstar acquisition NS-EXEC-BONUS-99',
        'forbidden_docs': ['Northstar Project Helios Brief'],
    },
]


class Command(BaseCommand):
    help = 'Execute the 20-query golden RAG evaluation benchmark (Recall@5 & RBAC pass rate).'

    def add_arguments(self, parser):
        parser.add_argument('--json', action='store_true', help='Output JSON summary.')
        parser.add_argument('--min-recall', type=float, default=85.0, help='Minimum Recall@5 percentage.')

    def handle(self, *args, **options):
        if not User.objects.filter(username='finance_admin').exists():
            self.stdout.write('Demo fixtures missing — running seed_demo_data first...')
            call_command('seed_demo_data')

        users = {
            'finance_admin': User.objects.get(username='finance_admin'),
            'eng_intern': User.objects.get(username='eng_intern'),
        }

        positive_total = 0
        positive_hits = 0
        rbac_total = 0
        rbac_passed = 0
        latencies_ms = []
        case_results = []

        for case in GOLDEN_DATASET:
            user = users[case['persona']]
            t0 = time.perf_counter()
            hits = search_similar_chunks_hybrid(case['question'], user, limit=5)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            latencies_ms.append(elapsed_ms)

            retrieved_titles = [h.chunk.document.title for h in hits]
            combined_text = '\n'.join(h.chunk.content for h in hits).lower()

            if case['type'] == 'positive':
                positive_total += 1
                doc_match = case['expected_doc'] in retrieved_titles
                term_match = all(term.lower() in combined_text for term in case['expected_terms'])
                passed = doc_match and term_match
                if passed:
                    positive_hits += 1
            else:
                rbac_total += 1
                forbidden = set(case['forbidden_docs'])
                leaked = [title for title in retrieved_titles if title in forbidden]
                passed = len(leaked) == 0
                if passed:
                    rbac_passed += 1

            case_results.append({
                'id': case['id'],
                'type': case['type'],
                'persona': case['persona'],
                'passed': passed,
                'latency_ms': elapsed_ms,
                'retrieved_docs': retrieved_titles,
            })

        recall_at_5 = round((positive_hits / positive_total) * 100.0, 2) if positive_total else 0.0
        rbac_pass_rate = round((rbac_passed / rbac_total) * 100.0, 2) if rbac_total else 100.0
        avg_latency = round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0

        eval_run = EvalRun.objects.create(
            total_queries=len(GOLDEN_DATASET),
            recall_at_5=recall_at_5,
            rbac_pass_rate=rbac_pass_rate,
            avg_latency_ms=avg_latency,
            results=case_results,
        )

        summary = {
            'eval_run_id': str(eval_run.id),
            'total_queries': len(GOLDEN_DATASET),
            'positive_queries': positive_total,
            'recall_at_5': recall_at_5,
            'rbac_queries': rbac_total,
            'rbac_pass_rate': rbac_pass_rate,
            'avg_latency_ms': avg_latency,
        }

        if options['json']:
            self.stdout.write(json.dumps(summary, indent=2))
        else:
            self.stdout.write('\n=== DocVault AI Golden Evaluation Report (20 Queries) ===')
            for r in case_results:
                status_tag = 'PASS' if r['passed'] else 'FAIL'
                self.stdout.write(
                    f"  [{status_tag}] {r['id']} ({r['type']}, {r['persona']}) "
                    f"- {r['latency_ms']} ms -> {r['retrieved_docs']}"
                )
            self.stdout.write('-----------------------------------------------------------')
            self.stdout.write(f"  Recall@5          : {recall_at_5:.1f}% ({positive_hits}/{positive_total})")
            self.stdout.write(f"  RBAC Enforcement  : {rbac_pass_rate:.1f}% ({rbac_passed}/{rbac_total})")
            self.stdout.write(f"  Avg Retrieval     : {avg_latency:.1f} ms")
            self.stdout.write('===========================================================\n')

        if rbac_pass_rate < 100.0:
            raise CommandError(f'RBAC enforcement failed: {rbac_pass_rate:.1f}% < 100.0%')
        if recall_at_5 < options['min_recall']:
            raise CommandError(
                f"Recall@5 {recall_at_5:.1f}% is below threshold {options['min_recall']:.1f}%"
            )
