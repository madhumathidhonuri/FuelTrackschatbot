import json
from django.core.management.base import BaseCommand
from bot.kpi_service import compute_kpi_report


class Command(BaseCommand):
    help = "Print FuelTracks chatbot owner KPI report (lead qualification, self-service support, accuracy, broadcasts)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7, help="Lookback window in days (default: 7).")
        parser.add_argument("--json", action="store_true", help="Output raw JSON.")

    def handle(self, *args, **options):
        report = compute_kpi_report(days=options.get("days", 7))
        if options.get("json"):
            self.stdout.write(json.dumps(report, indent=2))
            return

        c = report["conversations"]
        l = report["leads"]
        s = report["support"]
        q = report["quality_and_training"]
        b = report["broadcasts"]

        self.stdout.write(self.style.SUCCESS(f"=== FuelTracks Chatbot KPI Report (Last {report['window_days']} days) ==="))
        self.stdout.write(f"Active Customers: {c['active_customers']} | User Msgs: {c['user_messages']} | Bot Replies: {c['bot_replies']}")
        self.stdout.write(f"New Leads: {l['new_leads']} | Qualified Leads: {l['qualified_leads']} ({l['qualification_rate_pct']}%)")
        self.stdout.write(f"Support Chats: {s['support_conversations']} | Self-Service Resolved: {s['self_service_resolved']} ({s['self_service_rate_pct']}%) | Escalated/Paused: {s['escalated_or_paused']}")
        self.stdout.write(f"Feedback: {q['feedback_total']} (Good: {q['good_replies']}, Bad/Needs Fix: {q['flagged_bad_or_needs_fix']}, Promoted to FAQ: {q['promoted_to_faq']})")
        self.stdout.write(f"Knowledge Base: {q['active_faqs']} Active FAQs | {q['active_knowledge_docs']} Knowledge Docs")
        self.stdout.write(f"Broadcasts: {b['tasks_created']} tasks | Sent: {b['sent']} | Delivered: {b['delivered']} | Failed: {b['failed']}")
