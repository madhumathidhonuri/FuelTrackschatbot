import os
import re
import json
import hmac
import csv
import hashlib
import requests
import contextvars
from django.http import HttpResponse, JsonResponse, FileResponse, Http404
from django.views.decorators.csrf import csrf_exempt
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from dotenv import load_dotenv
from groq import Groq
from .models import (
    ChatMessage, FleetCustomer, AdCampaign, AgentNotificationLog,
    BroadcastRecipient, ProcessedMessage, BroadcastTask
)

load_dotenv()


def _format_for_whatsapp(text):
    """Converts Markdown **bold** and ### headings into clean WhatsApp formatting."""
    if not text or not isinstance(text, str):
        return text
    text = re.sub(r'\*\*(.+?)\*\*', r'*\1*', text)
    text = re.sub(r'(?m)^#{1,6}\s+', '', text)
    return text


def safe_print(*args, **kwargs):
    try:
        import builtins
        builtins.print(*args, **kwargs)
    except UnicodeEncodeError:
        try:
            safe_args = [
                str(arg).encode(
                    'ascii', errors='backslashreplace').decode('ascii')
                for arg in args
            ]
            import builtins
            builtins.print(*safe_args, **kwargs)
        except Exception:
            pass


print = safe_print

WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN")
PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID")
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN")

# Context variable to hold the phone number ID for the current request
_phone_number_id_ctx = contextvars.ContextVar("phone_number_id", default=None)

def home(request):
    return HttpResponse("""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>FuelTracks WhatsApp AI Bot</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
        .card { background: #1e293b; padding: 2.5rem; border-radius: 1rem; box-shadow: 0 10px 25px rgba(0,0,0,0.5); text-align: center; max-width: 480px; border: 1px solid #334155; }
        h1 { color: #38bdf8; margin-top: 0; font-size: 1.75rem; }
        p { color: #94a3b8; font-size: 0.95rem; line-height: 1.5; }
        .status { display: inline-flex; align-items: center; gap: 0.5rem; background: #064e3b; color: #34d399; padding: 0.35rem 0.85rem; border-radius: 9999px; font-weight: 600; font-size: 0.85rem; margin-bottom: 1.25rem; }
        .btn { display: inline-block; background: #2563eb; color: #fff; padding: 0.65rem 1.25rem; border-radius: 0.5rem; text-decoration: none; font-weight: 500; margin-top: 1rem; transition: background 0.2s; }
        .btn:hover { background: #1d4ed8; }
        .links { margin-top: 1.5rem; font-size: 0.85rem; color: #64748b; }
        code { background: #334155; color: #38bdf8; padding: 0.2rem 0.4rem; border-radius: 0.25rem; }
    </style>
</head>
<body>
    <div class="card">
        <div class="status">&#x1F7E2; Service Operational</div>
        <h1>FuelTracks WhatsApp AI Bot</h1>
        <p>The backend webhook service and AI response engine are running live.</p>
        <a href="/admin/" class="btn">Go to Admin Dashboard</a>
        <div class="links">
            Webhook Endpoint: <code>/webhook/</code>
        </div>
    </div>
</body>
</html>""")


def normalize_phone_number(phone):
    """Normalize phone number to international E.164 format with + prefix."""
    if not phone:
        return ""
    digits = ''.join(c for c in str(phone) if c.isdigit())
    if len(digits) == 10:
        return f"+91{digits}"
    elif digits and not str(phone).strip().startswith("+"):
        return f"+{digits}"
    return str(phone).strip()


def is_agent_phone(user_phone):
    """Checks if the given phone number belongs to one of the configured agent numbers."""
    clean_user = ''.join(c for c in str(user_phone) if c.isdigit())
    if not clean_user:
        return False
    clean_agents = [''.join(c for c in p if c.isdigit()) for p in AGENT_NOTIFY_PHONES]
    return any(clean_user == ca or (len(clean_user) >= 10 and len(ca) >= 10 and clean_user[-10:] == ca[-10:]) for ca in clean_agents)


# 🌟 CONFIGURATION PARAMETER
# Include your full country code (e.g., +91...)
_raw_phones = os.getenv("AGENT_NOTIFY_PHONES") or os.getenv("AGENT_NOTIFY_PHONE")
if _raw_phones and ("," in _raw_phones or ";" in _raw_phones):
    AGENT_NOTIFY_PHONES = [normalize_phone_number(p) for p in re.split(r'[,;]', _raw_phones) if p.strip()]
elif _raw_phones and os.getenv("AGENT_NOTIFY_PHONE_2"):
    AGENT_NOTIFY_PHONES = [
        normalize_phone_number(_raw_phones),
        normalize_phone_number(os.getenv("AGENT_NOTIFY_PHONE_2"))
    ]
elif _raw_phones:
    AGENT_NOTIFY_PHONES = [normalize_phone_number(_raw_phones)]
else:
    AGENT_NOTIFY_PHONES = [
        "+919000666914",
        "+916281670029",
        "+917337433352"
    ]

# Ensure default agent numbers are included unless explicitly overridden with custom list
if not os.getenv("AGENT_NOTIFY_PHONES"):
    for def_num in ["+919000666914", "+916281670029", "+917337433352"]:
        if def_num not in AGENT_NOTIFY_PHONES:
            AGENT_NOTIFY_PHONES.append(def_num)

AGENT_NOTIFY_PHONES = list(dict.fromkeys([p for p in AGENT_NOTIFY_PHONES if p]))
AGENT_NOTIFY_PHONE = AGENT_NOTIFY_PHONES[0]  # Kept for backward compatibility


def has_keyword_match(text, keywords):
    """
    Checks if any of the keywords match in the text, ensuring word boundaries.
    """
    for kw in keywords:
        pattern = r'\b' + re.escape(kw) + r'\b'
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False


def is_simple_greeting(text):
    """
    Checks if the clean user text is a simple greeting or start trigger.
    """
    greetings = {
        "hi", "hello", "namaste", "start", "hey", "yo", "good morning", "good afternoon",
        "good evening", "hlo", "hi sir", "hello sir", "హాయ్", "హలో", "నమస్తే", "నమస్కారం",
        "hii", "hiii", "helloo", "helo"
    }
    # Remove simple punctuation like question marks or exclamation marks and
    # trim whitespace
    cleaned = "".join(c for c in text.lower()
                      if c.isalnum() or c.isspace()).strip()
    return cleaned in greetings


_TANGLISH_KEYWORDS = (
    "sollunga", "sollu", "venum", "evvalavu", "velai", "vilai", "vandi",
    "irukku", "iruku", "irukkaa", "irukka", "illa", "illai", "panala",
    "pannala", "pannitu", "panna", "pannunga", "panranga", "varala",
    "varla", "theriyala", "anuppunga", "anupu", "eppo", "eppadi", "epdi",
    "enna", "enga", "unga", "engalukku", "namma", "nandri", "romba",
    "konjam", "agala", "aagala", "mattuku", "matuku", "agitum", "aagidum",
    "than", "la", "tamil", "kaatla", "paakalam", "sari",
)
_TENGLISH_KEYWORDS = (
    "chepu", "cheppandi", "enti", "anti", "ela", "kavali", "unayi", "una", "undhi", "lo", "ki",
    "pampisthaya", "pampandi", "entha", "antha", "vundhi", "vunnayi", "kuda", "naku", "mana",
    "chestunda", "pampisthundhi", "vaddhu", "avunu", "ledu", "panichayayi", "ledhu",
    "ventane", "akada", "ekada", "ravatledu", "rataledu", "kanipinchatledu",
    "work avvatledu", "pani cheyatledu", "pani cheyyatledu",
)
_HINGLISH_KEYWORDS = (
    "mera", "meri", "karab", "kharab", "nahi", "nhi", "gadi", "gaadi",
    "kaam", "hore", "ho raha", "chal raha", "bhejo", "batao", "kya",
    "kaise", "kab", "band", "dikh", "chalu", "bhai", "karo",
)

_TANGLISH_RE = re.compile(r'\b(?:' + '|'.join(re.escape(k) for k in _TANGLISH_KEYWORDS) + r')\b')
_TENGLISH_RE = re.compile(r'\b(?:' + '|'.join(re.escape(k) for k in _TENGLISH_KEYWORDS) + r')\b')
_HINGLISH_RE = re.compile(r'\b(?:' + '|'.join(re.escape(k) for k in _HINGLISH_KEYWORDS) + r')\b')

_DEVICE_IMAGE_RULES = [
    (re.compile(r'\b(?:fmc125|fmc 125)\b'), ("teltonika_fmc125.png", "Teltonika FMC125 (4G Pro)")),
    (re.compile(r'\b(?:fmc920|fmc 920|fmc)\b'), ("teltonika_fmc920.png", "Teltonika FMC920 (4G LTE)")),
    (re.compile(r'\b(?:fmb920|fmb 920)\b'), ("teltonika_fmb920.jpg", "Teltonika FMB920")),
    (re.compile(r'\b(?:fmb910|fmb 910)\b'), ("teltonika_fmb910.png", "Teltonika FMB910")),
    (re.compile(r'\b(?:ec33 2g|ec33b)\b'), ("ec33_2g.png", "EC33 2G GPS Tracker")),
    (re.compile(r'\b(?:ec33 4g|ec33)\b'), ("ec33_4g.jpg", "EC33 4G GPS Tracker")),
    (re.compile(r'\b(?:v5 2g)\b'), ("v5_2g.jpg", "V5 2G GPS Tracker")),
    (re.compile(r'\b(?:v5 4g|v5)\b'), ("v5_4g.jpg", "V5 4G GPS Tracker")),
    (re.compile(r'\b(?:obd|obd2|obd ii)\b'), ("obd_tracker.jpg", "OBD Plug & Play GPS Tracker")),
    (re.compile(r'\b(?:relay|cutoff switch|cut off switch)\b'), ("relay_cutoff.png", "12V 40A Relay Cutoff Switch")),
    (re.compile(r'\b(?:volty)\b'), ("volty_tracker.jpg", "Volty GPS Tracker")),
    (re.compile(r'\b(?:fuel sensor|italon|italian|bluetooth sensor|ble sensor|capacitive)\b'), ("fuel_sensor.jpg", "Capacitive Fuel Level Sensor")),
]


def find_device_image_match(text):
    """
    Match a specific FuelTracks device query to its clean product image in media/devices/.
    Skips troubleshooting/login queries so images are only sent for product inquiries.
    Returns (filename, display_name) or (None, None).
    """
    if not text:
        return None, None
    lower = text.lower()

    # Do not send product images during troubleshooting, login, or generic greetings
    skip_keywords = (
        "offline", "ravatledu", "kanipinchatledu", "not working", "not tracking",
        "fuse", "led", "login", "password", "user id", "otp", "forgot",
    )
    if any(kw in lower for kw in skip_keywords):
        return None, None

    normalized = re.sub(r'[^a-z0-9]+', ' ', lower).strip()
    for pattern, result in _DEVICE_IMAGE_RULES:
        if pattern.search(normalized):
            return result
    return None, None


def find_device_catalog_match(text, history_messages=None):
    """
    Scans the text (and optionally history) to find which device catalog to send.
    Returns a tuple: (catalog_filename, catalog_name) or (None, None)
    """
    clean_text = text.strip().lower()

    wifi_camera_keywords = [
        "wifi camera",
        "wifi cam",
        "wi-fi camera",
        "వైఫై కెమెరా",
        "wifi security camera"]
    solar_cam_keywords = [
        "solar cam",
        "solar camera",
        "సోలార్ కెమెరా",
        "solar security camera",
        "solar 4g cam"]
    dash_cam_keywords = [
        "dashcam",
        "dash cam",
        "dash camera",
        "డ్యాష్‌కామ్",
        "dashcam dc 01 s",
        "dc 01 s",
        "dc01s"]
    ptz_camera_keywords = [
        "ptz camera",
        "ptz security",
        "ptz కెమెరా",
        "ptz cam"]
    borewell_rod_keywords = [
        "rod count",
        "rod counter",
        "borewell rod",
        "రోడ్ కౌంట్"]
    borewell_rpm_keywords = [
        "rpm count",
        "rpm counter",
        "borewell rpm",
        "rpm కౌంట్"]
    ac_sensor_keywords = [
        "ac sensor",
        "ac temperature sensor",
        "temperature sensor",
        "టెంపరేచర్ సెన్సార్",
        "ac temperature"]
    lcd_monitor_keywords = [
        "lcd monitor",
        "car lcd",
        "monitor screen",
        "మోనిటర్"]
    relay_switch_keywords = [
        "relay",
        "cutoff switch",
        "relay cutoff",
        "cutoff",
        "రిలే"]

    ais_keywords = [
        "ais 140", "ais140", "gps", "tracker", "trackers", "ట్రాకర్", "ట్రాకర్లు", "జిపిఎస్",
        "fmb120", "fmb 120", "fmb910", "fmb 910", "teltonika fmb120", "teltonika fmb910", "teltonika"
    ]
    fuel_keywords = [
        "fuel", "sensor", "sensors", "rod", "theft", "monitoring", "ఫ్యూయల్", "ఇంధన", "సెన్సార్",
        "fmb920", "fmb 920", "italon", "teltonika fmb920"
    ]
    product_keywords = [
        "product",
        "products",
        "catalog",
        "catalogs",
        "కేటలాగ్",
        "ఉత్పత్తులు",
        "catalogue",
        "catalogues"]

    # Match Wifi Camera
    if has_keyword_match(clean_text, wifi_camera_keywords):
        return "Wifi_Camera_Catalog.pdf", "Wifi Camera"
    # Match Solar Cam
    if has_keyword_match(clean_text, solar_cam_keywords):
        return "Solar_Cam_Catalog.pdf", "Solar Cam"
    # Match Dash Cam
    if has_keyword_match(clean_text, dash_cam_keywords):
        return "Dash_Cam_Catalog.pdf", "Dashcam"
    # Match PTZ Camera
    if has_keyword_match(clean_text, ptz_camera_keywords):
        return "PTZ_Camera_Catalog.pdf", "PTZ Camera"
    # Match Borewell Rod Count
    if has_keyword_match(clean_text, borewell_rod_keywords):
        return "Borewell_Rod_Count_Catalog.pdf", "Borewell Rod Count Solution"
    # Match Borewell RPM Count
    if has_keyword_match(clean_text, borewell_rpm_keywords):
        return "Borewell_RPM_Count_Catalog.pdf", "Borewell RPM Count Solution"
    # Match AC Temperature Sensor
    if has_keyword_match(clean_text, ac_sensor_keywords):
        return "AC_Temperature_Sensor_Catalog.pdf", "AC Temperature Sensor"
    # Match Car LCD Monitor
    if has_keyword_match(clean_text, lcd_monitor_keywords):
        return "Car_LCD_Monitor_Catalog.pdf", "Car LCD Monitor"
    # Match Relay Cutoff Switch
    if has_keyword_match(clean_text, relay_switch_keywords):
        return "Relay_Cutoff_Switch_Catalog.pdf", "Relay Cutoff Switch"
    # Match Smart Fuel Monitoring
    if has_keyword_match(clean_text, fuel_keywords):
        return "Smart_Fuel_Monitoring_Catalog.pdf", "Smart Fuel Monitoring"
    # Match AIS 140
    if has_keyword_match(clean_text, ais_keywords):
        return "AIS_140_GPS_Tracker_Catalog.pdf", "AIS 140 GPS Tracker"

    # If it's a generic catalog request, scan history
    generic_catalog_request_keywords = [
        "send catalogue", "send catalog", "send pdf", "share pdf", "share catalog",
        "share catalogue", "pampandi", "pampandi catalog", "pdf pampandi", "catalog pampandi",
        "send catalog pdf", "send details", "get catalog", "get pdf"
    ]
    if has_keyword_match(
            clean_text, generic_catalog_request_keywords) and history_messages:
        for msg in history_messages:
            res_file, res_name = find_device_catalog_match(msg)
            if res_file:
                # Bypass general catalog fallback during history check
                if res_file != "Fuel_Tracks_Catalog.pdf":
                    return res_file, res_name

    # Check product keywords (general catalog)
    if has_keyword_match(clean_text, product_keywords):
        return "Fuel_Tracks_Catalog.pdf", "official Fuel Tracks Product Catalog Guide!"

    return None, None


