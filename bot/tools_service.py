import json
import logging
import os

from bot.http_client import get_http_session
from bot.knowledge_service import search_knowledge

logger = logging.getLogger(__name__)

CHATBOT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_vehicle_live_status",
            "description": (
                "Fetch live GPS status, speed, ignition, battery voltage, fuel level, "
                "and Google Maps location for the customer's vehicles from FuelTracks backend."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_plate": {
                        "type": "string",
                        "description": "Optional vehicle registration/plate number (e.g. 'AP09BX1234' or 'TG07V9192'). Leave empty to list the customer's active vehicles."
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer_credentials",
            "description": (
                "Fetch the customer's FuelTracks app/web portal login username and password "
                "linked to their WhatsApp phone number."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": (
                "Search FuelTracks product catalogs, FAQs, and technical troubleshooting docs "
                "for accurate specifications or answers."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search keywords or question."
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_support_ticket",
            "description": (
                "Raise a support ticket in FuelTracks Admin for the software team when a customer has a "
                "software/app/backend issue (e.g., kilometres/odometer not updating while vehicle is moving, "
                "reports or trips not loading, alerts not triggering, app crash/bug, or unresolved offline issue)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {
                        "type": "string",
                        "description": "Short clear summary of the issue, e.g. 'Kilometres not updating for TN76BE9663'.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Detailed description of the issue, vehicle number, and what was already checked.",
                    },
                    "category": {
                        "type": "string",
                        "enum": ["live_tracking", "reports_billing", "alerts", "fuel_sensor", "app_bug", "gps_offline", "other"],
                        "description": "Ticket category for the software team.",
                    },
                    "vehicle_plate": {
                        "type": "string",
                        "description": "Optional vehicle registration number (e.g. 'TN76BE9663').",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "critical"],
                        "description": "Ticket priority (default 'medium'; use 'high' if vehicle tracking/reports are blocked).",
                    },
                },
                "required": ["subject", "description", "category"],
            },
        },
    },
]


def _tool_get_vehicle_live_status(user_phone, vehicle_plate=None):
    api_url = os.getenv("FUELTRACKS_API_URL", "https://api.fueltracks.in")
    bot_secret = os.getenv("WHATSAPP_APP_SECRET", "")
    params = {"phone": user_phone}
    if vehicle_plate:
        params["vehicle"] = str(vehicle_plate).strip()

    try:
        resp = get_http_session().get(
            f"{api_url}/api/auth/bot-vehicle-status",
            params=params,
            headers={"x-bot-secret": bot_secret},
            timeout=4,
        )
        if resp.status_code == 200:
            data = resp.json()
            vehicles = data.get("vehicles") or []
            if not vehicles:
                return {"found": False, "message": "No vehicles found for this account."}
            summary = []
            for v in vehicles[:5]:
                lat = v.get("lat")
                lng = v.get("lng")
                summary.append({
                    "plate": v.get("plate") or v.get("name"),
                    "imei": v.get("imei"),
                    "speed_kmh": v.get("speed"),
                    "ignition": v.get("ignition"),
                    "battery_voltage": v.get("voltage") or v.get("battery"),
                    "fuel_level_liters": v.get("fuel_level"),
                    "fuel_percent": v.get("fuel_percent"),
                    "last_seen": v.get("last_seen"),
                    "maps_url": f"https://maps.google.com/?q={lat},{lng}" if lat and lng else None,
                })
            return {"found": True, "count": len(summary), "vehicles": summary}
        if resp.status_code == 404:
            return {"found": False, "message": "No FuelTracks account found for this phone number."}
        return {"found": False, "error": f"Backend returned status {resp.status_code}"}
    except Exception as err:
        return {"found": False, "error": str(err)}


def _tool_get_customer_credentials(user_phone):
    api_url = os.getenv("FUELTRACKS_API_URL", "https://api.fueltracks.in")
    bot_secret = os.getenv("WHATSAPP_APP_SECRET", "")
    try:
        resp = get_http_session().get(
            f"{api_url}/api/auth/customer-credentials",
            params={"phone": user_phone},
            headers={"x-bot-secret": bot_secret},
            timeout=4,
        )
        if resp.status_code == 200:
            data = resp.json()
            accounts = data.get("accounts") or ([data["data"]] if data.get("data") else [])
            if not accounts:
                return {"found": False, "message": "No active FuelTracks account found."}
            return {
                "found": True,
                "accounts": [
                    {
                        "name": acc.get("name"),
                        "username": acc.get("username"),
                        "password": acc.get("password") or "(Set by user / not stored in plain text)",
                    }
                    for acc in accounts[:3]
                ],
                "web_portal": "https://app.fueltracks.in",
            }
        if resp.status_code == 404:
            return {"found": False, "message": "No FuelTracks account found for this phone number."}
        return {"found": False, "error": f"Backend returned status {resp.status_code}"}
    except Exception as err:
        return {"found": False, "error": str(err)}


