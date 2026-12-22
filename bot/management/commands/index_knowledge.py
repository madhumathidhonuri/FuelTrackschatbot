from django.core.management.base import BaseCommand
from bot.knowledge_service import rebuild_knowledge_index
from bot.models import FAQEntry, KnowledgeDocument


DEFAULT_CATALOG_SPECS = [
    {
        "title": "AIS 140 GPS Tracker — Mining & Commercial Compliance",
        "source_file": "AIS_140_GPS_Tracker_Catalog.pdf",
        "content": (
            "AIS 140 Certified GPS Tracker: Government-approved for mining and commercial vehicles in Telangana, "
            "Tamil Nadu, and applicable states. Mandatory for mining e-transit passes/permits. Features: real-time "
            "GPS/NavIC tracking, SOS panic button support, overspeed alerts, internal backup battery, dual-server "
            "reporting, and rugged enclosure."
        ),
    },
    {
        "title": "Teltonika FMB120 / FMB910 / FMB920 & 3G WCDMA Trackers",
        "source_file": "Fuel_Tracks_Catalog.pdf",
        "content": (
            "Teltonika FMB920 & FMB120 GPS Trackers: Wide 10-30V / 9-90V DC vehicle power support (suitable for "
            "12V cars and 24V heavy trucks/tippers), ignition detection, remote engine/relay cutoff support, "
            "ble/analog/digital fuel sensor integration, internal backup battery, and IP54/IP67 rugged protection "
            "(3G WCDMA model features IP67 waterproof casing)."
        ),
    },
    {
        "title": "Smart Fuel Monitoring — Italon Digital Fuel Sensor",
        "source_file": "Smart_Fuel_Monitoring_Catalog.pdf",
        "content": (
            "FuelTracks Smart Fuel Monitoring System: Uses Italon capacitive digital fuel level rod sensors paired "
            "with Teltonika FMB920 trackers for 99% accuracy. Detects fuel refills, sudden fuel theft/drainage, "
            "and consumption per km/hour with instant mobile/WhatsApp alerts."
        ),
    },
    {
        "title": "Cameras & Dashcams — Solar Cam, Dashcam DC 01 S, WiFi & PTZ",
        "source_file": "Camera_And_Dashcam_Catalog.pdf",
        "content": (
            "FuelTracks Camera Lineup: (1) Solar Cam: 100% solar powered, 4G LTE SIM connectivity, mobile app live "
            "view, motion alerts, night vision. (2) Dashcam DC 01 S: Dual front & rear 2K recording, loop recording, "
            "G-sensor impact lock. (3) Wi-Fi Security Camera: 1080P HD, two-way audio, night vision, SD/cloud storage. "
            "(4) PTZ Camera: Pan-tilt-zoom remote monitoring for yards and sites."
        ),
    },
    {
        "title": "Borewell Solutions & Fleet Accessories",
        "source_file": "Borewell_Solutions_Catalog.pdf",
        "content": (
            "Borewell & Accessories: Borewell Rod Count (digital display for drilling rod timings & count), "
            "Borewell RPM Count (accurate drilling RPM measurement), AC Temperature Sensor for refrigerated/AC trucks, "
            "Car LCD Monitor (4.3-inch TFT with reverse camera priority), and Relay Cutoff Switch (12V 40A remote "
            "engine/fuel power cutoff)."
        ),
    },
]


DEFAULT_FAQS = [
    {
        "category": "ais140",
        "keywords": "ais 140, mining, telangana, tamil nadu, e-transit pass, permit",
        "question": "Is AIS 140 GPS tracker mandatory for mining vehicles?",
        "answer": (
            "Yes. Under Mining Department regulations in Telangana, Tamil Nadu, and other applicable states, "
            "a government-approved AIS 140 GPS tracker is mandatory for mining and mineral-carrying vehicles. "
            "Without it, e-transit passes/permits cannot be generated. For approved AIS 140 devices, "
            "contact Mr. Karunakar Reddy at +91 90006 66914."
        ),
    },
    {
        "category": "fuel_monitoring",
        "keywords": "fuel sensor, italon, teltonika fmb920, theft alert, accuracy",
        "question": "How accurate is the FuelTracks smart fuel monitoring system?",
        "answer": (
            "FuelTracks Smart Fuel Monitoring uses Italon digital fuel rod sensors paired with Teltonika FMB920 trackers "
            "for 99% accuracy. It tracks fuel refills, detects sudden fuel drops/theft, and sends instant live alerts."
        ),
    },
    {
        "category": "cameras",
        "keywords": "solar cam, dashcam, dc 01 s, wifi camera, ptz, 4g",
        "question": "What cameras and dashcams does FuelTracks offer?",
        "answer": (
            "FuelTracks offers: (1) Solar Cam (100% solar-powered, 4G LTE, mobile app viewing), "
            "(2) Wi-Fi Security Camera (1080P, night vision, two-way audio, motion alerts), "
            "(3) Dashcam DC 01 S (front & rear 2K recording, loop recording, G-sensor), and (4) PTZ Camera."
        ),
    },
    {
        "category": "troubleshooting",
        "keywords": "device offline, ravatledu, kanipinchatledu, fuse, led lights, sim",
        "question": "What should a customer check first if their GPS device is offline?",
        "answer": (
            "Ask the customer to check: (1) vehicle main battery/ignition is ON and truck is in open sky (not under a shed), "
            "(2) the 2A fuse on the red power wire, and (3) Red/Blue/Green LED lights on the GPS device. "
            "Never ask the customer for SIM number or SIM balance—FuelTracks manages SIMs internally."
        ),
    },
]


class Command(BaseCommand):
    help = "Rebuild the FuelTracks chatbot RAG knowledge index (PDF catalogs + FAQs + KnowledgeDocuments)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--seed",
            action="store_true",
            help="Seed default FuelTracks FAQs if FAQEntry table is empty.",
        )
        parser.add_argument(
            "--seed-specs",
            action="store_true",
            help="Seed structured product spec KnowledgeDocuments for graphic/image PDFs.",
        )

    def handle(self, *args, **options):
        if options.get("seed") and not FAQEntry.objects.exists():
            for item in DEFAULT_FAQS:
                FAQEntry.objects.create(**item)
            self.stdout.write(self.style.SUCCESS(f"Seeded {len(DEFAULT_FAQS)} default FAQ entries."))

        if options.get("seed_specs"):
            created_docs = 0
            for spec in DEFAULT_CATALOG_SPECS:
                _, created = KnowledgeDocument.objects.get_or_create(
                    title=spec["title"],
                    defaults={
                        "source_file": spec["source_file"],
                        "content": spec["content"],
                        "is_active": True,
                    },
                )
                if created:
                    created_docs += 1
            self.stdout.write(self.style.SUCCESS(f"Seeded {created_docs} catalog spec KnowledgeDocuments."))

        stats = rebuild_knowledge_index()
        self.stdout.write(
            self.style.SUCCESS(
                f"RAG Knowledge Index rebuilt: {stats['total_chunks']} chunks, {stats['unique_terms']} unique terms."
            )
        )