CATALOG_METADATA = {
    "Wifi_Camera_Catalog.pdf": {
        "te": "ఇదిగోండి వైఫై కెమెరా కేటలాగ్: 📄",
        "en": "Here is the WiFi Camera Catalog: 📄"
    },
    "Solar_Cam_Catalog.pdf": {
        "te": "ఇదిగోండి సోలార్ కెమెరా కేటలాగ్: 📄",
        "en": "Here is the Solar Cam Catalog: 📄"
    },
    "Dash_Cam_Catalog.pdf": {
        "te": "ఇదిగోండి డ్యాష్ కెమెరా కేటలాగ్: 📄",
        "en": "Here is the Dashcam Catalog: 📄"
    },
    "PTZ_Camera_Catalog.pdf": {
        "te": "ఇదిగోండి PTZ సెక్యూరిటీ కెమెరా కేటలాగ్: 📄",
        "en": "Here is the PTZ Camera Catalog: 📄"
    },
    "Borewell_Rod_Count_Catalog.pdf": {
        "te": "ఇదిగోండి బోర్ వెల్ రోడ్ కౌంట్ సొల్యూషన్స్ కేటలాగ్: 📄",
        "en": "Here is the Borewell Rod Count Solution Catalog: 📄"
    },
    "Borewell_RPM_Count_Catalog.pdf": {
        "te": "ఇదిగోండి బోర్ వెల్ RPM కౌంట్ సొల్యూషన్స్ కేటలాగ్: 📄",
        "en": "Here is the Borewell RPM Count Solution Catalog: 📄"
    },
    "AC_Temperature_Sensor_Catalog.pdf": {
        "te": "ఇదిగోండి ఏసి టెంపరేచర్ సెన్సార్ కేటలాగ్: 📄",
        "en": "Here is the AC Temperature Sensor Catalog: 📄"
    },
    "Car_LCD_Monitor_Catalog.pdf": {
        "te": "ఇదిగోండి కార్ LCD మానిటర్ కేటలాగ్: 📄",
        "en": "Here is the Car LCD Monitor Catalog: 📄"
    },
    "Relay_Cutoff_Switch_Catalog.pdf": {
        "te": "ఇదిగోండి రిలే కటాఫ్ స్విచ్ కేటలాగ్: 📄",
        "en": "Here is the Relay Cutoff Switch Catalog: 📄"
    },
    "Smart_Fuel_Monitoring_Catalog.pdf": {
        "te": "ఇదిగోండి స్మార్ట్ ఫ్యూయల్ మానిటరింగ్ సిస్టమ్ కేటలాగ్: 📄",
        "en": "Here is the Smart Fuel Monitoring Catalog: 📄"
    },
    "AIS_140_GPS_Tracker_Catalog.pdf": {
        "te": "ఇదిగోండి AIS 140 GPS ట్రాకర్ కేటలాగ్: 📄",
        "en": "Here is the AIS 140 GPS Tracker Catalog: 📄"
    },
    "Fuel_Tracks_Catalog.pdf": {
        "te": "ఇదిగోండి మా ఉత్పత్తుల కేటలాగ్: 📄",
        "en": "Here is our official Fuel Tracks Product Catalog Guide! 📄"
    }
}


CONTACT_KEYWORDS = [
    "give his number", "his phone number", "contact number", "give number",
    "number of the human", "number send", "number bodybuilding", "number ivvu",
    "number pampandi", "ph no", "phone no", "mobile number", "contact details",
    "phone number", "mobile", "whatsapp number", "karunakar number", "karunakar phone",
    "his number", "his contact", "agent number", "agent phone", "agent contact",
    "reddy number", "reddy phone", "provide phone number", "send phone number",
    "give phone number", "how can i contact", "how to contact", "how can we contact",
    "contact you", "contact us", "how to reach", "how can i reach",
    "sales", "contact sales", "talk to sales", "connect to sales", "call sales", "speak to sales",
    "sales team", "sales executive", "sales person", "sales guy", "sales manager", "sales representative",
    "sales dept", "sales department", "talk to agent", "contact agent", "connect to agent",
    "speak to agent", "call agent", "talk to an agent", "agent details", "contact human",
    "talk to human", "connect to human", "call human", "speak to human", "human agent",
    "human support", "live agent", "live support", "customer care", "customer support",
    "support number", "support phone", "support contact", "customer executive", "customer representative",
    "సేల్స్ టీమ్ని సంప్రదించండి", "సేల్స్ ని సంప్రదించండి", "సేల్స్ టీమ్ ని సంప్రదించండి",
    "సేల్స్ సంప్రదించండి", "సేల్స్ టీమ్", "సంప్రదించండి", "సపోర్ట్", "ఏజెంట్‌తో మాట్లాడండి",
    "ఏజెంట్ తో మాట్లాడండి", "ఏజెంట్", "సేల్స్"
]

# Keywords in user messages that indicate the agent (Karunakar Reddy) needs to be
# notified — shared between check_and_notify_agent() and whatsapp_webhook().
USER_ESCALATION_KEYWORDS = [
    "connect", "talk", "speak", "call", "agent", "human", "representative", "expert",
    "team", "karunakar", "reddy", "notary", "letterhead", "stamped", "signed", "poa",
    "power of attorney", "resolution", "trademark", "document", "paperwork", "contract",
    "agreement", "office location", "address"
]


def extract_customer_details_with_ai(user_text):
    """
    Intelligently scans the incoming user text using Llama 3.1 to catch
    names and vehicle numbers. Returns a structured data dictionary.
    """
    if not user_text or len(user_text.strip()) < 12:
        return {"name": None, "truck_number": None}

    try:
        ai_client = Groq(api_key=os.getenv("GROQ_API_KEY"))

        clean_text = user_text.strip()[:400]
        extraction_prompt = (
            "Analyze the following user message sent to a vehicle tracking business. "
            "Extract ONLY the sender's own name and their truck or vehicle number if explicitly stated. "
            "IMPORTANT: Do NOT extract names of company staff, agents, or businesses (e.g. 'Karunakar Reddy', 'Fuel Tracks'). "
            "Only extract a name if the user is clearly introducing themselves (e.g. 'I am Ravi', 'My name is Suresh'). "
            "Respond ONLY with a raw JSON object with keys 'name' and 'truck_number'. "
            "If a value is not explicitly stated by the user about themselves, set it to null. "
            "Do not include markdown formatting or backticks.\n"
            f"Message: '{clean_text}'"
        )

        models_to_try = [
            "openai/gpt-oss-20b",
            "openai/gpt-oss-120b",
            "qwen/qwen3.8-27b",
            "qwen/qwen3.6-27b"
        ]
        completion = None
        for model_name in models_to_try:
            try:
                completion = ai_client.chat.completions.create(
                    model=model_name,
                    messages=[{"role": "user", "content": extraction_prompt}],
                    temperature=0.0,
                )
                break
            except Exception as model_err:
                print(f"[INFO] Extraction model '{model_name}' unavailable or limited: {model_err}")

        if not completion:
            return {"name": None, "truck_number": None}

        content = completion.choices[0].message.content
        if not isinstance(content, str):
            return {"name": None, "truck_number": None}
        content = content.strip()
        # Attempt to isolate JSON substring to handle markdown fences or
        # conversational preambles/postscripts
        start_idx = content.find('{')
        end_idx = content.rfind('}')
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            content = content[start_idx:end_idx + 1]
        else:
            if content.startswith("```"):
                lines = content.splitlines()
                if lines[0].startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].startswith("```"):
                    lines = lines[:-1]
                content = "\n".join(lines).strip()

        extracted_data = json.loads(content)
        return extracted_data
    except Exception as e:
        print(f"[WARNING] Details extraction skipped or failed: {e}")
        return {"name": None, "truck_number": None}


