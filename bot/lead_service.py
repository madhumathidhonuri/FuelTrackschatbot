import re

_STATE_ALIASES = {
    "telangana": "Telangana",
    "ts": "Telangana",
    "tg": "Telangana",
    "hyderabad": "Telangana",
    "andhra pradesh": "Andhra Pradesh",
    "andhra": "Andhra Pradesh",
    "ap": "Andhra Pradesh",
    "vijayawada": "Andhra Pradesh",
    "visakhapatnam": "Andhra Pradesh",
    "vizag": "Andhra Pradesh",
    "tamil nadu": "Tamil Nadu",
    "tamilnadu": "Tamil Nadu",
    "tn": "Tamil Nadu",
    "chennai": "Tamil Nadu",
    "coimbatore": "Tamil Nadu",
    "madurai": "Tamil Nadu",
    "salem": "Tamil Nadu",
    "trichy": "Tamil Nadu",
    "hosur": "Tamil Nadu",
    "erode": "Tamil Nadu",
    "vellore": "Tamil Nadu",
    "karnataka": "Karnataka",
    "ka": "Karnataka",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "maharashtra": "Maharashtra",
    "mh": "Maharashtra",
    "mumbai": "Maharashtra",
    "pune": "Maharashtra",
    "odisha": "Odisha",
    "orissa": "Odisha",
    "chhattisgarh": "Chhattisgarh",
    "madhya pradesh": "Madhya Pradesh",
    "gujarat": "Gujarat",
    "rajasthan": "Rajasthan",
    "kerala": "Kerala",
}

_VEHICLE_TYPE_ALIASES = {
    "tipper": "Tipper",
    "tippers": "Tipper",
    "lorry": "Truck / Lorry",
    "lorries": "Truck / Lorry",
    "truck": "Truck / Lorry",
    "trucks": "Truck / Lorry",
    "tanker": "Tanker",
    "tankers": "Tanker",
    "borewell": "Borewell",
    "bore well": "Borewell",
    "excavator": "Excavator / JCB",
    "jcb": "Excavator / JCB",
    "tractor": "Tractor",
    "tractors": "Tractor",
    "bus": "Bus",
    "buses": "Bus",
    "car": "Car",
    "cars": "Car",
}

_PRODUCT_PATTERNS = [
    (r"\bais[\s\-]?140\b|mining\s+(?:gps|tracker|device)", "AIS 140 GPS"),
    (r"\bfuel\s*(?:sensor|monitoring|rod|level|theft)|italon\b", "Fuel Monitoring"),
    (r"\bsolar\s*cam(?:era)?\b", "Solar Cam"),
    (r"\bdash\s*cam(?:era)?\b|dc\s*01\s*s", "Dashcam"),
    (r"\bptz\s*cam(?:era)?\b", "PTZ Camera"),
    (r"\bwi[\-\s]?fi\s*cam(?:era)?\b", "WiFi Camera"),
    (r"\bbore\s*well\b|rod\s*count|rpm\s*count", "Borewell Solutions"),
    (r"\brelay\s*cutoff|engine\s*cutoff", "Relay Cutoff Switch"),
    (r"\bac\s*temp(?:erature)?\s*sensor", "AC Temperature Sensor"),
    (r"\bgps\s*tracker|fmb\s*120|fmb\s*910|fmb\s*920", "GPS Tracker"),
]


