from datetime import timedelta
from django.db.models import Q, Sum
from django.utils import timezone

from bot.models import (
    AdCampaign,
    AgentNotificationLog,
    BroadcastTask,
    ChatFeedback,
    ChatMessage,
    FAQEntry,
    FleetCustomer,
    KnowledgeDocument,
)

_SUPPORT_QUERY_FILTER = (
    Q(content__icontains="offline")
    | Q(content__icontains="ravatledu")
    | Q(content__icontains="kanipinchatledu")
    | Q(content__icontains="not working")
    | Q(content__icontains="karab")
    | Q(content__icontains="kharab")
    | Q(content__icontains="login")
    | Q(content__icontains="password")
    | Q(content__icontains="credentials")
    | Q(content__icontains="where is my truck")
    | Q(content__icontains="track ")
)


def compute_kpi_report(days=7):
    """
    Compute owner-level FuelTracks chatbot KPIs over the last `days` days.
    """
    days = max(1, int(days or 7))
    since = timezone.now() - timedelta(days=days)

    active_phones = set(
        ChatMessage.objects.filter(role="user", timestamp__gte=since)
        .values_list("phone_number", flat=True)
        .distinct()
    )

    new_leads_qs = FleetCustomer.objects.filter(created_at__gte=since)
    new_leads_count = new_leads_qs.count()
    qualified_leads_count = new_leads_qs.filter(
        Q(state__isnull=False) & ~Q(state="")
        | Q(vehicle_count__isnull=False)
        | Q(interested_product__isnull=False) & ~Q(interested_product="")
    ).count()
    lead_qualification_rate = (
        round((qualified_leads_count / new_leads_count) * 100.0, 1)
        if new_leads_count
        else 0.0
    )

    support_phones = set(
        ChatMessage.objects.filter(role="user", timestamp__gte=since)
        .filter(_SUPPORT_QUERY_FILTER)
        .values_list("phone_number", flat=True)
        .distinct()
    )
    escalated_phones = set(
        FleetCustomer.objects.filter(phone_number__in=support_phones, is_bot_paused=True)
        .values_list("phone_number", flat=True)
    )
    notified_phones = set(
        AgentNotificationLog.objects.filter(
            phone_number__in=support_phones,
            created_at__gte=since,
        ).values_list("phone_number", flat=True)
    )
    unresolved_support = escalated_phones | notified_phones
    support_total = len(support_phones)
    support_self_resolved = max(0, support_total - len(unresolved_support))
    self_service_rate = (
        round((support_self_resolved / support_total) * 100.0, 1)
        if support_total
        else 100.0
    )

    fb_qs = ChatFeedback.objects.filter(created_at__gte=since)
    fb_total = fb_qs.count()
    fb_good = fb_qs.filter(rating="good").count()
    fb_bad = fb_qs.filter(rating__in=["bad", "needs_fix"]).count()
    fb_promoted = fb_qs.filter(promoted_to_faq=True).count()

    broadcast_agg = BroadcastTask.objects.filter(created_at__gte=since).aggregate(
        sent=Sum("success_count"),
        delivered=Sum("delivered_count"),
        failed=Sum("failed_count"),
    )

    campaigns = []
    for camp in AdCampaign.objects.all().order_by("campaign_name"):
        camp_leads = new_leads_qs.filter(referred_by=camp)
        c_total = camp_leads.count()
        if c_total == 0:
            continue
        c_qual = camp_leads.filter(
            Q(state__isnull=False) & ~Q(state="")
            | Q(vehicle_count__isnull=False)
            | Q(interested_product__isnull=False) & ~Q(interested_product="")
        ).count()
        campaigns.append({
            "campaign_name": camp.campaign_name,
            "leads": c_total,
            "qualified": c_qual,
            "qualification_rate_pct": round((c_qual / c_total) * 100.0, 1),
        })

    return {
        "window_days": days,
        "generated_at": timezone.now().isoformat(),
        "conversations": {
            "active_customers": len(active_phones),
            "user_messages": ChatMessage.objects.filter(role="user", timestamp__gte=since).count(),
            "bot_replies": ChatMessage.objects.filter(role="assistant", timestamp__gte=since).count(),
        },
        "leads": {
            "new_leads": new_leads_count,
            "qualified_leads": qualified_leads_count,
            "qualification_rate_pct": lead_qualification_rate,
        },
        "support": {
            "support_conversations": support_total,
            "self_service_resolved": support_self_resolved,
            "escalated_or_paused": len(unresolved_support),
            "self_service_rate_pct": self_service_rate,
        },
        "quality_and_training": {
            "feedback_total": fb_total,
            "good_replies": fb_good,
            "flagged_bad_or_needs_fix": fb_bad,
            "promoted_to_faq": fb_promoted,
            "active_faqs": FAQEntry.objects.filter(is_active=True).count(),
            "active_knowledge_docs": KnowledgeDocument.objects.filter(is_active=True).count(),
        },
        "broadcasts": {
            "tasks_created": BroadcastTask.objects.filter(created_at__gte=since).count(),
            "sent": broadcast_agg.get("sent") or 0,
            "delivered": broadcast_agg.get("delivered") or 0,
            "failed": broadcast_agg.get("failed") or 0,
        },
        "campaigns": campaigns,
    }