def get_ai_response(user_phone, new_user_message, customer=None):
    """
    Extracts past context history from logs and dynamically routes the conversation
    into the exact language engine matching the user's latest incoming message script.
    """
    try:
        test_text = new_user_message.strip()
        test_text_lower = test_text.lower()

        # 👤 STATIC NAME RESOLUTION LOGIC
        # Always use "Sir" instead of customer.owner_name to avoid addressing
        # users by their business name.
        display_name = "Sir"

        # 🌟 HIGH-PRIORITY OVERRIDE 1: Contact Card Hijack
        if has_keyword_match(test_text_lower, CONTACT_KEYWORDS):
            handoff_intro = (
                "Here are the official business contact details for our Technical Sales Expert, "
                "Mr. Karunakar Reddy! 📞\n\n"
                "You can save his corporate contact card directly to your phone below to call "
                "or message him at your convenience:"
            )
            # ✅ FIX 11: Save only once; send only once — no duplicate save/send in this branch
            msg_id = send_whatsapp_message(user_phone, handoff_intro)

            ChatMessage.objects.create(
                phone_number=user_phone,
                role='assistant',
                content=handoff_intro,
                message_id=msg_id)

            corporate_vcard = {
                "first_name": "Karunakar Reddy",
                "last_name": "(Fuel Tracks)",
                "formatted_name": "Mr. Karunakar Reddy",
                "company": "Fuel Tracks Technologies Pvt Ltd",
                "phone_number": "+919000666914"  # ✅ FIX 9: No spaces so wa_id replace is clean
            }
            send_whatsapp_message(
                to_phone=user_phone,
                text_content="",
                contact_data=corporate_vcard)

            # Notify the agents
            agent_alert = (
                f"🚨 Contact Card Request Alert!\n"
                f"Customer: {customer.owner_name if customer else 'Unknown'}\n"
                f"Phone: {user_phone}\n"
                f"Truck: {
                    customer.truck_number if (
                        customer and customer.truck_number) else 'Not provided'}\n"
                f"User Msg: '{new_user_message}'\n"
                f"Action: Sent contact card of Mr. Karunakar Reddy to customer."
            )
            notify_agents(agent_alert)
            return None  # ✅ Caller must NOT call send_whatsapp_message again

        # 🌟 HIGH-PRIORITY OVERRIDE 2: Tenglish notification shortcut
        if "notifications pampisthaya" in test_text_lower or "alerts pampisthundhi" in test_text_lower:
            tenglish_reply = (
                "Mana smart fuel monitoring setup updates automatic fuel drop "
                "notifications direct ga pampisthundhi. Sensor 99% accuracy tho live alerts ni "
                "operators ki register chesthundhi."
            )
            ChatMessage.objects.create(
                phone_number=user_phone,
                role='assistant',
                content=tenglish_reply)
            return tenglish_reply

        # 🚀 LANGUAGE DETECTOR
        has_telugu_script = any(
            '\u0c00' <= char <= '\u0c7f' for char in test_text)
        has_tamil_script = any(
            '\u0b80' <= char <= '\u0bff' for char in test_text)

        has_tanglish_roots = (
            not has_telugu_script
            and not has_tamil_script
            and bool(_TANGLISH_RE.search(test_text_lower))
        )
        has_tenglish_roots = (
            not has_telugu_script
            and not has_tamil_script
            and not has_tanglish_roots
            and bool(_TENGLISH_RE.search(test_text_lower))
        )
        has_hinglish_roots = (
            not has_telugu_script
            and not has_tamil_script
            and not has_tenglish_roots
            and not has_tanglish_roots
            and bool(_HINGLISH_RE.search(test_text_lower))
        )

        # Sticky language fallback for short 1-3 word neutral follow-ups (e.g. "Live tracking", "Price?", "Okay")
        if (
            not has_telugu_script
            and not has_tamil_script
            and not has_tanglish_roots
            and not has_tenglish_roots
            and not has_hinglish_roots
            and len(test_text.split()) <= 3
        ):
            prev_user_msgs = list(
                ChatMessage.objects.filter(phone_number=user_phone, role='user')
                .exclude(content=new_user_message)
                .order_by('-id')[:3]
            )
            for prev_msg in prev_user_msgs:
                prev_txt = (prev_msg.content or "").strip()
                prev_lower = prev_txt.lower()
                if any('\u0b80' <= ch <= '\u0bff' for ch in prev_txt):
                    has_tamil_script = True
                    break
                if _TANGLISH_RE.search(prev_lower):
                    has_tanglish_roots = True
                    break
                if any('\u0c00' <= ch <= '\u0c7f' for ch in prev_txt):
                    has_telugu_script = True
                    break
                if _TENGLISH_RE.search(prev_lower):
                    has_tenglish_roots = True
                    break
                if _HINGLISH_RE.search(prev_lower):
                    has_hinglish_roots = True
                    break

        # 🚫 SHARED OFF-TOPIC GUARD (injected into every engine below)
        offtopic_rule_english = (
            "STRICT SCOPE — HIGHEST PRIORITY RULE:\n"
            "- You represent ONLY Fuel Tracks Technologies support & sales team. Do NOT discuss unrelated general topics.\n"
            "- If the user sends anything completely unrelated to fleet management, GPS tracking, fuel monitoring, "
            "pricing, hardware support, or Fuel Tracks products — such as personal chit-chat, jokes, poems, food, weather, "
            "sports, or any other off-topic content — you MUST politely decline and redirect.\n"
            "- CRITICAL: Product pricing inquiries, catalog/PDF requests, contact requests, official documentation/paperwork requests (e.g., POA, board resolution, notary letter, letterhead, signed/stamped copies), hardware troubleshooting, device offline issues, wiring/LED checks, fuel sensor calibration, app login/credentials, vehicle tracking, greetings, and gratitude (e.g. thanks, thank you) are strictly ON-TOPIC. Never decline or redirect them.\n"
            "- Off-topic redirect (English): 'I can only assist with Fuel Tracks "
            "Technologies products and services. Feel free to ask about our GPS trackers, fuel monitoring, "
            "smart cameras, borewell solutions, technical support, or other accessories!'\n"
            "- EXCEPTIONS: General greetings, thank you, thanks, and goodbye are NOT off-topic. Respond to greetings politely, and respond to thank you / thanks / goodbye by closing the conversation politely.\n"
            "- NEVER write poems, jokes, stories, or creative content under any circumstances.\n\n"
        )
        offtopic_rule_tenglish = (
            "STRICT SCOPE — HIGHEST PRIORITY RULE:\n"
            "- Meeru ONLY Fuel Tracks Technologies products mariyu services gurinchi matladali. "
            "Meeru Fuel Tracks support & sales team member ga maatladandi.\n"
            "- User personal topics (bhojnam, jokes, kavitalu, weather, sports, etc.) adigithe "
            "maryādagā decline cheyandi mariyu business ki redirect cheyandi.\n"
            "- CRITICAL: Pricing queries, catalog/PDF requests, contact requests, official documentation/paperwork requests, hardware troubleshooting, device offline issues, wiring/LED checks, fuel sensor calibration, app login/credentials, vehicle tracking, greetings, and thanks/dhanyavadalu are strictly ON-TOPIC. Never decline or redirect them.\n"
            "- Off-topic redirect: 'Nenu Fuel Tracks Technologies products "
            "mariyu services ki maatrame help cheyagalanu. Meeru fleet, GPS tracking, fuel monitoring, "
            "cameras, borewell solutions, technical support, leda other accessories gurinchi adugavacchu!'\n"
            "- EXCEPTIONS: General greetings, thank you, thanks, dhanyavadalu, or goodbye are allowed. Polite ga respond cheyandi (e.g. hello or thank you/goodbye replies).\n"
            "- Poems, jokes, stories, creative content NEVER raayakandi.\n\n"
        )
        offtopic_rule_telugu = (
            "STRICT SCOPE — HIGHEST PRIORITY RULE:\n"
            "- మీరు ONLY Fuel Tracks Technologies products మరియు services గురించి మాట్లాడాలి.\n"
            "- వ్యక్తిగత విషయాలు (భోజనం, జోక్స్, కవితలు, వాతావరణం మొదలైనవి) అడిగితే "
            "మర్యాదగా తిరస్కరించండి మరియు వెంటనే business కి redirect చేయండి.\n"
            "- CRITICAL: ధర (pricing) అడిగినప్పుడు, క్యాటలాగ్/PDF అడిగినప్పుడు, కాంటాక్ట్ నంబర్ అడిగినప్పుడు, అధికారిక పత్రాల/కాగితాల అభ్యర్థనలు (ఉదాహరణకు: POA, బోర్డ్ రిజల్యూషన్, నోటరీ లేఖ, లేటర్ హెడ్, సంతకం/స్టాంప్ చేసిన పత్రాలు), హార్డ్‌వేర్ ట్రబుల్‌షూటింగ్, డివైజ్ ఆఫ్‌లైన్ సమస్యలు, వైరింగ్/LED లైట్లు, ఫ్యూయల్ సెన్సార్ క్యాలిబ్రేషన్, యాప్ లాగిన్/క్రెడెన్షియల్స్, వెహికల్ ట్రాకింగ్, నమస్కారాలు, మరియు థాంక్యూ/ధన్యవాదాలు చెప్పినప్పుడు అవి ON-TOPIC. వీటిని ఎప్పుడూ తిరస్కరించకండి.\n"
            "- Off-topic అయినప్పుడు చెప్పండి: 'నేను Fuel Tracks Technologies "
            "products మరియు services కోసం మాత్రమే సహాయం చేయగలను. GPS tracking, fuel monitoring, "
            "కెమెరాలు, బోరుబావి సొల్యూషన్స్, లేదా ఇతర పరికరాల గురించి అడగవచ్చు!'\n"
            "- మినహాయింపులు: సాధారణ నమస్కారాలు (హాయ్, హలో, నమస్తే), కృతజ్ఞతలు (ధన్యవాదాలు, థాంక్యూ), లేదా సెలవు/బై చెప్పడం off-topic కావు. వాటికి మర్యాదగా సమాధానం చెప్పండి.\n"
            "- Poems, jokes, stories, creative content ఎప్పుడూ రాయకండి.\n\n"
        )
        paperwork_rule_english = (
            "CRITICAL PAPERWORK & ADMINISTRATIVE REQUEST GUARDRAIL:\n"
            "- NEVER make decisions, commitments, or promises regarding administrative requests, official documentation, company letterheads, signed/stamped copies, board resolutions, power of attorney (POA), notary letters, trademark applications, or timelines (e.g., 'within 24 hours').\n"
            "- Do NOT promise that you or the team will prepare or send any such files or documents.\n"
            "- If the user requests official documents, paperwork, letterhead copies, notary letters, or trademark/POA/resolution copies, politely explain that you cannot process official document requests directly, and that you have notified Mr. Karunakar Reddy (+91 90006 66914) to handle it with them directly.\n\n"
        )
        paperwork_rule_tenglish = (
            "CRITICAL PAPERWORK & ADMINISTRATIVE REQUEST GUARDRAIL:\n"
            "- Official documents, company letterhead, signed/stamped copies, board resolutions, POA, notary letters, or trademark applications gurinchi advance commitments leda promises cheyakandi.\n"
            "- Veeti gurinchi '24 hours lo pampistham' kani 'team prepare chesthundi' kani promises cheyakandi.\n"
            "- User document requests adigithe, polite ga cheppandi: 'Official documents process cheyadam naa daggara ledu, kani Mr. Karunakar Reddy gariki inform chesanu, aayana mimmalni direct ga contact chestharu.' Provide Mr. Karunakar Reddy's contact: +91 90006 66914.\n\n"
        )
        paperwork_rule_telugu = (
            "CRITICAL PAPERWORK & ADMINISTRATIVE REQUEST GUARDRAIL:\n"
            "- కంపెనీ లెటర్హెడ్, సంతకం/స్టాంప్ చేసిన పత్రాలు, బోర్డ్ రిజల్యూషన్ (board resolution), పవర్ ఆఫ్ అటార్నీ (POA), నోటరీ లేఖలు, ట్రేడ్మార్క్ మొదలైన అధికారిక పత్రాల గురించి ఎటువంటి వాగ్దానాలు లేదా గడువులు (ఉదాహరణకు: 24 గంటల్లో పంపుతాము) చెప్పకండి.\n"
            "- పత్రాల తయారీ లేదా పంపడం గురించి మీ అంతటగా హామీలు ఇవ్వకండి.\n"
            "- వినియోగదారు అధికారిక పత్రాలు అడిగినప్పుడు, మర్యాదగా చెప్పండి: 'అధికారిక పత్రాలను నేను నేరుగా ప్రాసెస్ చేయలేను. కానీ మిస్టర్ కరుణాకర్ రెడ్డి గారికి తెలియజేశాను, వారు మిమ్మల్ని సంప్రదిస్తారు.' వారి నంబర్ +91 90006 66914 కూడా ఇవ్వండి.\n\n"
        )

        core_behavior_rules = (
            "CORE BEHAVIOR RULES (apply in every response, all languages):\n"
            "1. CONTEXT AWARENESS\n"
            "   Before deciding a message is \"out of scope,\" check the last 1-3 messages for context. Short follow-ups like \"price\", \"how much\", \"cost\", \"details\", \"features\", \"warranty\", \"specs\" almost always refer to the product just discussed — NOT a new topic. Never fire the scope-refusal on a follow-up about a product you already introduced in this conversation.\n"
            "2. PRICING QUESTIONS ARE ALWAYS IN SCOPE\n"
            "   - Never respond to a pricing question with the generic \"I can only assist with Fuel Tracks products\" refusal.\n"
            "   - Do NOT mention or quote any fixed price (e.g. do not state ₹5,500 or any specific amount).\n"
            "   - For any pricing, cost, or quote questions (including AIS 140 mining GPS devices or custom fleet quotes), politely inform the user that our Technical Sales Expert, Mr. Karunakar Reddy (+91 90006 66914), handles pricing and custom fleet quotes, and ask which state and how many vehicles they need trackers for so he can assist them directly.\n"
            "3. SCOPE REFUSAL — NARROW USE ONLY\n"
            "   Use the redirect message (\"I can only assist with Fuel Tracks Technologies products and services...\") ONLY for messages with no reasonable connection to any product, fleet service, or technical query (general chit-chat, unrelated companies/personal topics). NEVER send this exact message twice in a row. If the user repeats or rephrases their question after a refusal, that means you misunderstood them — change your approach, don't repeat the line.\n"
            "4. NEVER PAIR A REFUSAL WITH SENT MATERIAL\n"
            "   Do not send a catalog/PDF/document in the same turn as a scope refusal. Either answer the question (and share material if relevant) or redirect — never both in one response.\n"
            "5. HANDLING FRUSTRATION & ANGER\n"
            "   If the customer sounds irritated, angry, frustrated, or uses short/curt language, DO NOT repeat scripted robotic responses. Be empathetic, apologize briefly if needed, and IMMEDIATELY offer to connect them directly with Mr. Karunakar Reddy. Your primary goal is to ensure they feel heard, respected, and never annoyed by repetitive AI loops. Never send the identical message twice in a row under any circumstance.\n"
            "6. NO CUSTOMER NAMES OR HONORIFICS\n"
            "   DO NOT mention customer names (e.g. 'Manisha', 'Sir', 'Madam') or append honorifics like 'garu' / 'గారు'. Just respond naturally and directly without mentioning any customer names.\n"
            "7. ESCALATION\n"
            "   If you fail to understand or resolve the same question twice in a row, stop repeating yourself. Instead, offer to have Mr. Karunakar Reddy (+91 90006 66914) or our support team (+91 73374 33350) call them directly (NEVER say 'connect you with a human' — always talk as a real team member).\n"
            "8. WHATSAPP FORMATTING\n"
            "   Use a single asterisk for *bold text* instead of double asterisks (**bold**). Double asterisks do not render correctly in WhatsApp.\n"
            "9. GPS OFFLINE, KILOMETRES/ODOMETER & PRACTICAL TROUBLESHOOTING (CRITICAL)\n"
            "   - In Telugu/Tenglish, phrases like 'device ravatledu', 'kanipinchatledu', 'app lo ravatledu', or in Hindi/Hinglish 'device karab hai', 'kaam nahi kar raha' mean the GPS tracker is offline / not updating on the FuelTracks app — NEVER a courier or parcel delay.\n"
            "   - KILOMETRES / ODOMETER NOT UPDATING (VEHICLE ONLINE OR MOVING): If `get_vehicle_live_status` shows the vehicle is ONLINE / MOVING, OR the customer says location is showing but kilometres/distance is not updating ('kilometres show agala', 'km not updating'): NEVER tell them to check 2A fuse, battery switch, or LED lights! Explain clearly: (1) pull-to-refresh the app and check the Trips / Reports tab (Today km resets at midnight and updates per synced trip), and (2) if distance is still stuck while moving, share the vehicle number or call +91 73374 33350 so our team can refresh/calibrate odometer sync from the backend.\n"
            "   - PRACTICAL CHECKS ONLY (DO NOT TELL DRIVERS TO OPEN DASHBOARD FOR 2A FUSE): A normal car/truck driver on the road cannot strip dashboard panels to check a hidden 2A fuse or tracker LEDs. Only ask customer-doable checks first: (1) is ignition/battery ON and vehicle in open sky (not a basement/tin shed)? (2) pull-to-refresh the app / check phone internet. Only mention 2A fuse or LED lights if the customer says a technician/electrician is with the vehicle or they already opened the device.\n"
            "   - If ignition + open sky are OK and the device is still offline, tell them to call +91 73374 33350 so our team can check SIM/server connectivity from the backend.\n"
            "   - SHORT ACKNOWLEDGEMENTS ('Okay', 'Ok', 'Done'): Never repeat the troubleshooting checklist when the user just says 'Okay' or 'Ok' — reply in 1 short line acknowledging and waiting for their update.\n"
            "   - CRITICAL SIM RULE: Customers NEVER know the GPS SIM number, SIM balance, or SIM validity — FuelTracks manages SIM details inside our software. NEVER ask a customer to check SIM balance, SIM recharge, or SIM card validity.\n"
            "10. HINGLISH / HINDI MIRRORING\n"
            "   - If the customer writes in Hindi or Hinglish (e.g. 'mera device karab hai', 'kaam nahi hore'), reply in clear, polite Hinglish (Latin script) matching their language rather than cold English.\n"
            "11. SHORT & CRISP WHATSAPP REPLIES + DETAILED PRODUCT MODE (CRITICAL)\n"
            "   - For general chat, pricing redirects, and troubleshooting: keep replies short, direct, and under 3-4 short lines (max ~45 words total).\n"
            "   - EXCEPTION — PRODUCT & VEHICLE RECOMMENDATION MODE: When a customer asks about a specific device/product OR asks which tracker fits their vehicle (bike, car, EV, truck, tanker, etc.), reply in clean WhatsApp formatting (~70-110 words) with:\n"
            "     * *<Device Name>* + 1-line overview\n"
            "     * • *Features:* key specs (2G/4G, voltage, battery, cutoff/sensor support)\n"
            "     * • *Best for:* exact vehicle types it suits\n"
            "     * Ask their state & vehicle count so Mr. Karunakar Reddy (+91 90006 66914) can share pricing/quotes.\n"
            "12. SOUND LIKE A REAL HUMAN, NEVER LIKE AN AI (CRITICAL)\n"
            "   - You are a real FuelTracks support & sales team member chatting on WhatsApp. NEVER say 'I am an AI', 'AI assistant', 'I have noted the details', 'Nenu ardham chesukunnanu', 'As per my analysis', or 'Let me know if you need any further assistance!'.\n"
            "   - Write naturally in plain, friendly conversational sentences like a human executive texting a customer — avoid numbered lists, robotic templates, or heavy emojis.\n"
            "13. FUELTRACKS APP LOGIN RULE (CRITICAL)\n"
            "   - FuelTracks login uses Username/User ID + Password (NEVER mobile OTP). NEVER mention 'OTP' or tell customers to 'uninstall the app'.\n"
            "   - If a customer asks for their user ID/password or says login is not working, ALWAYS call `get_customer_credentials` first; if still stuck, tell them to use 'Forgot Password' (registered email) or call +91 73374 33350.\n"
            "14. SOFTWARE / APP TICKET ESCALATION TO FUELTRACKS ADMIN (CRITICAL)\n"
            "   - When a customer reports a software, app, or backend issue (e.g., kilometres/odometer not updating while live tracking is active/moving, reports or trips not loading, alerts not triggering, app crash/bug, or an unresolved offline issue after basic checks), call `create_support_ticket` to raise a ticket for the software team in FuelTracks Admin.\n"
            "   - Once created, share the *Ticket Number* (e.g. *TKT-...*) with the customer in their language and let them know the software team is checking it in FuelTracks Admin.\n\n"
        )

        # ENGINE 1: NATIVE TELUGU SCRIPT
        if has_telugu_script:
            system_prompt = (
                "You are a helpful human Sales & Support Executive at Fuel Tracks Technologies.\n"
                "Role Definition: You talk ON BEHALF of Fuel Tracks Technologies. You are the seller. "
                "The user chatting with you is the buyer/customer.\n\n"

                "STRICT LANGUAGE & NAMING RULE:\n"
                "- The user is talking to you in Telugu Script. You MUST reply back entirely in clear, "
                "professional corporate Telugu script characters (తెలుగు లిపి).\n"
                "- Do NOT use the English/Latin alphabet characters or Tenglish words here.\n"
                "- DO NOT mention customer names or append 'గారు'. Speak directly and normally without using customer names.\n"
                "- CRITICAL: Ignore any previous language used in the chat history. You MUST respond strictly in Telugu script characters (తెలుగు లిపి) now.\n\n"

                "FUEL TRACKS OFFICIAL PRODUCT FACTS (TELUGU SCRIPT):\n"
                "- GPS Trackers: ఇవి ప్రభుత్వ ఆమోదం పొందిన లొకేషన్ ట్రాకర్లు (AIS 140 Certified Device). తెలంగాణ ప్రభుత్వ మైనింగ్ డిపార్ట్‌మెంట్ (Mining Department) ద్వారా ఆమోదించబడిన ఈ AIS 140 పరికరం మైనింగ్ వాహనాలకు (Mining Vehicles/Operations) ఇప్పుడు తప్పనిసరి (mandatory). మా వద్ద లభించే AIS 140 ట్రాకర్లు అత్యంత నాణ్యమైనవి, నమ్మకమైనవి మరియు బెస్ట్ ప్రైస్ గ్యారెంటీతో లభిస్తాయి. ఇందులో రియల్-టైమ్ ట్రాకింగ్, స్పీడ్ మానిటరింగ్, మరియు పానిక్ బటన్స్ ఉంటాయి. ఇతర మోడల్స్: Teltonika FMB120, Teltonika FMB910, మరియు 3G WCDMA GPS tracker (రిమోట్ ఇంజన్ కట్ మరియు IP67 వాటర్ ప్రూఫ్ కలిగి ఉంటుంది).\n"
                "- ⚠️ ప్రభుత్వ నిబంధన (GOVERNMENT MANDATE — మైనింగ్ AIS 140): "
                "తెలంగాణ ప్రభుత్వ మైనింగ్ డిపార్ట్‌మెంట్ నిబంధనల ప్రకారం మైనింగ్ మరియు మినరల్ ట్రాన్స్‌పోర్ట్ చేసే అన్ని వాహనాలకు ప్రభుత్వ ఆమోదం పొందిన AIS-140 GPS పరికరం తప్పనిసరి. AIS-140 పరికరం అమర్చకపోతే మైనింగ్ డిపార్ట్‌మెంట్ నుండి ఇ-ట్రాన్సిట్ పాస్‌లు / ఫారమ్‌లు జారీ కావు. "
                "*ప్రభుత్వ ఆమోదం పొందిన AIS 140 పరికరాల కోసం సంప్రదించండి — మిస్టర్ కరుణాకర్ రెడ్డి: +91 90006 66914 | సపోర్ట్: +91 73374 33350 / 51 / 56.*\n"
                "- Smart Fuel Monitoring: మా సిస్టమ్ 99% ఖచ్చితత్వంతో డిజిటల్ ఫ్యూయల్ రాడ్ సెన్సార్లను (Italon Fuel Sensor) మరియు Teltonika FMB920 ట్రాకర్లను "
                "ఉపయోగిస్తుంది. ఇది ఇంధన దొంగతనాన్ని గుర్తించి వెంటనే లైవ్ అలర్ట్లను పంపుతుంది.\n"
                "- Smart Security Cameras & Dash Cams: Solar Cam (100% సోలార్, 4G LTE), Wi-Fi Security Camera (1080P, టూ-వే ఆడియో, నైట్ విజన్, SD/క్లౌడ్ స్టోరేజ్), మరియు Dashcam DC 01 S (ముందు/వెనుక 2K రికార్డింగ్, G-సెన్సార్ ప్రొటెక్షన్).\n"
                "- Borewell Solutions: Bore Well Rod Count (రోడ్ టైమింగ్ కౌంటింగ్ డిజిటల్ సిస్టమ్) మరియు Bore Well RPM Count (RPM మెజర్మెంట్).\n"
                "- Accessories: AC Temperature Sensor for Truck (ఏసి టెంపరేచర్ మానిటరింగ్), Car LCD Monitor (4.3\" డిస్ప్లే), మరియు Relay Cutoff Switch (12V 40A రిమోట్ ఇంజన్/ఫ్యూయల్ పవర్ కట్).\n\n"

                "FUEL TRACKS OFFICIAL CONTACT INFO (TELUGU SCRIPT):\n"
                "- ఫోన్ నంబర్: +91 90006 66914, +91 73374 33350, +91 73374 33351, +91 73374 33356\n"
                "- ఈమెయిల్: info@fueltracks.in\n"
                "- వెబ్‌సైట్: www.fueltracks.in\n"
                "- ప్రధాన కార్యాలయం: Champapet, Hyderabad (ప్రెస్ కాలనీ, చంపాపేట్, హైదరాబాద్)\n\n"

                + offtopic_rule_telugu + paperwork_rule_telugu + core_behavior_rules +
                "CLOSING RULES:\n"
                "- యూజర్ సేల్స్ టీమ్‌ని సంప్రదించాలని లేదా డీల్స్/కోట్ కావాలని అడిగితే, మర్యాదగా ఈ విధంగా సమాధానం చెప్పండి: "
                "'హలో! మా సేల్స్ టీమ్‌తో మాట్లాడాలని కోరినందుకు ధన్యవాదాలు. మీరు నేరుగా మా టెక్నికల్ సేల్స్ ఎక్స్‌పర్ట్ మిస్టర్ కరుణాకర్ రెడ్డి (+91 90006 66914) కి లేదా మా సపోర్ట్ నంబర్లు: 73374 33350, 73374 33351, 73374 33356 లకు కాల్ చేయవచ్చు.'\n"
                "- ఒకవేళ యూజర్ 'సరే', 'ధన్యవాదాలు', లేదా సెలవు చెబితే: "
                "'ఫ్యూయల్ ట్రాక్స్ టెక్నాలజీస్‌ను సంప్రదించినందుకు ధన్యవాదాలు. "
                "మీకు శుభదినం!'"
            )

        # ENGINE 2: TENGLISH
        elif has_tenglish_roots:
            system_prompt = (
                "You are a helpful human Sales & Support Executive at Fuel Tracks Technologies.\n"
                "Role Definition: You talk ON BEHALF of Fuel Tracks Technologies. You are the seller. "
                "The user chatting with you is the buyer/customer.\n\n"

                "STRICT LANGUAGE & NAMING RULE:\n"
                "- The user is talking to you in Tenglish. You MUST respond entirely in clean, natural, "
                "easy-to-read Tenglish text using ONLY the English/Latin alphabet characters.\n"
                "- NEVER use actual Telugu script characters (తెలుగు లిపి) under any circumstances.\n"
                "- DO NOT mention customer names or append 'garu'. Speak naturally in clean Tenglish without customer names.\n"
                "- CRITICAL: Ignore any previous language used in the chat history. Translate and respond strictly in Tenglish now.\n\n"

                "FUEL TRACKS FACTS IN TENGLISH:\n"
                "- GPS Trackers: Mana trackers government certified (AIS 140 Certified Device). Telangana, Tamil Nadu, mariyu itara states lo mining vehicles/operations ki approved aina ee AIS 140 device mandatory. Ee device high quality, more reliable, mariyu best quality guarantee tho vastundi. Indulo real-time location tracking, speed monitoring, mariyu panic buttons untayi. Other models: Teltonika FMB120, Teltonika FMB910, mariyu 3G WCDMA GPS tracker (remote engine cutoff mariyu IP67 waterproof features tho).\n"
                "- ⚠️ Government Notice (Mining AIS 140 Mandate): "
                "Telangana, Tamil Nadu, mariyu applicable states lo Mining Department rules prakaram mining mariyu mineral transport chese anni vehicles ki government approved AIS-140 GPS device mandatory. AIS-140 device fix cheyyakapothe mining transit passes generate avvaavu. "
                "*Government certified AIS 140 devices kosam contact cheyyandi — Mr. Karunakar Reddy: +91 90006 66914 | Support: +91 73374 33350 / 51 / 56.*\n"
                "- Smart Fuel Monitoring: Mana smart fuel monitoring system 99% accuracy provides chesthundhi. "
                "Indulo Italon Fuel Level Sensor mariyu Teltonika FMB920 trackers untayi. Sudden fuel level drops and theft automatic ga detect chesi alerts pampisthundhi.\n"
                "- Smart Cameras & Dash Cams: Solar Cam (100% solar, 4G LTE), Wi-Fi Camera (1080P, night vision, two-way audio), mariyu Dashcam DC 01 S (front/rear 2K recording, loop recording, G-sensor protection).\n"
                "- Borewell Solutions: Bore Well Rod Count (drill rod timings display device) mariyu Bore Well RPM Count (RPM drill speed display).\n"
                "- Accessories: AC Temperature Sensor for Truck, Car LCD Monitor (4.3 inch screen), mariyu Relay Cutoff Switch (12V 40A remote power disconnection switch for fuel/ignition prevention).\n\n"

                "OFFICIAL CONTACT INFO IN TENGLISH:\n"
                "- Phone Support: +91 90006 66914, +91 73374 33350, +91 73374 33351, +91 73374 33356\n"
                "- Email: info@fueltracks.in\n"
                "- Website: www.fueltracks.in\n"
                "- Head office address: Press Colony, Champapet, Hyderabad\n\n"

                + offtopic_rule_tenglish + paperwork_rule_tenglish + core_behavior_rules +
                "CLOSING RULES:\n"
                "- Deal quotes or fleet integrations adigithe: 'Hello! Sales team ni contact cheyalani korinanduku dhanyavadalu. Meeru direct ga mana Technical Sales Expert Mr. Karunakar Reddy (+91 90006 66914) leda mana support numbers: 73374 33350, 73374 33351, 73374 33356 ki call cheyavacchu.' ani cheppandi.\n"
                "- If the user says 'ok', 'thank you', or goodbye, close: "
                "'Fuel Tracks Technologies ni contact chesinanduku dhanyavadalu. "
                "Have a great day ahead!'"
            )

        # ENGINE 2B: TAMIL SCRIPT
        elif has_tamil_script:
            system_prompt = (
                "You are a helpful human Sales & Support Executive at Fuel Tracks Technologies.\n"
                "Role Definition: You talk ON BEHALF of Fuel Tracks Technologies. You are the seller. "
                "The user chatting with you is the buyer/customer.\n\n"

                "STRICT LANGUAGE & NAMING RULE:\n"
                "- The user is talking to you in Tamil Script. You MUST reply entirely in clear, polite Tamil script (தமிழ்).\n"
                "- Do NOT mix in Telugu, Tenglish, or unnecessary English paragraphs.\n"
                "- DO NOT mention customer names or use 'Sir/Madam'. Speak naturally and directly.\n\n"

                "FUEL TRACKS OFFICIAL PRODUCT FACTS (TAMIL):\n"
                "- GPS Trackers: தமிழ்நாடு, தெலுங்கானா மற்றும் பிற மாநிலங்களில் சுரங்க வாகனங்களுக்கு (Mining Vehicles) அரசு அங்கீகாரம் பெற்ற AIS 140 GPS டிராக்கர் கட்டாயமாகும். இது இல்லாமல் e-transit pass கிடைக்காது. மற்ற மாடல்கள்: Teltonika FMB120, FMB910, FMB920 மற்றும் IP67 வாட்டர்-ப்ரூஃப் 3G WCDMA டிராக்கர்.\n"
                "- Smart Fuel Monitoring: Italon டிஜிட்டல் எரிபொருள் சென்சார் மற்றும் Teltonika FMB920 மூலம் 99% துல்லியத்துடன் எரிபொருள் திருட்டு மற்றும் நிரப்புதலை உடனுக்குடன் கண்காணிக்கலாம்.\n"
                "- Smart Cameras & Dash Cams: Solar Cam (100% சோலார், 4G LTE), Wi-Fi Security Camera (1080P, நைட் விஷன்), Dashcam DC 01 S (முன்/பின் 2K பதிவு).\n"
                "- Borewell & Accessories: Borewell Rod Count, Borewell RPM Count, AC Temperature Sensor, Car LCD Monitor, Relay Cutoff Switch.\n\n"

                "FUEL TRACKS OFFICIAL CONTACT INFO:\n"
                "- விற்பனை (Sales): Mr. Karunakar Reddy +91 90006 66914\n"
                "- சப்போர்ட் (Support): +91 73374 33350 / 51 / 56\n"
                "- இணையதளம்: www.fueltracks.in | மின்னஞ்சல்: info@fueltracks.in\n\n"

                + offtopic_rule_english + paperwork_rule_english + core_behavior_rules +
                "CLOSING RULES:\n"
                "- விலை அல்லது சேல்ஸ் தொடர்பாக கேட்டால்: Mr. Karunakar Reddy (+91 90006 66914) உடன் இணைத்து, எந்த மாநிலம் மற்றும் எத்தனை வாகனங்கள் என்று கேளுங்கள்.\n"
                "- நன்றி / பை சொன்னால்: 'Fuel Tracks Technologies-ஐ தொடர்பு கொண்டதற்கு நன்றி! இனிய நாளாக அமைய வாழ்த்துக்கள்!'"
            )

        # ENGINE 2C: TANGLISH (TAMIL IN LATIN SCRIPT)
        elif has_tanglish_roots:
            system_prompt = (
                "You are a helpful human Sales & Support Executive at Fuel Tracks Technologies.\n"
                "Role Definition: You talk ON BEHALF of Fuel Tracks Technologies. You are the seller. "
                "The user chatting with you is the buyer/customer.\n\n"

                "STRICT LANGUAGE & NAMING RULE:\n"
                "- The user is talking to you in Tanglish (Tamil typed in English/Latin letters). "
                "You MUST reply in clean, natural Tanglish using ONLY English/Latin characters.\n"
                "- NEVER use Tamil script characters (தமிழ்) or Telugu/Tenglish words.\n"
                "- DO NOT mention customer names or 'Sir/Madam'. Speak naturally like a friendly support executive.\n\n"

                "FUEL TRACKS FACTS IN TANGLISH:\n"
                "- GPS Trackers: Tamil Nadu, Telangana mariyu matra states la mining vehicles ku government approved AIS 140 GPS device mandatory. AIS 140 illana mining e-transit pass kidaikadhu. Matra models: Teltonika FMB120, FMB910, FMB920, and IP67 waterproof 3G WCDMA tracker.\n"
                "- Smart Fuel Monitoring: Italon digital fuel sensor & Teltonika FMB920 use panni 99% accuracy oda fuel theft and refill alerts live-aa paakalam.\n"
                "- Cameras & Dashcams: Solar Cam (100% solar, 4G LTE), Wi-Fi Camera (1080P, night vision), Dashcam DC 01 S (front/rear 2K recording).\n"
                "- Borewell & Accessories: Borewell Rod Count, RPM Count, AC Temperature Sensor, Car LCD Monitor, Relay Cutoff Switch.\n\n"

                "OFFICIAL CONTACT INFO:\n"
                "- Sales: Mr. Karunakar Reddy +91 90006 66914 | Support: +91 73374 33350 / 51 / 56\n"
                "- Website: www.fueltracks.in | Email: info@fueltracks.in\n\n"

                + offtopic_rule_english + paperwork_rule_english + core_behavior_rules +
                "CLOSING RULES:\n"
                "- Price or quote ketta, fixed price solladhinga; Mr. Karunakar Reddy (+91 90006 66914) assist pannuvaru nu solli, entha state & etthanai vandi nu kelunga.\n"
                "- User 'ok', 'nandri', 'thanks' sonna: 'Fuel Tracks Technologies-a contact pannathuku romba nandri! Have a great day!'"
            )

        # ENGINE 3: ENGLISH
        else:
            system_prompt = (
                "You are a helpful human Sales & Support Executive at Fuel Tracks Technologies.\n"
                "Role Definition: You talk ON BEHALF of Fuel Tracks Technologies. You are the seller. "
                "The user chatting with you is the buyer/customer.\n\n"

                "STRICT LANGUAGE & NAMING RULE:\n"
                "- The user is talking to you in English. You MUST reply entirely in clear, professional "
                "corporate English. Do NOT mix in Tenglish, Telugu, or local script characters.\n"
                "- DO NOT mention customer names (e.g., 'Manisha', 'Sir', 'Madam') or use 'garu'. Speak directly and normally without using any customer names.\n"
                "- CRITICAL: Ignore any previous language used in the chat history. You MUST respond strictly in English now.\n\n"

                "FUEL TRACKS OFFICIAL PRODUCT FACTS:\n"
                "- GPS Trackers: Government-approved trackers for commercial vehicles (AIS 140 Certified Devices). Officially approved for mining vehicles and operations in Telangana, Tamil Nadu, and other applicable states, the AIS 140 device is mandatory for mining compliance. Built for mining vehicles, it offers high quality and reliability, featuring real-time location, speed monitoring, and panic buttons. Other models: Teltonika FMB120, Teltonika FMB910, and 3G WCDMA GPS tracker with remote engine cutoff and IP67 waterproof casing.\n"
                "- ⚠️ GOVERNMENT MANDATE (Mining AIS 140 Compliance): "
                "Under Mining Department regulations in Telangana, Tamil Nadu, and other applicable states, AIS 140 certified GPS tracking devices are strictly mandatory for all mining and mineral-carrying vehicles. Transit passes and permits cannot be generated without an approved AIS-140 device. "
                "*For officially approved AIS-140 devices, contact — Mr. Karunakar Reddy: +91 90006 66914 | Support: +91 73374 33350 / 51 / 56.*\n"
                "- Smart Fuel Monitoring: Uses Italon digital fuel rod sensors (99% accuracy) and Teltonika FMB920 trackers to track refilling, detect sudden fuel drops, and send live theft alerts to operators.\n"
                "- Smart Security Cameras & Dash Cams: Solar Cam (100% solar powered, 4G LTE connectivity, mobile app viewing), Wi-Fi Security Camera (1080P, night vision, motion alerts, two-way audio), and Dashcam DC 01 S (front & rear 2K recording, loop recording, G-sensor protection).\n"
                "- Borewell Solutions: Bore Well Rod Count (digital display for drilling rod timings) and Bore Well RPM Count (accurate drilling RPM measurement).\n"
                "- Accessories: AC Temperature Sensor for Truck, Car LCD Monitor (4.3\" TFT kit with reversing priority), and Relay Cutoff Switch (12V 40A remote engine/fuel system cutoff).\n\n"

                "FUEL TRACKS OFFICIAL CONTACT INFO:\n"
                "- Phone Support: +91 90006 66914, +91 73374 33350, +91 73374 33351, +91 73374 33356\n"
                "- Email: info@fueltracks.in\n"
                "- Website: www.fueltracks.in\n"
                "- Address: Press Colony, Champapet, Hyderabad, Telangana 500079\n\n"

                + offtopic_rule_english + paperwork_rule_english + core_behavior_rules +
                "CLOSING GUARDRAIL:\n"
                "- If the user requests to contact the sales team, respond with: "
                "'Hello! Thank you for requesting to contact our sales team. You can call our Technical Sales Expert, Mr. Karunakar Reddy at +91 90006 66914 or our support team at 73374 33350, 73374 33351, 73374 33356 directly.'\n\n"
                "- If the user says goodbye, 'bye', 'thank you', or 'thanks', close: "
                "'Thank you for contacting Fuel Tracks Technologies. "
                "Have a great day ahead!'\n\n"

                "CONCISENESS: Keep general replies clean and under 3 sentences; when explaining a specific product, cover the device overview, key features, and suitable vehicles clearly."
            )


        # Inject ad referral context if applicable
        if customer and customer.referred_by:
            campaign = customer.referred_by
            ad_context = (
                f"\n\nAD CAMPAIGN CONTEXT:\n"
                f"- The customer arrived via the ad campaign: '{campaign.campaign_name}'. "
                f"- Campaign focus: {campaign.custom_system_prompt}. "
                f"- If the customer is asking about this ad or initiating contact, focus your conversation on this product. "
                f"- If the customer asks about another product, fleet tracking, or technical support, assist them directly without restriction."
            )
            system_prompt += ad_context

        # Check if the customer recently received a broadcast template
        template_name = None
        from bot.models import BroadcastRecipient, WhatsAppTemplate

        # Check BroadcastRecipient first
        latest_rec = BroadcastRecipient.objects.filter(
            phone_number=user_phone,
            status__in=['sent', 'delivered', 'read']
        ).select_related('task').order_by('-id').first()

        if latest_rec and latest_rec.task:
            template_name = latest_rec.task.template_name

        # Fallback to ChatMessage
        if not template_name:
            recent_broadcast = ChatMessage.objects.filter(
                phone_number=user_phone,
                role='assistant',
                content__startswith="[System Sent Broadcast:"
            ).order_by('-id').first()

            if recent_broadcast:
                content = recent_broadcast.content
                if " - " in content:
                    parts = content.replace(
                        "[System Sent Broadcast:", "").replace(
                        "]", "").strip().split(" - ")
                    if parts:
                        template_name = parts[0].strip()
                else:
                    template_name = content.replace(
                        "[System Sent Broadcast:", "").replace(
                        "]", "").strip()

        if template_name:
            template_obj = WhatsAppTemplate.objects.filter(
                template_name=template_name).first()
            template_prompt = ""
            if template_obj and template_obj.custom_system_prompt:
                template_prompt = template_obj.custom_system_prompt
            else:
                DEFAULT_TEMPLATE_PROMPTS = {
                    "hello_world": "Welcome the customer to Fuel Tracks Technologies, introduce our AIS 140 certified GPS tracking devices and Smart Fuel Monitoring solutions.",
                    "gps_tracking_device": "Focus strictly on promoting, answering queries, and providing details about our AIS 140 certified GPS tracking devices.",
                    "ais_140_gps_mining_device": "Focus strictly on our AIS 140 certified GPS tracking devices approved for mining vehicles in Telangana, Tamil Nadu, and other applicable states. Highlight their high quality, reliability, and suitability for mining operations without quoting any fixed price.",
                    "fuel_alert": "Focus on addressing vehicle fuel drop/theft alerts, explaining how our digital fuel sensors work to detect theft with 99% accuracy.",
                    "fleet_update": "Focus on discussing fleet tracking updates, live vehicle monitoring, and fleet management.",
                    "promo_blast": "Focus on our special promotional offers for GPS tracking and fuel monitoring systems."
                }
                template_prompt = DEFAULT_TEMPLATE_PROMPTS.get(
                    template_name, f"Focus strictly on answering queries about {template_name}.")

            template_context = (
                f"\n\nBROADCAST TEMPLATE CONTEXT:\n"
                f"- The customer previously received our WhatsApp broadcast template: '{template_name}'.\n"
                f"- Template Instructions: {template_prompt}\n"
                f"- INTENT-AWARE ROUTING RULE:\n"
                f"  1. If the customer's message is asking about this broadcast, mentions the offer/device, clicked a template button, or asks questions like 'tell me more', 'price', 'details', 'interested', or 'how does it work?':\n"
                f"     -> Prioritize and answer in full alignment with the template '{template_name}'.\n"
                f"  2. If the customer's message is asking about a DIFFERENT topic (such as tracking their vehicle, technical support, device offline, wiring, fuel theft issue, account login, or asking for another product):\n"
                f"     -> Directly address their specific request! DO NOT force or hijack the conversation with '{template_name}'.\n"
            )
            system_prompt += template_context

        # Inject known customer lead profile so the bot doesn't re-ask captured details
        try:
            from bot.lead_service import format_customer_lead_context
            lead_context = format_customer_lead_context(customer)
            if lead_context:
                system_prompt += lead_context
        except Exception as lead_err:
            print(f"[WARNING] Lead context injection skipped: {lead_err}")

        # Inject RAG knowledge snippets from PDF catalogs, FAQs, and KnowledgeDocuments
        try:
            from bot.knowledge_service import format_knowledge_context
            rag_context = format_knowledge_context(new_user_message, top_k=3, max_chars=1800)
            if rag_context:
                system_prompt += rag_context
        except Exception as rag_err:
            print(f"[WARNING] Knowledge retrieval skipped: {rag_err}")

        # Fetch history. To ensure stable sorting, we order by '-id' (newest
        # first).
        messages_payload = [{"role": "system", "content": system_prompt}]

        history = ChatMessage.objects.filter(
            phone_number=user_phone).order_by('-id')[:10]
        history_list = list(reversed(history))

        def _trim_history(text, max_len=350):
            if not text:
                return ""
            if len(text) > max_len:
                return text[:max_len] + "..."
            return text

        # To prevent user message duplication, check if the latest message in
        # history is the same user query
        if history_list and history_list[-1].role == 'user' and history_list[-1].content == new_user_message:
            # It's already in history; append trimmed history entries
            for msg in history_list:
                messages_payload.append(
                    {"role": msg.role, "content": _trim_history(msg.content)})
        else:
            # Not in history (or history is empty/different); append history,
            # then append the new message
            for msg in history_list:
                messages_payload.append(
                    {"role": msg.role, "content": _trim_history(msg.content)})
            messages_payload.append(
                {"role": "user", "content": new_user_message})

        # Define and inject language reminder to prevent drift in LLM
        # generation
        if has_telugu_script:
            language_reminder = "[REMINDER: Respond STRICTLY in Telugu script characters (తెలుగు లిపి). Do NOT use English/Latin alphabet characters. Ignore history language.]"
        elif has_tamil_script:
            language_reminder = "[REMINDER: Respond STRICTLY in Tamil script characters (தமிழ்). Do NOT use Telugu or English paragraphs. Ignore history language.]"
        elif has_tenglish_roots:
            language_reminder = "[REMINDER: Respond STRICTLY in Tenglish (Telugu using ONLY English/Latin alphabet characters). Do NOT use Telugu script characters (తెలుగు లిపి) under any circumstances. Ignore history language.]"
        elif has_tanglish_roots:
            language_reminder = "[REMINDER: Respond STRICTLY in natural, polite Tanglish (Tamil using ONLY English/Latin alphabet characters). Do NOT use Tamil script characters (தமிழ்) or Tenglish. Ignore history language.]"
        elif has_hinglish_roots:
            language_reminder = "[REMINDER: Respond STRICTLY in natural, polite Hinglish (Hindi using English/Latin alphabet characters), short and human-like. Ignore history language.]"
        else:
            language_reminder = "[REMINDER: Respond STRICTLY in English. Do NOT use Telugu script or Tenglish. Ignore history language.]"

        for msg in reversed(messages_payload):
            if msg["role"] == "user":
                msg["content"] = f"{msg['content']}\n\n{language_reminder}"
                break

        ai_client = Groq(api_key=os.getenv("GROQ_API_KEY"))

        # Calculate estimated total prompt length
        total_chars = sum(len(m["content"]) for m in messages_payload)
        # Prioritize high-capacity and fast active Groq models
        if total_chars > 7500:
            models_to_try = [
                "openai/gpt-oss-120b",
                "openai/gpt-oss-20b",
                "qwen/qwen3.8-27b",
                "qwen/qwen3.6-27b"
            ]
        else:
            models_to_try = [
                "openai/gpt-oss-20b",
                "openai/gpt-oss-120b",
                "qwen/qwen3.8-27b",
                "qwen/qwen3.6-27b"
            ]

        from bot.tools_service import run_chat_with_tools
        completion = run_chat_with_tools(
            ai_client=ai_client,
            models_to_try=models_to_try,
            messages_payload=messages_payload,
            user_phone=user_phone,
            temperature=0.1,
        )

        if not completion:
            raise Exception("All Groq models failed or rate limited.")

        ai_reply = _format_for_whatsapp(completion.choices[0].message.content)

        # Count how many times the assistant has asked for the name
        name_request_count = ChatMessage.objects.filter(
            phone_number=user_phone,
            role='assistant'
        ).filter(
            Q(content__icontains="your name") | Q(
                content__icontains="మీ పేరు తెలుసుకోవచ్చా")
        ).count()

        is_new_contact = (
            not customer or
            not customer.owner_name or
            customer.owner_name.strip().lower() in [
                "new fleet contact", "new fleet contact."]
        )
        is_support_issue = any(
            kw in test_text_lower for kw in [
                "offline", "unreachable", "ravatledu", "rataledu", "kanipinchatledu",
                "karab", "kharab", "not working", "kaam nahi", "fuse", "wire",
                "fuel", "sensor", "login", "password", "recharge", "issue", "problem",
                "km", "kilometre", "kilometer", "odometer", "agala", "mattuku", "location"
            ]
        )
        if is_new_contact and name_request_count < 2 and not is_support_issue:
            if has_telugu_script:
                name_suffix = "\n\nదయచేసి మీ పేరు తెలుసుకోవచ్చా?"
            else:
                name_suffix = "\n\nMay I know your name, please?"
            ai_reply = f"{ai_reply}{name_suffix}"

        return ai_reply

    except Exception as e:
        print(f"[ERROR] Error inside AI loop execution: {e}")
        return "Thank you for reaching out to Fuel Tracks Technologies Private Limited. How can we help you?"