def extract_lead_fields(text):
    """
    Deterministically extract state, vehicle_count, vehicle_type, and
    interested_product from customer message text in <1ms.
    """
    if not text or not isinstance(text, str):
        return {}

    lower = text.lower()
    extracted = {}

    # 1. State detection (word-boundary safe; skip 2-letter codes followed by plate digits like "AP 09" or "AP09")
    for alias, normalized in _STATE_ALIASES.items():
        if len(alias) <= 2:
            if re.search(rf"(?<![a-z0-9])\b{re.escape(alias)}\b(?![\s\-]*[0-9])", lower):
                extracted["state"] = normalized
                break
        else:
            if re.search(rf"\b{re.escape(alias)}\b", lower):
                extracted["state"] = normalized
                break

    # 2. Vehicle count detection (strip model numbers like AIS 140, FMB 920, DC 01 S, 4G, 12V first)
    text_for_count = re.sub(
        r"\b(?:ais[\s\-]?140|fmb[\s\-]?(?:120|910|920)|dc[\s\-]?01\s*s?|1080p|2k|4g|12v|40a)\b",
        " ",
        lower,
    )
    count_match = re.search(
        r"\b(\d{1,4})\s*(?:vehicles?|trucks?|lorr(?:y|ies)|tippers?|tankers?|buses?|cars?|borewells?|tractors?|units?|devices?|gps)\b",
        text_for_count,
    )
    if count_match:
        qty = int(count_match.group(1))
        if 1 <= qty <= 5000:
            extracted["vehicle_count"] = qty

    # 3. Vehicle type detection
    for alias, vtype in _VEHICLE_TYPE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            extracted["vehicle_type"] = vtype
            break

    # 4. Interested product detection
    for pattern, product_name in _PRODUCT_PATTERNS:
        if re.search(pattern, lower):
            extracted["interested_product"] = product_name
            break

    return extracted


def capture_lead_qualification(customer, text):
    """
    Updates FleetCustomer lead fields in-place when new qualification details
    are detected. Never overwrites existing non-empty fields with blanks.
    """
    if not customer or not text:
        return {}

    fields = extract_lead_fields(text)
    if not fields:
        return {}

    updated = {}
    for key, val in fields.items():
        if val and not getattr(customer, key, None):
            setattr(customer, key, val)
            updated[key] = val

    if updated:
        if getattr(customer, "lead_stage", "new") == "new" and any(
            k in updated for k in ("state", "vehicle_count", "interested_product")
        ):
            customer.lead_stage = "qualified"
            updated["lead_stage"] = "qualified"
        customer.save(update_fields=list(updated.keys()))
    return updated


def maybe_notify_hot_lead(customer):
    """
    Send a single WhatsApp alert to the sales team when a customer becomes a
    qualified hot lead (e.g. fleet size + state/product captured).
    """
    if not customer or getattr(customer, "hot_lead_notified", False):
        return False

    has_size_and_context = bool(customer.vehicle_count) and bool(
        customer.state or customer.interested_product
    )
    has_state_and_product = bool(customer.state and customer.interested_product)
    if not (has_size_and_context or has_state_and_product):
        return False

    customer.hot_lead_notified = True
    customer.save(update_fields=["hot_lead_notified"])

    try:
        from bot.views import notify_agents
        name = customer.owner_name or "New Fleet Lead"
        fleet_info = f"{customer.vehicle_count} {customer.vehicle_type or 'vehicles'}" if customer.vehicle_count else (customer.vehicle_type or "Not specified")
        alert = (
            f"🔥 *Qualified Hot Lead!*\n"
            f"Customer: {name} (+{customer.phone_number})\n"
            f"State: {customer.state or 'N/A'} | Fleet: {fleet_info}\n"
            f"Product: {customer.interested_product or 'GPS / Fleet Tracking'}"
        )
        notify_agents(alert)
    except Exception:
        pass
    return True


def format_customer_lead_context(customer):
    """
    Returns a compact prompt block with already-known customer details so the bot
    does not re-ask for state, vehicle count, or truck number.
    """
    if not customer:
        return ""

    parts = []
    if customer.truck_number:
        parts.append(f"Vehicle/Truck: {customer.truck_number}")
    if customer.state:
        parts.append(f"State: {customer.state}")
    if customer.vehicle_count:
        parts.append(f"Fleet Size: {customer.vehicle_count} vehicles")
    if customer.vehicle_type:
        parts.append(f"Vehicle Type: {customer.vehicle_type}")
    if customer.interested_product:
        parts.append(f"Interested In: {customer.interested_product}")

    if not parts:
        return ""

    return (
        "\n\nKNOWN CUSTOMER PROFILE (Do NOT ask again for details already listed here):\n- "
        + "\n- ".join(parts)
    )
