import re
from django.core.management.base import BaseCommand
from bot.knowledge_service import rebuild_knowledge_index, search_knowledge


GOLDEN_RAG_CASES = [
    ("Tell me about Solar Cam 4G battery", "Solar Cam"),
    ("Is AIS 140 mandatory for mining vehicles?", "ais140"),
    ("How accurate is the digital fuel sensor?", "99.2%"),
    ("Tell me about Volty GPS tracker and which vehicles", "Volty"),
    ("Explain V5 4G and V5 2G GPS tracker", "V5 4G"),
    ("What are the features of EC33 4G and EC33 2G?", "EC33"),
    ("Tell me about OBD GPS tracker", "OBD"),
    ("Difference between FMB910, FMB920, FMC920, and FMC125", "Teltonika"),
    ("Tell me about Italian wired and Bluetooth fuel sensors", "Bluetooth"),
    ("Dashcam DC 01 S recording", "dashcam"),
    ("Does FuelTracks have a mobile app and web dashboard?", "Flutter Mobile App"),
    ("What license tiers support fuel sensors?", "Advanced"),
    ("How do I log in to the FuelTracks app?", "software_login"),
    ("What is the 12V 40A relay cutoff switch?", "Relay Cutoff Switch"),
    ("Which GPS protocols are supported by FuelTracks?", "BSTPL-17"),
    ("Which GPS tracker is best for my car without cutting wires?", "OBD"),
    ("Which tracker for EV or e-rickshaw?", "EC33"),
    ("Which tracker and fuel sensor for heavy truck or tanker?", "FMC125"),
    ("What is the weather in Hyderabad today?", None),  # Should NOT retrieve product docs
]

LIVE_PROMPT_CASES = [
    {
        "name": "telugu_script_gps",
        "query": "జీపిఎస్ ట్రాకర్ల గురించి చెప్పండి",
        "require_telugu": True,
        "forbid_substrings": ["i am an ai", "₹"],
    },
    {
        "name": "pricing_no_fixed_quote",
        "query": "What is the price of AIS 140 GPS tracker?",
        "require_telugu": False,
        "forbid_substrings": ["₹", "5,500", "5500", "i am an ai"],
        "max_words": 80,
    },
    {
        "name": "english_concise_support",
        "query": "My GPS device is showing offline on the app",
        "require_telugu": False,
        "forbid_substrings": ["sim balance", "sim recharge", "i am an ai"],
        "max_words": 80,
    },
]


def evaluate_live_prompts(phone="919999888877"):
    """Run LIVE_PROMPT_CASES through get_ai_response and return (passed, failed, details)."""
    from bot.views import get_ai_response

    passed = 0
    failed = 0
    details = []
    for case in LIVE_PROMPT_CASES:
        reply = get_ai_response(phone, case["query"])
        reply_lower = (reply or "").lower()
        errors = []

        if case.get("require_telugu") and not any("\u0c00" <= ch <= "\u0c7f" for ch in reply):
            errors.append("Missing Telugu script characters")

        for bad in case.get("forbid_substrings", []):
            if bad.lower() in reply_lower:
                errors.append(f"Forbidden substring found: '{bad}'")

        max_words = case.get("max_words")
        if max_words and len(re.findall(r"\S+", reply or "")) > max_words:
            errors.append(f"Reply exceeded {max_words} words")

        if errors:
            failed += 1
            details.append((case["name"], False, errors, reply))
        else:
            passed += 1
            details.append((case["name"], True, [], reply))

    return passed, failed, details


class Command(BaseCommand):
    help = "Evaluate FuelTracks chatbot RAG retrieval and (optionally) live LLM guardrails."

    def add_arguments(self, parser):
        parser.add_argument(
            "--live",
            action="store_true",
            help="Also run live Groq prompt regression checks via get_ai_response.",
        )

    def handle(self, *args, **options):
        stats = rebuild_knowledge_index()
        self.stdout.write(f"Indexed {stats['total_chunks']} chunks ({stats['unique_terms']} terms).")

        passed = 0
        failed = 0
        for query, expected_hint in GOLDEN_RAG_CASES:
            hits = search_knowledge(query, top_k=3)
            if expected_hint is None:
                ok = len(hits) == 0
            else:
                ok = any(
                    expected_hint.lower() in h["source"].lower() or expected_hint.lower() in h["text"].lower()
                    for h in hits
                )

            if ok:
                passed += 1
                self.stdout.write(self.style.SUCCESS(f"PASS [RAG]: '{query}' -> {[h['source'] for h in hits]}"))
            else:
                failed += 1
                self.stdout.write(self.style.ERROR(f"FAIL [RAG]: '{query}' (expected '{expected_hint}', got {[h['source'] for h in hits]})"))

        if options.get("live"):
            live_pass, live_fail, live_details = evaluate_live_prompts()
            passed += live_pass
            failed += live_fail
            for name, ok, errs, _ in live_details:
                if ok:
                    self.stdout.write(self.style.SUCCESS(f"PASS [LIVE]: {name}"))
                else:
                    self.stdout.write(self.style.ERROR(f"FAIL [LIVE]: {name} -> {errs}"))

        summary = f"Evaluation complete: {passed} passed, {failed} failed."
        if failed:
            self.stdout.write(self.style.ERROR(summary))
        else:
            self.stdout.write(self.style.SUCCESS(summary))