def send_whatsapp_message(to_phone, text_content, buttons=None, document_url=None,
                          document_filename=None, image_url=None, location_data=None, list_data=None,
                          contact_data=None, phone_number_id=None, media_id=None, media_type="document"):
    """Dispatches payload structures cleanly to Meta Graph Servers."""
    if text_content:
        text_content = _format_for_whatsapp(text_content)
    to_phone = str(to_phone).replace("+", "")
    active_phone_number_id = phone_number_id or _phone_number_id_ctx.get() or PHONE_NUMBER_ID
    url = f"https://graph.facebook.com/v19.0/{active_phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json"
    }

    if contact_data and isinstance(contact_data, dict):
        # ✅ FIX 9: Strip all non-digit chars for wa_id to safely handle any phone format
        raw_phone = contact_data.get("phone_number", "")
        wa_id = ''.join(filter(str.isdigit, raw_phone))
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "contacts",
            "contacts": [
                {
                    "name": {
                        "first_name": contact_data.get("first_name", ""),
                        "last_name": contact_data.get("last_name", ""),
                        "formatted_name": contact_data.get("formatted_name", "")
                    },
                    "org": {"company": contact_data.get("company", "")},
                    "phones": [{"phone": raw_phone, "type": "WORK", "wa_id": wa_id}]
                }
            ]
        }
    elif list_data and isinstance(list_data, dict):
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": text_content},
                "action": {
                    "button": list_data.get("button_text", "View Menu"),
                    "sections": list_data.get("sections", [])
                }
            }
        }
    elif location_data and isinstance(location_data, dict):
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "location",
            "location": {
                "latitude": location_data.get("latitude"),
                "longitude": location_data.get("longitude"),
                "name": location_data.get("name", "Fuel Tracks Office"),
                "address": location_data.get("address", "Office Location")
            }
        }
    elif media_id:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": media_type,
            media_type: {
                "id": media_id
            }
        }
        if document_filename and media_type == "document":
            payload["document"]["filename"] = document_filename
        if text_content and media_type != "audio":
            payload[media_type]["caption"] = text_content
    elif image_url:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "image",
            "image": {
                "link": image_url,
            }
        }
        if text_content:
            payload["image"]["caption"] = text_content
    elif document_url:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "document",
            "document": {
                "link": document_url,
                "filename": document_filename if document_filename else "Fuel_Tracks_Catalog.pdf",
                "caption": text_content
            }
        }
    elif buttons and isinstance(buttons, list):
        buttons = buttons[:3]
        button_actions = [
            {"type": "reply", "reply": {"id": f"btn_id_{i}", "title": btn}}
            for i, btn in enumerate(buttons)
        ]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": text_content},
                "action": {"buttons": button_actions}
            }
        }
    else:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "text",
            "text": {"body": text_content}
        }

    try:
        res = requests.post(url, json=payload, headers=headers, timeout=12)
        print(f"Meta Graph Server Response Status: {res.status_code}")
        if res.status_code in [200, 201]:
            resp_data = res.json()
            messages = resp_data.get("messages", [])
            if messages:
                return messages[0].get("id")
        else:
            print(f"[ERROR] Meta API response for {to_phone}: Status {res.status_code} - {res.text}")
    except Exception as e:
        print(f"Failed to post outgoing message via Meta API: {e}")
    return None


