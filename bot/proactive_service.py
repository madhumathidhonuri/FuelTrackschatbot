import logging
import os
from datetime import timedelta
from django.utils import timezone

from bot.http_client import get_http_session
from bot.models import ChatMessage, FleetCustomer

logger = logging.getLogger(__name__)


def _recently_messaged(phone_number, cooldown_hours=24):
    """Avoid spamming customers who already received an assistant message recently."""
    cutoff = timezone.now() - timedelta(hours=cooldown_hours)
    return ChatMessage.objects.filter(
        phone_number=phone_number,
        role="assistant",
        timestamp__gte=cutoff,
    ).exists()


def send_proactive_renewal_reminder(customer, plate, days_left, dry_run=False):
    """Send a polite license/AIS-140 renewal reminder to an active, unpaused customer."""
    if not customer or not customer.is_active or customer.is_bot_paused:
        return {"sent": False, "reason": "inactive_or_paused"}

    if _recently_messaged(customer.phone_number, cooldown_hours=24):
        return {"sent": False, "reason": "cooldown_active"}

    message = (
        f"Hello! Your FuelTracks GPS license for *{plate}* is due for renewal in "
        f"*{days_left} day(s)*.\n"
        f"Reply *RENEW* here or contact support at *+91 73374 33350* to avoid tracking interruption."
    )
    if dry_run:
        return {"sent": True, "dry_run": True, "phone": customer.phone_number, "message": message}

    from bot.views import send_whatsapp_message
    msg_id = send_whatsapp_message(customer.phone_number, message)
    ChatMessage.objects.create(
        phone_number=customer.phone_number,
        role="assistant",
        content=message,
        message_id=msg_id,
    )
    return {"sent": True, "dry_run": False, "phone": customer.phone_number, "message_id": msg_id}


def run_proactive_outreach(dry_run=True):
    """
    Poll FuelTracks backend for expiring licenses if configured,
    and dispatch proactive renewal reminders with 24h cooldown protection.
    """
    api_url = os.getenv("FUELTRACKS_API_URL", "https://api.fueltracks.in")
    bot_secret = os.getenv("WHATSAPP_APP_SECRET", "")
    results = {"checked": 0, "sent": 0, "skipped": 0, "dry_run": dry_run}

    if not bot_secret:
        logger.info("Skipping remote proactive outreach poll: WHATSAPP_APP_SECRET not set.")
        return results

    try:
        resp = get_http_session().get(
            f"{api_url}/api/auth/bot-proactive-alerts",
            headers={"x-bot-secret": bot_secret},
            timeout=5,
        )
        if resp.status_code != 200:
            logger.info("Proactive alerts endpoint returned %s", resp.status_code)
            return results

        items = resp.json().get("items") or []
        for item in items:
            results["checked"] += 1
            phone = item.get("phone")
            plate = item.get("plate") or "your vehicle"
            alert_type = item.get("type")
            cust = FleetCustomer.objects.filter(phone_number=phone).first()
            if not cust:
                results["skipped"] += 1
                continue

            if alert_type == "renewal":
                res = send_proactive_renewal_reminder(cust, plate, item.get("days_left", 7), dry_run=dry_run)
            else:
                res = {"sent": False}

            if res.get("sent"):
                results["sent"] += 1
            else:
                results["skipped"] += 1
    except Exception as exc:
        logger.warning("Proactive outreach poll failed: %s", exc)

    return results