def _tool_search_knowledge_base(query):
    hits = search_knowledge(query, top_k=3, max_chars=1200)
    if not hits:
        return {"found": False, "results": []}
    return {"found": True, "results": hits}


def _tool_create_support_ticket(user_phone, subject, description, category="other", vehicle_plate=None, priority="medium"):
    api_url = os.getenv("FUELTRACKS_API_URL", "https://api.fueltracks.in")
    bot_secret = os.getenv("WHATSAPP_APP_SECRET", "")
    payload = {
        "phone": user_phone,
        "subject": str(subject or "").strip(),
        "description": str(description or "").strip(),
        "category": category or "other",
        "priority": priority or "medium",
    }
    if vehicle_plate:
        payload["vehicle_number"] = str(vehicle_plate).strip()

    try:
        resp = get_http_session().post(
            f"{api_url}/api/tickets/bot-create",
            json=payload,
            headers={"x-bot-secret": bot_secret},
            timeout=5,
        )
        if resp.status_code in (200, 201):
            data = resp.json()
            ticket = data.get("ticket") or {}
            return {
                "created": True,
                "ticket_number": ticket.get("ticket_number"),
                "category": ticket.get("category"),
                "priority": ticket.get("priority"),
                "vehicle_number": ticket.get("vehicle_number"),
            }
        if resp.status_code == 404:
            return {"created": False, "error": "No FuelTracks account found for this phone number."}
        return {"created": False, "error": f"Backend returned status {resp.status_code}"}
    except Exception as err:
        return {"created": False, "error": str(err)}


def execute_tool_call(tool_name, raw_arguments, user_phone):
    """Safely parse arguments and execute a single chatbot tool."""
    try:
        args = json.loads(raw_arguments) if isinstance(raw_arguments, str) and raw_arguments.strip() else {}
        if not isinstance(args, dict):
            args = {}
    except Exception:
        args = {}

    if tool_name == "get_vehicle_live_status":
        result = _tool_get_vehicle_live_status(user_phone, args.get("vehicle_plate"))
    elif tool_name == "get_customer_credentials":
        result = _tool_get_customer_credentials(user_phone)
    elif tool_name == "search_knowledge_base":
        result = _tool_search_knowledge_base(args.get("query", ""))
    elif tool_name == "create_support_ticket":
        result = _tool_create_support_ticket(
            user_phone=user_phone,
            subject=args.get("subject", "Customer Support Issue"),
            description=args.get("description", "Issue reported via WhatsApp"),
            category=args.get("category", "other"),
            vehicle_plate=args.get("vehicle_plate"),
            priority=args.get("priority", "medium"),
        )
    else:
        result = {"error": f"Unknown tool: {tool_name}"}

    return json.dumps(result, ensure_ascii=False)


def run_chat_with_tools(ai_client, models_to_try, messages_payload, user_phone, temperature=0.1, max_rounds=2):
    """
    Execute Groq chat completion with optional tool calling and safe fallback.
    Guarantees compatibility with both live Groq tool_calls and mocked unit tests.
    """
    working_messages = list(messages_payload)

    for model_name in models_to_try:
        try:
            completion = ai_client.chat.completions.create(
                model=model_name,
                messages=working_messages,
                temperature=temperature,
                tools=CHATBOT_TOOLS,
                tool_choice="auto",
            )

            # Handle tool-calling rounds if the model returned real tool_calls
            rounds = 0
            while rounds < max_rounds:
                msg = completion.choices[0].message
                tool_calls = getattr(msg, "tool_calls", None)
                if not isinstance(tool_calls, (list, tuple)) or len(tool_calls) == 0:
                    return completion

                assistant_tool_calls = []
                for tc in tool_calls:
                    assistant_tool_calls.append({
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    })

                working_messages.append({
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": assistant_tool_calls,
                })

                for tc in tool_calls:
                    tool_output = execute_tool_call(
                        tc.function.name,
                        tc.function.arguments,
                        user_phone,
                    )
                    working_messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": tool_output,
                    })

                rounds += 1
                completion = ai_client.chat.completions.create(
                    model=model_name,
                    messages=working_messages,
                    temperature=temperature,
                )

            return completion

        except Exception as model_err:
            err_str = str(model_err)
            # If tool calling itself caused a 400 / tool_use_failed on this model,
            # retry this same model once WITHOUT tools before falling back.
            if "tool" in err_str.lower() and "400" in err_str:
                try:
                    return ai_client.chat.completions.create(
                        model=model_name,
                        messages=messages_payload,
                        temperature=temperature,
                    )
                except Exception as plain_err:
                    err_str = str(plain_err)

            if "413" in err_str or "rate_limit" in err_str or "tokens per minute" in err_str:
                logger.info("Groq model '%s' TPM limit exceeded. Retrying with next model...", model_name)
            else:
                logger.warning("Groq call failed on model '%s': %s. Retrying with next model...", model_name, model_err)

    return None