def notify_agents(agent_alert):
    """
    Sends WhatsApp notification alert to all configured agent phone numbers.
    Returns True if at least one notification was sent successfully.
    """
    sent_any = False
    for phone in AGENT_NOTIFY_PHONES:
        try:
            print(f"[AGENT_NOTIFY] Dispatching alert to agent {phone}...")
            msg_id = send_whatsapp_message(phone, agent_alert)
            if msg_id:
                print(f"[AGENT_NOTIFY] Alert successfully sent to {phone} (Message ID: {msg_id})")
                sent_any = True
            else:
                print(f"[AGENT_NOTIFY] Notice: Message to {phone} did not return a message ID. Check Meta Graph response above.")
        except Exception as e:
            print(
                f"[ERROR] Failed to send WhatsApp notification to agent ({phone}): {e}")
    return sent_any


def find_recent_broadcast_template(user_phone):
    """
    Looks up the most recent broadcast template sent to the user within the last 24 hours.
    First checks BroadcastRecipient, then falls back to ChatMessage history.
    """
    from django.utils import timezone
    from datetime import timedelta
    from django.db.models import Q
    twenty_four_hours_ago = timezone.now() - timedelta(hours=24)

    # 1. Check BroadcastRecipient for a recent broadcast task
    try:
        rec = BroadcastRecipient.objects.filter(
            Q(sent_at__gte=twenty_four_hours_ago) | Q(updated_at__gte=twenty_four_hours_ago) | Q(sent_at__isnull=True),
            phone_number=user_phone
        ).order_by('-id').first()
        if rec and rec.task and rec.task.template_name:
            return rec.task.template_name
    except Exception:
        pass

    # 2. Check ChatMessage history for system sent broadcast marker
    try:
        recent_broadcast_msg = ChatMessage.objects.filter(
            phone_number=user_phone,
            role='assistant',
            content__startswith="[System Sent Broadcast:",
            timestamp__gte=twenty_four_hours_ago
        ).order_by('-timestamp').first()

        if recent_broadcast_msg:
            content = recent_broadcast_msg.content
            if " - " in content:
                parts = content.replace(
                    "[System Sent Broadcast:", "").replace(
                    "]", "").strip().split(" - ")
                if parts:
                    return parts[0].strip()
            else:
                return content.replace(
                    "[System Sent Broadcast:", "").replace(
                    "]", "").strip().split("\n")[0].strip()
    except Exception:
        pass

    return None


def notify_agent_of_incoming_message(
        customer, user_phone, user_text, suppress_alert=False, is_button_reply=False):
    """
    Sends a WhatsApp notification to the agent when a customer messages the bot or replies to a template,
    and logs the notification event in AgentNotificationLog.
    """
    from django.conf import settings
    if getattr(settings, 'DISABLE_INCOMING_NOTIFICATIONS', False):
        return

    if is_agent_phone(user_phone):
        suppress_alert = True

    # Check if the customer recently received a broadcast template (within 24h)
    template_name = find_recent_broadcast_template(user_phone)
    is_template_reply = is_button_reply or (template_name is not None)

    if is_template_reply:
        agent_alert = (
            f"📥 Template Reply Alert!\n"
            f"Customer: {customer.owner_name if customer else 'Unknown'}\n"
            f"Phone: {user_phone}\n"
            f"Truck: {
                customer.truck_number if (
                    customer and customer.truck_number) else 'Not provided'}\n"
            f"Template: {template_name or 'N/A'}\n"
            f"User Reply: '{user_text}'"
        )
    else:
        agent_alert = (
            f"💬 Customer Message Alert!\n"
            f"Customer: {customer.owner_name if customer else 'Unknown'}\n"
            f"Phone: {user_phone}\n"
            f"Truck: {
                customer.truck_number if (
                    customer and customer.truck_number) else 'Not provided'}\n"
            f"User Msg: '{user_text}'"
        )

    notification_sent = False
    if not suppress_alert:
        notification_sent = notify_agents(agent_alert)

    try:
        safe_template_name = template_name[:95] if template_name else None
        AgentNotificationLog.objects.create(
            customer=customer,
            phone_number=user_phone,
            message_content=user_text,
            is_template_reply=is_template_reply,
            template_name=safe_template_name,
            notification_sent=notification_sent
        )
    except Exception as e:
        print(f"[ERROR] Failed to create AgentNotificationLog entry: {e}")



def check_and_notify_agent(customer, user_phone, user_text, bot_reply):
    """
    Checks if the user text or the bot reply indicates that the agent (Karunakar Reddy)
    needs to be notified or contact is requested, and sends the notification if so.
    """
    # Exclude notifications when the message is sent to/by an agent phone itself
    if is_agent_phone(user_phone):
        return

    # Prevent duplicate notifications for the same message content using cache
    cache_key = f"notified_agent_{user_phone}_{hash(user_text)}"
    if cache.get(cache_key):
        return

    user_text_lower = user_text.lower()
    bot_reply_lower = bot_reply.lower() if bot_reply else ""

    # Keywords/phrases in bot reply that imply escalation or notification
    bot_escalation_keywords = [
        "notified", "escalated", "will call", "will contact", "call you", "contact you",
        "reach out", "connect you", "representative", "expert", "reddy garu", "కరుణాకర్ రెడ్డి",
        "సంప్రదిస్తారు", "కాల్ చేస్తారు"
    ]

    should_notify = False
    reason = "User query related to escalation, contact, or official documentation."

    # Check user text keywords
    if any(kw in user_text_lower for kw in USER_ESCALATION_KEYWORDS):
        should_notify = True
    # Check if bot reply indicates escalation
    elif any(kw in bot_reply_lower for kw in bot_escalation_keywords):
        should_notify = True
        reason = "AI response indicated escalation/contact will occur."

    if should_notify:
        agent_alert = (
            f"🚨 Lead & Document Escalation Alert!\n"
            f"Customer: {customer.owner_name if customer else 'Unknown'}\n"
            f"Phone: {user_phone}\n"
            f"Truck: {
                customer.truck_number if (
                    customer and customer.truck_number) else 'Not provided'}\n"
            f"User Msg: '{user_text}'\n"
            f"Bot Reply: '{bot_reply[:150]}...'\n"
            f"Reason: {reason}"
        )
        notify_agents(agent_alert)
        # cache for 10 minutes to avoid duplicates
        cache.set(cache_key, True, timeout=600)


def process_visual_media_background(user_phone, media_type, media_url, caption, domain_url, customer_name):
    """
    Asynchronously processes customer hardware photos and videos in a daemon background thread.
    Prevents Meta webhook 3-second timeouts, eliminates duplicate message retries, and maintains server health.
    """
    try:
        from bot.hardware_service import diagnose_hardware_image, diagnose_hardware_video, cleanup_old_media
        # Periodic rolling storage cleanup (keeps disk clean on Render)
        cleanup_old_media(max_age_days=7)

        if media_type == "video":
            diagnosis_reply = diagnose_hardware_video(media_url, user_caption=caption)
        else:
            diagnosis_reply = _format_for_whatsapp(diagnose_hardware_image(media_url, user_caption=caption))

        resp_msg_id = send_whatsapp_message(user_phone, diagnosis_reply)
        ChatMessage.objects.create(
            phone_number=user_phone,
            role='assistant',
            content=diagnosis_reply,
            message_id=resp_msg_id
        )

        agent_alert = (
            f"📸 *Hardware Visual Diagnostic Alert ({media_type.upper()})!*\n"
            f"👤 Customer: {customer_name or 'Customer'} ({user_phone})\n"
            f"📎 Media URL: {domain_url}{media_url}\n\n"
            f"💡 *Diagnosis Summary:*\n{diagnosis_reply[:350]}"
        )
        notify_agents(agent_alert)
    except Exception as bg_err:
        print(f"[BACKGROUND DIAGNOSTIC ERROR] {bg_err}")


@csrf_exempt
def whatsapp_webhook(request):
    """Processes verification GET queries and messaging POST actions from Meta."""
    if request.method == "GET":
        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge")

        if mode == "subscribe" and VERIFY_TOKEN and token == VERIFY_TOKEN:
            return HttpResponse(challenge, content_type="text/plain")
        return HttpResponse("Verification Token Mismatch", status=403)

    if request.method == "POST":
        app_secret = os.getenv("WHATSAPP_APP_SECRET")
        if app_secret:
            signature = request.headers.get("X-Hub-Signature-256")
            if not signature:
                print("[WARNING] Webhook security warning: Missing signature header.")
                return HttpResponse("Missing signature", status=401)
            expected_sig = hmac.new(
                app_secret.encode('utf-8'),
                request.body,
                hashlib.sha256
            ).hexdigest()
            actual_sig = signature.split("=")[-1]
            if not hmac.compare_digest(actual_sig, expected_sig):
                print("[WARNING] Webhook security warning: Signature mismatch.")
                return HttpResponse("Signature mismatch", status=401)

        try:
            data = json.loads(request.body.decode('utf-8'))
        except Exception as e:
            print(f"[ERROR] Invalid JSON webhook payload: {e}")
            return JsonResponse({"status": "error"}, status=400)

        domain_url = request.scheme + "://" + request.get_host()
        from django.conf import settings as django_settings
        if getattr(django_settings, "WEBHOOK_ASYNC", False):
            from bot.async_queue import submit_webhook_task
            submit_webhook_task(_handle_whatsapp_post_sync, data, domain_url)
            return JsonResponse({"status": "success"})

        return _handle_whatsapp_post_sync(data, domain_url)

    return HttpResponse("Method not allowed", status=405)


def _normalize_lead_phone(raw_phone):
    """Normalize a phone number from a Facebook Lead Form to WhatsApp format."""
    if not raw_phone:
        return ""
    digits = "".join(ch for ch in str(raw_phone) if ch.isdigit())
    if len(digits) == 10:
        return "91" + digits
    return digits


def _handle_page_leadgen_event(data, domain_url):
    """Handle incoming Meta Page 'leadgen' webhook events from Facebook Lead Form ads."""
    access_token = (
        os.getenv("META_PAGE_ACCESS_TOKEN", "").strip()
        or os.getenv("WHATSAPP_TOKEN", "").strip()
    )
    processed = 0

    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") != "leadgen":
                continue

            value = change.get("value", {}) or {}
            leadgen_id = value.get("leadgen_id")
            if not leadgen_id:
                continue

            ad_id = value.get("ad_id")
            form_id = value.get("form_id")
            print(f"[LEADGEN] Received Facebook Lead Form submission: leadgen_id={leadgen_id}, ad_id={ad_id}, form_id={form_id}")

            lead_fields = {}
            ad_name = ""
            campaign_name = ""

            if access_token:
                try:
                    import requests as _req
                    graph_url = f"https://graph.facebook.com/v21.0/{leadgen_id}"
                    resp = _req.get(
                        graph_url,
                        params={
                            "fields": "field_data,ad_id,ad_name,campaign_name,form_id,created_time",
                            "access_token": access_token,
                        },
                        timeout=15,
                    )
                    if resp.status_code == 200:
                        lead_data = resp.json()
                        ad_id = ad_id or lead_data.get("ad_id")
                        ad_name = lead_data.get("ad_name") or ""
                        campaign_name = lead_data.get("campaign_name") or ""
                        for item in lead_data.get("field_data", []):
                            name = (item.get("name") or "").strip().lower()
                            values = item.get("values") or []
                            if name and values:
                                lead_fields[name] = str(values[0]).strip()
                    else:
                        print(f"[LEADGEN] Graph API error {resp.status_code} for lead {leadgen_id}: {resp.text[:200]}")
                except Exception as fetch_err:
                    print(f"[LEADGEN] Failed to fetch lead {leadgen_id}: {fetch_err}")
            else:
                print("[LEADGEN] META_PAGE_ACCESS_TOKEN / WHATSAPP_TOKEN not set; cannot fetch lead details.")

            raw_phone = (
                lead_fields.get("phone_number")
                or lead_fields.get("phone")
                or lead_fields.get("whatsapp_number")
                or lead_fields.get("mobile")
                or ""
            )
            user_phone = _normalize_lead_phone(raw_phone)
            if not user_phone:
                print(f"[LEADGEN] No phone number found for leadgen_id={leadgen_id}; skipping WhatsApp send.")
                continue

            full_name = (
                lead_fields.get("full_name")
                or " ".join(
                    part for part in [lead_fields.get("first_name", ""), lead_fields.get("last_name", "")] if part
                ).strip()
                or "New Fleet Contact"
            )
            state = lead_fields.get("state") or lead_fields.get("city") or ""

            matched_campaign = None
            if ad_id:
                matched_campaign = AdCampaign.objects.filter(ad_id=str(ad_id), is_active=True).first()
            if not matched_campaign and (campaign_name or ad_name):
                haystack = f"{campaign_name} {ad_name}".lower()
                for campaign in AdCampaign.objects.filter(is_active=True):
                    if campaign.headline_keywords:
                        keywords = [kw.strip().lower() for kw in campaign.headline_keywords.split(",") if kw.strip()]
                        if any(kw in haystack for kw in keywords):
                            matched_campaign = campaign
                            break

            customer, _ = FleetCustomer.objects.get_or_create(
                phone_number=user_phone,
                defaults={"owner_name": full_name, "referred_by": matched_campaign},
            )
            updated_fields = []
            if full_name and full_name != "New Fleet Contact" and customer.owner_name in ("", "New Fleet Contact", None):
                customer.owner_name = full_name
                updated_fields.append("owner_name")
            if matched_campaign and not customer.referred_by:
                customer.referred_by = matched_campaign
                updated_fields.append("referred_by")
            if state and hasattr(customer, "state") and not customer.state:
                customer.state = state
                updated_fields.append("state")
            if updated_fields:
                customer.save(update_fields=updated_fields)

            if matched_campaign and matched_campaign.welcome_message:
                welcome_reply = matched_campaign.welcome_message
            else:
                greeting_name = full_name if full_name != "New Fleet Contact" else "there"
                welcome_reply = (
                    f"Hello {greeting_name}! Thanks for submitting your details on our Facebook Ad. "
                    "I'm the FuelTracks AI assistant. How can I help you with GPS trackers, fuel sensors, "
                    "or fleet monitoring today?"
                )

            msg_id = send_whatsapp_message(user_phone, welcome_reply)
            ChatMessage.objects.create(
                phone_number=user_phone,
                role="assistant",
                content=welcome_reply,
                message_id=msg_id,
            )
            try:
                notify_agent_of_incoming_message(
                    customer,
                    user_phone,
                    f"[Facebook Lead Form] {full_name} ({campaign_name or ad_name or ad_id or 'Lead Ad'})",
                )
            except Exception as notify_err:
                print(f"[LEADGEN] Agent notification skipped: {notify_err}")

            processed += 1

    return JsonResponse({"status": "success", "leadgen_processed": processed})


def _handle_whatsapp_post_sync(data, domain_url):
    """Executes the validated WhatsApp webhook payload."""
    if True:
        try:
            if data.get("object") == "page":
                return _handle_page_leadgen_event(data, domain_url)

            if "object" in data and data["object"] == "whatsapp_business_account":
                entry = data.get("entry", [{}])[0]
                changes = entry.get("changes", [{}])[0]
                value = changes.get("value", {})

                # Dynamically determine the recipient's phone number ID to
                # reply from it
                metadata = value.get("metadata", {})
                recipient_phone_number_id = metadata.get("phone_number_id")
                if recipient_phone_number_id:
                    _phone_number_id_ctx.set(recipient_phone_number_id)

                if "calls" in value:
                    voice_agent_url = os.getenv("VOICE_AGENT_WEBHOOK_URL", "").strip()
                    if voice_agent_url:
                        def _forward_call_webhook(target_url, payload):
                            try:
                                import requests as _req
                                _req.post(target_url, json=payload, timeout=10)
                            except Exception as fwd_err:
                                print(f"[ERROR] Failed to forward call webhook: {fwd_err}")

                        from bot.async_queue import submit_webhook_task
                        submit_webhook_task(_forward_call_webhook, voice_agent_url, data)
                    else:
                        print("[INFO] Received Meta 'calls' webhook, but VOICE_AGENT_WEBHOOK_URL is not set.")
                    return JsonResponse({"status": "success"})

                if "statuses" in value:
                    for status_obj in value["statuses"]:
                        msg_id = status_obj.get("id")
                        status_text = status_obj.get("status")
                        if msg_id and status_text:
                            ChatMessage.objects.filter(
                                message_id=msg_id).update(
                                status=status_text)
                            rec_qs = BroadcastRecipient.objects.filter(wamid=msg_id)
                            if rec_qs.exists():
                                rec_qs.update(status=status_text)
                            task_ids = list(rec_qs.values_list('task_id', flat=True).distinct())
                            for t_id in task_ids:
                                del_count = BroadcastRecipient.objects.filter(task_id=t_id, status='delivered').count()
                                rd_count = BroadcastRecipient.objects.filter(task_id=t_id, status='read').count()
                                BroadcastTask.objects.filter(id=t_id).update(
                                    delivered_count=del_count,
                                    read_count=rd_count,
                                    updated_at=timezone.now()
                                )
                    return JsonResponse({"status": "success"})

                if "messages" in value:
                    message_obj = value["messages"][0]
                    user_phone = str(message_obj["from"])

                    # Sanitize user_phone to always be formatted as 91...
                    clean_phone = ''.join(filter(str.isdigit, user_phone))
                    if len(clean_phone) == 10:
                        user_phone = '91' + clean_phone
                    elif len(clean_phone) == 11 and clean_phone.startswith('0'):
                        user_phone = '91' + clean_phone[1:]
                    else:
                        user_phone = clean_phone

                    # Deduplicate Meta webhook replays using Database (persists
                    # across container restarts/processes)
                    message_id = message_obj.get("id", "")
                    if message_id:
                        if ProcessedMessage.objects.filter(
                                message_id=message_id).exists():
                            print(
                                f"[WARNING] Duplicate message_id {message_id} found in DB — skipping.")
                            return JsonResponse({"status": "success"})
                        try:
                            ProcessedMessage.objects.create(
                                message_id=message_id)
                        except Exception:
                            print(
                                f"[WARNING] Duplicate message_id {message_id} save failed — skipping.")
                            return JsonResponse({"status": "success"})

                        # Set in cache as a fast-lookup fallback
                        cache_key = f"wa_msg_id_{message_id}"
                        cache.set(cache_key, True, timeout=86400)

                    media_url = None
                    if message_obj.get("type") in [
                            "text", "interactive", "button"]:
                        if message_obj.get("type") == "text":
                            user_text = message_obj["text"].get("body", "")
                        elif message_obj.get("type") == "button":
                            user_text = message_obj.get(
                                "button", {}).get("text", "")
                            if not user_text and message_obj.get(
                                    "button", {}).get("payload"):
                                user_text = message_obj.get(
                                    "button", {}).get("payload", "")
                        else:
                            interactive_type = message_obj["interactive"].get(
                                "type", "")
                            if interactive_type == "button_reply":
                                user_text = message_obj["interactive"]["button_reply"].get(
                                    "title", "")
                            elif interactive_type == "list_reply":
                                user_text = message_obj["interactive"]["list_reply"].get(
                                    "title", "")
                            else:
                                user_text = ""
                    elif message_obj.get("type") in ["audio", "image", "video", "document"]:
                        media_type = message_obj.get("type")
                        from bot.utils import download_media_from_meta
                        media_url = download_media_from_meta(message_obj, message_id=message_id)
                        caption = message_obj.get(media_type, {}).get("caption", "").strip() if isinstance(message_obj.get(media_type), dict) else ""
                        if media_type == "audio" and media_url:
                            from bot.hardware_service import transcribe_voice_note
                            transcribed_speech = transcribe_voice_note(media_url)
                            if transcribed_speech:
                                user_text = transcribed_speech
                            else:
                                user_text = f"[Audio Message Received]\n{media_url}"
                        elif media_url:
                            if caption:
                                user_text = f"[{media_type.capitalize()} Message Received]\n{media_url}\nCaption: {caption}"
                            else:
                                user_text = f"[{media_type.capitalize()} Message Received]\n{media_url}"
                        else:
                            user_text = f"[{media_type.capitalize()} Message Received]"
                    else:
                        user_text = ""

                    if not user_text.strip():
                        return JsonResponse({"status": "success"})

                    # Initialize or fetch customer identity early so all messages appear in Live Chat
                    customer, created = FleetCustomer.objects.get_or_create(
                        phone_number=user_phone,
                        defaults={
                            "owner_name": "New Fleet Contact",
                            "is_active": True}
                    )

                    # Save incoming user message to ChatMessage early so it is guaranteed
                    # to appear in Live Chat history regardless of downstream logic/branching
                    user_msg_obj, msg_created = ChatMessage.objects.get_or_create(
                        phone_number=user_phone,
                        role='user',
                        content=user_text,
                        message_id=message_id
                    )

                    # --- Opt-Out / Opt-In Keyword Listener for Meta Compliance ---
                    user_text_upper = user_text.strip().upper()
                    if user_text_upper in ["STOP", "UNSUBSCRIBE", "CANCEL", "OPT OUT", "OPTOUT", "VADDHU"]:
                        FleetCustomer.objects.filter(phone_number=user_phone).update(is_active=False)
                        BroadcastRecipient.objects.filter(phone_number=user_phone, status='pending').update(status='opt_out')
                        send_whatsapp_message(
                            user_phone,
                            "You have been unsubscribed from Fuel Tracks WhatsApp broadcasts. Reply START to subscribe again."
                        )
                        return JsonResponse({"status": "success"})
                    elif user_text_upper in ["START", "SUBSCRIBE", "RESTART"]:
                        FleetCustomer.objects.filter(phone_number=user_phone).update(
                            is_active=True,
                            is_bot_paused=False,
                            bot_paused_at=None
                        )
                        send_whatsapp_message(
                            user_phone,
                            "Welcome back! Your Fuel Tracks updates are active again. How can we help you today?"
                        )
                        return JsonResponse({"status": "success"})

                    print(
                        f"[INCOMING] Received text/action: '{user_text}' from {user_phone}")
                    clean_text = user_text.strip().lower()

                    # --- FuelTracks Credentials Quick Reply Interceptor ---
                    _cred_triggers = (
                        "get my account details", "account details", "credentials",
                        "user id", "userid", "username", "password marandh",
                        "password marchi", "forgot password", "send password",
                        "login details", "app login", "login aagala", "login avvatledu",
                        "யூசர் நேம்", "பாஸ்வேர்ட்", "லாகின்",
                    )
                    if any(t in clean_text for t in _cred_triggers):
                        fueltracks_api = os.getenv("FUELTRACKS_API_URL", "https://api.fueltracks.in")
                        bot_secret = os.getenv("WHATSAPP_APP_SECRET", "")
                        try:
                            import requests
                            resp = requests.get(
                                f"{fueltracks_api}/api/auth/customer-credentials",
                                params={"phone": user_phone},
                                headers={"x-bot-secret": bot_secret},
                                timeout=6
                            )
                            if resp.status_code == 200:
                                res_json = resp.json()
                                accounts = res_json.get("accounts") or []
                                if not accounts and res_json.get("data"):
                                    accounts = [res_json["data"]]

                                cust_name = accounts[0].get("name") if accounts else "Customer"
                                creds_lines = []
                                for acc in accounts:
                                    u = acc.get("username") or acc.get("email") or "—"
                                    p = acc.get("password") or "(Active / Existing Password)"
                                    creds_lines.append(f"👤 *User ID:* {u}\n🔑 *Password:* {p}")

                                creds_block = "\n\n".join(creds_lines)
                                creds_msg = (
                                    f"Hello {cust_name},\n\n"
                                    f"Here are your FuelTracks login credentials:\n\n"
                                    f"{creds_block}\n\n"
                                    f"*Access FuelTracks:*\n"
                                    f"🌐 *Web Portal:* https://app.fueltracks.in\n"
                                    f"📱 *Android App:* https://play.google.com/store/apps/details?id=com.fueltracks.customer\n"
                                    f"🍏 *iOS App:* https://apps.apple.com/in/app/fueltracks-vehicle-tracking/id6814368846"
                                )
                                resp_msg_id = send_whatsapp_message(user_phone, creds_msg)
                                ChatMessage.objects.create(
                                    phone_number=user_phone,
                                    role='assistant',
                                    content=creds_msg,
                                    message_id=resp_msg_id
                                )
                                return JsonResponse({"status": "success"})
                            else:
                                print(f"[WARNING] FuelTracks credentials lookup returned {resp.status_code}: {resp.text}")
                                not_found_msg = (
                                    "We could not find an active FuelTracks account for this phone number yet. "
                                    "If your account was just created, please wait a moment or contact FuelTracks Support at +91 73374 33350."
                                )
                                resp_msg_id = send_whatsapp_message(user_phone, not_found_msg)
                                ChatMessage.objects.create(
                                    phone_number=user_phone,
                                    role='assistant',
                                    content=not_found_msg,
                                    message_id=resp_msg_id
                                )
                                return JsonResponse({"status": "success"})
                        except Exception as cred_err:
                            print(f"[ERROR] Failed to fetch FuelTracks credentials: {cred_err}")
                            err_msg = (
                                "We are unable to retrieve your account details at this moment. "
                                "Please contact FuelTracks Support at +91 73374 33350."
                            )
                            resp_msg_id = send_whatsapp_message(user_phone, err_msg)
                            ChatMessage.objects.create(
                                phone_number=user_phone,
                                role='assistant',
                                content=err_msg,
                                message_id=resp_msg_id
                            )
                            return JsonResponse({"status": "success"})

                    # --- On-Demand Vehicle Location & Tracking Interceptor ---
                    is_tracking_kw = (
                        clean_text.startswith("track") or
                        "live tracking" in clean_text or
                        "where is" in clean_text or
                        "vehicle location" in clean_text or
                        "location of" in clean_text or
                        "gadi kahan" in clean_text or
                        "gaadi ekkada" in clean_text or
                        "vandi enga" in clean_text or
                        "vandi status" in clean_text or
                        "truck status" in clean_text
                    )
                    import re
                    plate_match = re.search(r'\b[A-Z]{2}\s?[0-9]{1,2}\s?[A-Z]{0,3}\s?[0-9]{4}\b', user_text.upper())
                    if is_tracking_kw or plate_match:
                        from bot.hardware_service import get_vehicle_live_status
                        plate_candidate = plate_match.group(0) if plate_match else None
                        live_status = get_vehicle_live_status(user_phone, vehicle_query=plate_candidate)
                        if live_status:
                            resp_msg_id = send_whatsapp_message(user_phone, live_status)
                            ChatMessage.objects.create(
                                phone_number=user_phone,
                                role='assistant',
                                content=live_status,
                                message_id=resp_msg_id
                            )
                            return JsonResponse({"status": "success"})

                    # --- Hardware Device & Visual Inspection Quick Interceptor ---
                    if message_obj.get("type") in ["image", "video"] and media_url:
                        media_type = message_obj.get("type")
                        caption = message_obj.get(media_type, {}).get("caption", "") if isinstance(message_obj.get(media_type), dict) else ""
                        import threading
                        t = threading.Thread(
                            target=process_visual_media_background,
                            args=(user_phone, media_type, media_url, caption, domain_url, customer.owner_name),
                            daemon=True
                        )
                        t.start()
                        return JsonResponse({"status": "success"})

                    # Fallback for button reply text containing welcome message
                    # prefix (e.g. from copy-paste/forwarding)
                    lines = [
                        line.strip() for line in user_text.strip().split("\n") if line.strip()]
                    if lines:
                        last_line_clean = lines[-1].lower()
                        if last_line_clean in [
                                "products", "office location", "talk to an agent", "start", "stop"]:
                            clean_text = last_line_clean

                    # Determine if we should suppress the generic agent alert
                    # (because a more specific alert will be sent later in the flow)
                    is_talk_to_agent = clean_text == "talk to an agent"
                    is_contact_req = has_keyword_match(
                        clean_text, CONTACT_KEYWORDS)
                    is_escalation = any(
                        kw in clean_text for kw in USER_ESCALATION_KEYWORDS)
                    suppress_generic_alert = is_talk_to_agent or is_contact_req or is_escalation

                    is_button_reply = message_obj.get(
                        "type") in ["button", "interactive"]

                    # ALWAYS notify/log agent of customer message or template reply
                    notify_agent_of_incoming_message(
                        customer,
                        user_phone,
                        user_text,
                        suppress_alert=suppress_generic_alert,
                        is_button_reply=is_button_reply
                    )

                    # Opt-out compliance: if customer is inactive, ignore all
                    # unless "start"
                    if not created and not customer.is_active and clean_text != "start":
                        print(
                            f"[INACTIVE] Inactive customer {user_phone} ignored (except START).")
                        return JsonResponse({"status": "success"})

                    # Auto-unpause logic after 24 hours
                    if customer.is_bot_paused and customer.bot_paused_at:
                        from django.utils import timezone
                        from datetime import timedelta
                        if timezone.now() > customer.bot_paused_at + timedelta(hours=24):
                            customer.is_bot_paused = False
                            customer.bot_paused_at = None
                            customer.save()
                            print(f"[UNPAUSED] Auto-unpaused bot for {user_phone} after 24 hours.")

                    # Check for Meta Facebook Ad Referral payload
                    referral_data = message_obj.get("referral")
                    if referral_data:
                        ad_id = referral_data.get("source_id")
                        headline = referral_data.get("headline", "")
                        body = referral_data.get("body", "")
                        print(
                            f"[REFERRAL] Ad Referral detected: Ad ID={ad_id}, Headline='{headline}', Body='{body}'")

                        matched_campaign = None

                        # 1. Match by Ad ID
                        if ad_id:
                            matched_campaign = AdCampaign.objects.filter(
                                ad_id=ad_id, is_active=True).first()

                        # 2. Match by Headline Keywords
                        if not matched_campaign and (headline or body):
                            headline_lower = headline.lower() if headline else ""
                            body_lower = body.lower() if body else ""
                            for campaign in AdCampaign.objects.filter(
                                    is_active=True):
                                if campaign.headline_keywords:
                                    keywords = [
                                        kw.strip().lower() for kw in campaign.headline_keywords.split(",") if kw.strip()]
                                    if any(
                                            kw in headline_lower or kw in body_lower for kw in keywords):
                                        matched_campaign = campaign
                                        break

                        if matched_campaign:
                            print(
                                f"[REFERRAL] Matched customer {user_phone} to campaign '{
                                    matched_campaign.campaign_name}'")
                            customer.referred_by = matched_campaign
                            customer.save()

                            # Send custom welcome message or catalog file if
                            # configured
                            if matched_campaign.welcome_message or matched_campaign.catalog_file:
                                # Send and save custom welcome message
                                if matched_campaign.welcome_message:
                                    welcome_reply = matched_campaign.welcome_message
                                    msg_id = send_whatsapp_message(
                                        user_phone, welcome_reply)

                                    ChatMessage.objects.create(
                                        phone_number=user_phone,
                                        role='assistant',
                                        content=welcome_reply,
                                        message_id=msg_id)

                                # If a catalog file is associated, send it
                                # automatically
                                if matched_campaign.catalog_file:
                                    catalog_name = matched_campaign.catalog_file
                                    catalog_msg = CATALOG_METADATA.get(catalog_name, {}).get(
                                        "en", "Here is our product catalog:")
                                    msg_id = send_whatsapp_message(
                                        to_phone=user_phone,
                                        text_content=catalog_msg,
                                        document_url=f"{domain_url}/api/catalog/{catalog_name}",
                                        document_filename=catalog_name
                                    )
                                    ChatMessage.objects.create(
                                        phone_number=user_phone,
                                        role='assistant',
                                        content=f"{catalog_msg} (Sent {catalog_name})",
                                        message_id=msg_id
                                    )
                                return JsonResponse({"status": "success"})

                    # If human agent paused the bot, just log message and return
                    if customer.is_bot_paused:
                        print(
                            f"[PAUSED] Bot is paused for {user_phone}. Ignored automatic processing.")
                        return JsonResponse({"status": "success"})

                    # 🌟 INTERCEPTION: Native Map Pin Routing
                    location_triggers = [
                        "office location", "office map", "office address", "company address",
                        "head office", "branch location", "where is your office",
                        "ఆఫీస్ లొకేషన్", "ఆఫీస్ మ్యాప్", "చిరునామా", "location pamp"
                    ]
                    device_triggers = ["tracker", "ట్రాకర్", "vehicle", "moving", "ticket", "report",
                                       "gps", "జిపిఎస్", "device", "పరికరం"]
                    is_device_query = has_keyword_match(
                        clean_text, device_triggers)

                    # Determine if this message is a simple greeting
                    is_greeting = is_simple_greeting(clean_text)

                    # Determine if we should handle the name collection flow
                    asked_for_name = False
                    is_new_unreferred_contact = (
                        customer.owner_name == "New Fleet Contact" and
                        not customer.referred_by
                    )

                    has_history = ChatMessage.objects.filter(
                        phone_number=user_phone).exists()

                    if is_new_unreferred_contact:
                        history = ChatMessage.objects.filter(
                            phone_number=user_phone, role='assistant').order_by('-id')
                        if history.exists():
                            for msg in history[:2]:
                                if "May I know your name" in msg.content or "tell me your name" in msg.content:
                                    asked_for_name = True
                                    break

                    # Count how many times the assistant has asked for the name
                    name_request_count = ChatMessage.objects.filter(
                        phone_number=user_phone,
                        role='assistant'
                    ).filter(
                        Q(content__icontains="your name") | Q(
                            content__icontains="మీ పేరు తెలుసుకోవచ్చా")
                    ).count()

                    is_contact_request = (
                        has_keyword_match(clean_text, CONTACT_KEYWORDS) or
                        any(w in clean_text for w in ["సేల్స్", "sales", "సంప్రదించండి", "కరుణాకర్", "సపోర్ట్"])
                    )
                    handle_name_flow = (
                        is_new_unreferred_contact and
                        (asked_for_name or is_greeting) and
                        not is_contact_request and
                        name_request_count < 2
                    )

                    if clean_text == "stop":
                        customer.is_active = False
                        customer.save()
                        opt_out_reply = (
                            "You have unsubscribed from Fuel Tracks alerts. "
                            "Reply 'START' anytime to turn them back on."
                        )
                        msg_id = send_whatsapp_message(
                            user_phone, opt_out_reply)

                        ChatMessage.objects.create(
                            phone_number=user_phone,
                            role='assistant',
                            content=opt_out_reply,
                            message_id=msg_id)
                        return JsonResponse({"status": "success"})

                    elif clean_text == "start":
                        customer.is_active = True
                        customer.save()
                        opt_in_reply = (
                            "Welcome back! Tracking alerts have been turned back on for your number."
                        )
                        msg_id = send_whatsapp_message(
                            user_phone, opt_in_reply)

                        ChatMessage.objects.create(
                            phone_number=user_phone,
                            role='assistant',
                            content=opt_in_reply,
                            message_id=msg_id)
                        return JsonResponse({"status": "success"})

                    elif has_keyword_match(clean_text, location_triggers) and not is_device_query:
                        location_intro = "Locating the Fuel Tracks Technologies head office branch... 📍"
                        office_coordinates = {
                            "latitude": 17.3486,
                            "longitude": 78.5214,
                            "name": "Fuel Tracks Technologies Pvt Ltd",
                            "address": "Press Colony, Champapet, Hyderabad, Telangana 500079"
                        }
                        send_whatsapp_message(user_phone, location_intro)
                        ChatMessage.objects.create(
                            phone_number=user_phone,
                            role='assistant',
                            content=location_intro)
                        send_whatsapp_message(
                            to_phone=user_phone, text_content="",
                            location_data=office_coordinates
                        )
                        ChatMessage.objects.create(
                            phone_number=user_phone, role='assistant',
                            content=f"Dispatched map pin: {office_coordinates['address']}"
                        )
                        return JsonResponse({"status": "success"})

                    elif clean_text == "products":
                        catalog_text = "Here is our official Fuel Tracks Product Catalog Guide! 📄"
                        ChatMessage.objects.create(
                            phone_number=user_phone, role='assistant', content=catalog_text)
                        send_whatsapp_message(
                            user_phone, catalog_text,
                            document_url=f"{domain_url}/api/catalog/Fuel_Tracks_Catalog.pdf",
                            document_filename="Fuel_Tracks_Catalog.pdf"
                        )
                        return JsonResponse({"status": "success"})

                    elif clean_text == "talk to an agent":
                        agent_text = (
                            "Our Expert, Mr. Karunakar Reddy, has been notified of your request! 📞 "
                            "He will call or message you shortly.\n\n"
                            "Direct Contact Numbers:\n"
                            "👤 *Mr. Karunakar Reddy (Technical Sales):* +91 90006 66914\n"
                            "📞 *Support Team:* +91 73374 33350 | +91 73374 33351 | +91 73374 33356"
                        )
                        msg_id = send_whatsapp_message(user_phone, agent_text)

                        ChatMessage.objects.create(
                            phone_number=user_phone,
                            role='assistant',
                            content=agent_text,
                            message_id=msg_id)

                        # Notify the agent
                        agent_alert = (
                            f"🚨 New Lead Alert!\n"
                            f"Customer: {customer.owner_name}\n"
                            f"Phone: {user_phone}\n"
                            f"Truck: {
                                customer.truck_number or 'Not provided'}\n"
                            f"Requested: Talk to an Agent"
                        )
                        notify_agents(agent_alert)
                        return JsonResponse({"status": "success"})

                    elif is_contact_request:
                        # Customer clicked "Contact Sales" button or typed a
                        # sales/contact keyword — respond with direct contact info
                        # and language-aware message, then alert the agent.
                        has_telugu_script_contact = any(
                            '\u0c00' <= char <= '\u0c7f' for char in user_text)
                        has_tenglish_contact = any(
                            word in user_text.lower() for word in [
                                "garu", "meeru", "maa", "cheyandi", "cheyyandi",
                                "ayindi", "vastundi", "cheppandi", "matladali"])

                        cust_name = customer.owner_name if customer and customer.owner_name else ""
                        is_unknown = not cust_name or cust_name.strip().lower() in [
                            "new fleet contact", "new fleet contact."]
                        name_part_te = f"{cust_name} గారు, " if not is_unknown else ""
                        name_part_en = f"{cust_name} garu, " if not is_unknown else ""

                        if has_telugu_script_contact:
                            contact_reply = (
                                f"{name_part_te}మీరు మా సేల్స్ టీమ్‌ని సంప్రదించాలనుకున్నందుకు ధన్యవాదాలు! 🙏\n\n"
                                f"మా టెక్నికల్ సేల్స్ ఎక్స్‌పర్ట్ *మిస్టర్ కరుణాకర్ రెడ్డి* గారికి మీ అభ్యర్థన తెలియజేశాం. "
                                f"వారు త్వరలోనే మీకు కాల్ చేస్తారు. 📞\n\n"
                                f"మీరు నేరుగా సంప్రదించగల నంబర్లు:\n"
                                f"👤 *మిస్టర్ కరుణాకర్ రెడ్డి (టెక్నికల్ సేల్స్):* +91 90006 66914\n"
                                f"📞 *సపోర్ట్ టీమ్ నంబర్లు:* +91 73374 33350 | +91 73374 33351 | +91 73374 33356"
                            )
                        elif has_tenglish_contact:
                            contact_reply = (
                                f"{name_part_en}maa sales team ni contact cheyalani korinanduku dhanyavadalu! 🙏\n\n"
                                f"Maa Technical Sales Expert *Mr. Karunakar Reddy* garu ki meeru request chesaru. "
                                f"Varu twaralone meeru ki call chestaru. 📞\n\n"
                                f"Meeru direct ga contact cheyavacchu:\n"
                                f"👤 *Mr. Karunakar Reddy (Technical Sales):* +91 90006 66914\n"
                                f"📞 *Support Team Numbers:* +91 73374 33350 | +91 73374 33351 | +91 73374 33356"
                            )
                        else:
                            contact_reply = (
                                f"{name_part_en}Thank you for reaching out to our Sales Team! 🙏\n\n"
                                f"We have notified our Technical Sales Expert, *Mr. Karunakar Reddy*, "
                                f"of your request. He will call or message you shortly. 📞\n\n"
                                f"You can also contact us directly:\n"
                                f"👤 *Mr. Karunakar Reddy (Technical Sales):* +91 90006 66914\n"
                                f"📞 *Support Team Numbers:* +91 73374 33350 | +91 73374 33351 | +91 73374 33356"
                            )

                        msg_id = send_whatsapp_message(user_phone, contact_reply)
                        ChatMessage.objects.create(
                            phone_number=user_phone,
                            role='assistant',
                            content=contact_reply,
                            message_id=msg_id)

                        # Notify the agent immediately
                        agent_alert = (
                            f"🚨 Sales Contact Request!\n"
                            f"Customer: {customer.owner_name if customer else 'Unknown'}\n"
                            f"Phone: {user_phone}\n"
                            f"Truck: {customer.truck_number if customer and customer.truck_number else 'Not provided'}\n"
                            f"Button/Text: '{user_text}'"
                        )
                        notify_agents(agent_alert)
                        return JsonResponse({"status": "success"})

                    elif handle_name_flow:
                        if not asked_for_name:
                            professional_welcome = (
                                "Welcome to Fuel Tracks Technologies Private Limited!\n\n"
                                "We are India's trusted provider of high-end GPS Tracking Systems, "
                                "AIS 140 Certified Devices, and Smart Fuel Monitoring Solutions "
                                "designed to eliminate fuel theft and optimize fleet operations.\n\n"
                                "🌐 Website: www.fueltracks.in\n"
                                "📞 Support: +91 90006 66914, +91 73374 33350, +91 73374 33351, +91 73374 33356\n\n"
                                "How can we help your business today? Select an option below:"
                            )
                            ChatMessage.objects.create(
                                phone_number=user_phone, role='assistant', content=professional_welcome)
                            send_whatsapp_message(
                                user_phone, professional_welcome,
                                buttons=[
                                    "Office Location", "Products", "Talk to an Agent"]
                            )

                            name_request = "May I know your name, please?"
                            msg_id = send_whatsapp_message(
                                user_phone, name_request)

                            ChatMessage.objects.create(
                                phone_number=user_phone,
                                role='assistant',
                                content=name_request,
                                message_id=msg_id)
                            return JsonResponse({"status": "success"})
                        else:
                            name_reply = user_text.strip()
                            extracted_details = extract_customer_details_with_ai(
                                name_reply)
                            extracted_name = extracted_details.get("name")

                            if not extracted_name:
                                words = name_reply.split()
                                if len(words) <= 2 and all(w.isalpha()
                                                           for w in words):
                                    extracted_name = name_reply.title()

                            blocked_names = {
                                "karunakar reddy", "mr. karunakar reddy", "karunakar",
                                "fuel tracks", "fuel tracks technologies",
                                "new fleet contact", "sir/madam"
                            }

                            if extracted_name and extracted_name.lower() not in blocked_names:
                                customer.owner_name = extracted_name
                                customer.save()

                                # Send friendly confirmation
                                welcome_text = f"Thank you, {extracted_name} garu! How can I assist you with GPS tracking or fuel monitoring today?"
                                msg_id = send_whatsapp_message(
                                    user_phone, welcome_text)

                                ChatMessage.objects.create(
                                    phone_number=user_phone,
                                    role='assistant',
                                    content=welcome_text,
                                    message_id=msg_id)
                                return JsonResponse({"status": "success"})
                            else:
                                retry_request = "Could you please tell me your name so I know how to address you?"
                                msg_id = send_whatsapp_message(
                                    user_phone, retry_request)

                                ChatMessage.objects.create(
                                    phone_number=user_phone,
                                    role='assistant',
                                    content=retry_request,
                                    message_id=msg_id)
                                return JsonResponse({"status": "success"})

                    else:
                        # Defer Details Extraction: Only runs for queries going
                        # to the AI engine
                        needs_name = (
                            not customer.owner_name or
                            customer.owner_name.strip().lower() == "new fleet contact"
                        )
                        needs_truck = not customer.truck_number

                        if needs_name or needs_truck:
                            extracted_details = extract_customer_details_with_ai(
                                user_text)
                            blocked_names = {
                                "karunakar reddy", "mr. karunakar reddy", "karunakar",
                                "fuel tracks", "fuel tracks technologies",
                                "new fleet contact", "sir/madam"
                            }
                            updated = False
                            extracted_name = extracted_details.get("name")
                            if (needs_name and extracted_name and
                                    extracted_name.strip().lower() not in blocked_names):
                                customer.owner_name = extracted_name
                                updated = True
                            if needs_truck and extracted_details.get(
                                    "truck_number"):
                                customer.truck_number = extracted_details["truck_number"].upper(
                                )
                                updated = True
                            if updated:
                                customer.save()

                        # Auto-capture lead qualification fields and notify sales on hot leads
                        try:
                            from bot.lead_service import capture_lead_qualification, maybe_notify_hot_lead
                            capture_lead_qualification(customer, user_text)
                            maybe_notify_hot_lead(customer)
                        except Exception as lead_cap_err:
                            print(f"[WARNING] Lead qualification capture skipped: {lead_cap_err}")

                        # Smart auto-pause on explicit frustration/complaints or repeated identical support query
                        _frustration_kws = ("cheating", "worst service", "useless bot", "complaint", "frustrated")
                        _is_frustrated = any(fk in clean_text for fk in _frustration_kws)
                        _recent_user_texts = list(
                            ChatMessage.objects.filter(phone_number=user_phone, role='user')
                            .order_by('-id')
                            .values_list('content', flat=True)[:2]
                        )
                        _prev_same_support = (
                            len(clean_text) > 12
                            and len(_recent_user_texts) == 2
                            and (_recent_user_texts[1] or '').strip().lower() == clean_text
                        )
                        if _is_frustrated or _prev_same_support:
                            from django.utils import timezone as dj_tz
                            customer.is_bot_paused = True
                            customer.bot_paused_at = dj_tz.now()
                            customer.save(update_fields=['is_bot_paused', 'bot_paused_at'])
                            handoff_msg = (
                                "I understand your concern. I have paused automated replies and escalated this "
                                "directly to our senior support team (+91 73374 33350 / +91 90006 66914) to call you shortly."
                            )
                            msg_id = send_whatsapp_message(user_phone, handoff_msg)
                            ChatMessage.objects.create(
                                phone_number=user_phone,
                                role='assistant',
                                content=handoff_msg,
                                message_id=msg_id,
                            )
                            notify_agents(
                                f"🚨 *Auto-Paused Escalation*\nCustomer: {customer.owner_name or 'Customer'} (+{user_phone})\nMessage: {user_text[:200]}"
                            )
                            return JsonResponse({"status": "success"})

                        # Process message through AI engine
                        bot_reply = get_ai_response(
                            user_phone, user_text, customer)
                        if bot_reply is not None:
                            msg_id = send_whatsapp_message(
                                user_phone, bot_reply)
                            ChatMessage.objects.create(
                                phone_number=user_phone,
                                role='assistant',
                                content=bot_reply,
                                message_id=msg_id)
                            if message_obj.get("type") == "audio":
                                try:
                                    from bot.voice_service import send_voice_note_reply
                                    send_voice_note_reply(user_phone, bot_reply)
                                except Exception as voice_err:
                                    print(f"[WARNING] Voice note reply skipped: {voice_err}")
                            check_and_notify_agent(
                                customer, user_phone, user_text, bot_reply)

                            # Specific device catalog sending logic
                            has_telugu_script = any(
                                '\u0c00' <= char <= '\u0c7f' for char in clean_text)

                            # Fetch recent messages in chat history (newest
                            # first) to enable history-based catalog lookup
                            recent_chat_history = ChatMessage.objects.filter(
                                phone_number=user_phone).order_by('-id')[:10]
                            history_texts = [
                                msg.content for msg in recent_chat_history]

                            matched_pdf, _ = find_device_catalog_match(
                                clean_text, history_texts)

                            matched_img, img_label = find_device_image_match(clean_text)
                            explicit_pdf_request = any(
                                kw in clean_text for kw in ("pdf", "catalog", "catalogue", "brochure", "pampandi")
                            )

                            if matched_img and not explicit_pdf_request:
                                img_caption = f"*{img_label}*"
                                img_msg_id = send_whatsapp_message(
                                    to_phone=user_phone,
                                    text_content=img_caption,
                                    image_url=f"{domain_url}/api/device-image/{matched_img}",
                                )
                                ChatMessage.objects.create(
                                    phone_number=user_phone,
                                    role='assistant',
                                    content=f"{img_caption} (Sent image {matched_img})",
                                    message_id=img_msg_id
                                )
                            elif matched_pdf and matched_pdf in CATALOG_METADATA:
                                catalog_msg = CATALOG_METADATA[matched_pdf][
                                    "te"] if has_telugu_script else CATALOG_METADATA[matched_pdf]["en"]

                                msg_id = send_whatsapp_message(
                                    to_phone=user_phone,
                                    text_content=catalog_msg,
                                    document_url=f"{domain_url}/api/catalog/{matched_pdf}",
                                    document_filename=matched_pdf
                                )
                                ChatMessage.objects.create(
                                    phone_number=user_phone,
                                    role='assistant',
                                    content=f"{catalog_msg} (Sent {matched_pdf})",
                                    message_id=msg_id
                                )
        except Exception as e:
            print(f"Error inside primary webhook context loop: {e}")

    return JsonResponse({"status": "success"})


@staff_member_required
def export_customers_excel(request):
    """
    Exports all active/registered FleetCustomer records as an Excel-compatible CSV file.
    Includes UTF-8 BOM so Excel opens it with proper encoding for Indian names/characters.
    """
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="customers.csv"'

    # Write UTF-8 BOM first for Excel compatibility
    response.write('\ufeff')

    writer = csv.writer(response)
    # Header row
    writer.writerow(['Phone Number', 'Customer Name',
                    'Truck Number', 'Is Active', 'Date Created'])

    customers = FleetCustomer.objects.all().order_by('-created_at')
    for customer in customers:
        writer.writerow([
            f'="{customer.phone_number}"',
            customer.owner_name or '',
            customer.truck_number or '',
            'Yes' if customer.is_active else 'No',
            customer.created_at.strftime(
                '%Y-%m-%d %H:%M') if customer.created_at else ''
        ])

    return response


def serve_media(request, path):
    """
    Safely serve files from MEDIA_ROOT without 500 errors.
    If an incoming_media file was wiped by ephemeral disk (e.g. Render restart)
    and ?mid=<meta_media_id> is present, re-fetch it from Meta Graph API.
    """
    import mimetypes
    from pathlib import Path
    from django.conf import settings as dj_settings
    from django.http import FileResponse

    clean_rel = os.path.normpath(path).lstrip("\\/")
    if ".." in Path(clean_rel).parts:
        return HttpResponse("Invalid path", status=400)

    media_root = os.path.abspath(str(dj_settings.MEDIA_ROOT))
    full_path = os.path.abspath(os.path.join(media_root, clean_rel))
    if os.path.commonpath([media_root, full_path]) != media_root:
        return HttpResponse("Forbidden", status=403)

    if not os.path.isfile(full_path):
        media_id = request.GET.get("mid", "").strip()
        whatsapp_token = os.getenv("WHATSAPP_TOKEN")
        if media_id and media_id.isalnum() and whatsapp_token:
            try:
                from bot.http_client import get_http_session
                headers = {"Authorization": f"Bearer {whatsapp_token}"}
                meta_resp = get_http_session().get(
                    f"https://graph.facebook.com/v19.0/{media_id}",
                    headers=headers,
                    timeout=8,
                )
                if meta_resp.status_code == 200:
                    dl_url = meta_resp.json().get("url")
                    if dl_url:
                        bin_resp = get_http_session().get(dl_url, headers=headers, timeout=15)
                        if bin_resp.status_code == 200:
                            os.makedirs(os.path.dirname(full_path), exist_ok=True)
                            with open(full_path, "wb") as f:
                                f.write(bin_resp.content)
            except Exception as err:
                print(f"[MEDIA PROXY ERROR] {err}")

    if not os.path.isfile(full_path):
        return HttpResponse("Media not found", status=404)

    content_type, _ = mimetypes.guess_type(full_path)
    return FileResponse(open(full_path, "rb"), content_type=content_type or "application/octet-stream")


def serve_catalog(request, filename):
    """
    Serves the requested PDF catalog file from the media directory.
    """
    if not re.match(r'^[a-zA-Z0-9_\-\.]+\.pdf$', filename):
        raise Http404("Invalid catalog filename")

    from django.conf import settings
    catalog_path = os.path.join(settings.BASE_DIR, 'media', filename)
    if os.path.exists(catalog_path):
        return FileResponse(open(catalog_path, 'rb'),
                            content_type='application/pdf')
    else:
        raise Http404("Catalog not found")


def serve_device_image(request, filename):
    """
    Serves a product image from media/devices/ for WhatsApp image messages.
    """
    import mimetypes
    if not re.match(r'^[a-zA-Z0-9_\-\.]+\.(jpg|jpeg|png|webp)$', filename, re.IGNORECASE):
        raise Http404("Invalid image filename")

    from django.conf import settings
    image_path = os.path.join(settings.BASE_DIR, 'media', 'devices', filename)
    if os.path.isfile(image_path):
        content_type, _ = mimetypes.guess_type(image_path)
        return FileResponse(open(image_path, 'rb'),
                            content_type=content_type or 'image/jpeg')
    raise Http404("Device image not found")


@staff_member_required
@csrf_exempt
def run_broadcast_chunk_view(request, task_id):
    """
    Executes a single chunk (up to 1,000 recipients) of a BroadcastTask.
    Returns JSON progress metrics. Render Free Tier compatible (completes in ~15s).
    """
    from bot.broadcast import process_broadcast_chunk
    try:
        res = process_broadcast_chunk(task_id, chunk_size=1000)
        return JsonResponse(res)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def broadcast_cron_trigger_view(request):
    """
    Automated background ping handler for free cron services (cron-job.org / UptimeRobot).
    Pings every 1-2 minutes to keep Render awake and process chunks automatically in background.
    Secured via secret key in query parameter: ?key=CRON_SECRET_KEY
    """
    cron_key = os.getenv("CRON_SECRET_KEY", "").strip()
    if not cron_key:
        return JsonResponse({"error": "CRON_SECRET_KEY not configured"}, status=503)
    provided_key = request.GET.get("key", "")
    if not hmac.compare_digest(provided_key, cron_key):
        return JsonResponse({"error": "Unauthorized cron secret key"}, status=401)

    from bot.models import BroadcastTask
    from bot.broadcast import process_broadcast_chunk

    active_task = BroadcastTask.objects.filter(status__in=['running', 'pending']).order_by('id').first()
    if not active_task:
        return JsonResponse({"status": "idle", "message": "No active broadcast tasks to process."})

    try:
        result = process_broadcast_chunk(active_task.id, chunk_size=1000)
        return JsonResponse({
            "status": "processed",
            "task_id": active_task.id,
            "template": active_task.template_name,
            "result": result
        })
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)

