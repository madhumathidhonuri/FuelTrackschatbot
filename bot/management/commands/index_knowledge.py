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
        "title": "Volty GPS Tracker — VLTD 2G & Basic NavIC IRNSS",
        "source_file": "fueltracks1/README.md",
        "content": (
            "Volty GPS Tracker (VLTD 2G / NavIC IRNSS): Reliable 2G vehicle location tracking device integrated with "
            "FuelTracks (port 5004). Features: AIS-140 / CDAC compliance option (VLTD 2G, 9V-36V), ultra-compact 3-wire "
            "plug-and-play Basic GPS option (NavIC IRNSS), real-time live tracking, ignition alerts, and route playback. "
            "Best for: 2-wheelers, cars, light commercial vehicles, and standard logistics fleets in strong 2G zones."
        ),
    },
    {
        "title": "V5 4G & V5 2G GPS Trackers — LTE/GSM Vehicle Terminals",
        "source_file": "V5_GPS_Tracker",
        "content": (
            "V5 4G (LTE Vehicle Terminal) and V5 2G (Concox V5) GPS Trackers: Compact wired vehicle terminals with "
            "4-wire harness (Red VCC, Black GND, Orange ACC, Yellow Relay) and inline fuse protection. Features: real-time "
            "GPS tracking, ACC ignition detection, remote engine/fuel cutoff via relay, overspeed & geo-fence alerts, "
            "and trace playback. V5 4G adds high-speed 4G LTE connectivity. Best for: cars, bikes, autos, vans, delivery "
            "vehicles, and commercial trucks."
        ),
    },
    {
        "title": "EC33 4G & EC33 2G (EC33B) — Compact 9-90V GPS Trackers",
        "source_file": "EC33_GPS_Tracker",
        "content": (
            "EC33 4G and EC33 2G (EC33B) GPS Trackers: Ultra-compact GNSS vehicle terminals with wide 9-90V working "
            "voltage and built-in 300mAh backup battery. Features: real-time positioning, remote cut engine, ACC & virtual "
            "ignition detection, mileage statistics, trace playback, remote OTA updates, and alarms for power failure, "
            "overspeed, vibration, geo-fence, and optional SOS. Best for: 2-wheelers, EVs/e-rickshaws (up to 90V), cars, "
            "light commercial vehicles, and trucks."
        ),
    },
    {
        "title": "OBD GPS Tracker — Plug & Play 16-Pin Vehicle Tracker",
        "source_file": "OBD_GPS_Tracker",
        "content": (
            "OBD GPS Tracker: Zero-wiring plug-and-play tracker that connects directly into a vehicle's standard 16-pin "
            "OBD-II diagnostic port in seconds without cutting any wires. Features: real-time GPS tracking, trip history, "
            "ignition status, overspeed alerts, geo-fencing, and unplug/power-loss alerts. Best for: personal cars, SUVs, "
            "sedans, cabs/taxis, corporate fleets, and light commercial vehicles with an OBD-II port."
        ),
    },
    {
        "title": "Teltonika FMB910 — Compact 2G + Bluetooth GPS Tracker",
        "source_file": "Teltonika_FMB910",
        "content": (
            "Teltonika FMB910: European-made 2G GSM/GNSS tracker with Bluetooth, 6-30V DC (1A max) power supply, and "
            "170mAh 3.7V internal Li-ion battery. Wiring: Red (+6-30V), Black (GND), Yellow (DIN1 ignition), Grey (AIN1), "
            "White (DOUT1 for relay cutoff). Features: live tracking, harsh driving/overspeed alerts, remote immobilizer, "
            "and Bluetooth sensor support. Best for: cars, bikes, vans, and 12V/24V light commercial fleets."
        ),
    },
    {
        "title": "Teltonika FMB920 — 2G + BLE Fuel & Fleet GPS Tracker",
        "source_file": "Fuel_Tracks_Catalog.pdf",
        "content": (
            "Teltonika FMB920: Compact 2G GSM/GNSS/BLE terminal with 6-30V DC (1A max) power supply, 170mAh 3.7V internal "
            "battery, Navigate & Status LEDs, DIN1/AIN1/DOUT1 wiring. Features: Bluetooth Low Energy (BLE) wireless fuel "
            "sensor & beacon pairing, analog fuel sensor support, remote relay engine cutoff, and crash/towing detection. "
            "Best for: commercial trucks, tippers, tankers, buses, and 12V/24V fleets."
        ),
    },
    {
        "title": "Teltonika FMC920 — 4G LTE + BLE GPS Tracker",
        "source_file": "Teltonika_FMC920",
        "content": (
            "Teltonika FMC920 (FMC920-QJIB0): 4G LTE/GNSS/BLE tracker with 10-30V DC (0.25A max) power supply, 170mAh 3.7V "
            "internal battery, Navigate & Status LEDs, DIN1/AIN1/DOUT1 wiring. Features: future-proof 4G LTE coverage, "
            "wireless Bluetooth fuel sensor integration, remote engine cutoff via relay, and real-time fleet alerts. "
            "Best for: modern 4G commercial fleets, intercity trucks, logistics vehicles, buses, and passenger cars."
        ),
    },
    {
        "title": "Teltonika FMC125 — 4G LTE Pro Tracker for Wired & BLE Fuel Sensors",
        "source_file": "Teltonika_FMC125",
        "content": (
            "Teltonika FMC125 (FMC125-MCIB0): Heavy-duty 4G LTE/GNSS/BLE terminal with 10-30V DC (2A max) power, 170mAh "
            "internal battery, and 2x6 industrial socket featuring RS232 (TX/RX), RS485 (A/B), 1-Wire Data, Ignition DIN1, "
            "AIN1/DIN2, Input 5 & 6, and DOUT1. Features: direct wired digital fuel sensor support (RS232/RS485), BLE "
            "sensors, temperature/iButton support, and remote cutoff. Best for: heavy trucks, fuel tankers, mining tippers, "
            "excavators, refrigerated trucks, and dual-tank vehicles."
        ),
    },
    {
        "title": "Capacitive Fuel Sensors — Italian/Italon (Wired) & Bluetooth (BLE/C)",
        "source_file": "Smart_Fuel_Monitoring_Catalog.pdf",
        "content": (
            "FuelTracks Capacitive Fuel Level Sensors (99.2% precision, aviation-grade aluminum, customizable up to 3m): "
            "Tamper-proof sealed head with zero moving parts for real-time drain, theft, and refill alerts. Available in "
            "two types: (1) Wired Italian/Italon Sensor (RS232/RS485/Analog) — pairs with Teltonika FMC125 or FMB120 for "
            "maximum stability on heavy machinery; (2) Bluetooth BLE/C Wireless Sensor — fast, wire-free pairing with "
            "Teltonika FMB910, FMB920, FMC920, and FMC125. Best for: heavy trucks, tippers, tankers, buses, DG sets/generators, "
            "and mining/construction machinery."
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
    {
        "title": "Solar Cam — 100% Solar 4G LTE Security Camera",
        "source_file": "Solar_Cam_Catalog.pdf",
        "content": (
            "FuelTracks Solar Cam: 100% solar powered with built-in rechargeable battery, 4G LTE SIM connectivity "
            "(no Wi-Fi required), Full HD night vision, IP66 weatherproof rating, and remote live viewing via mobile app. "
            "Ideal for remote sites, yards, and fuel stations."
        ),
    },
    {
        "title": "PTZ Camera — Solar Powered 360° Security Camera",
        "source_file": "PTZ_Camera_Catalog.pdf",
        "content": (
            "FuelTracks Solar Powered PTZ Security Camera: 360-degree panoramic Pan-Tilt-Zoom coverage, color night vision, "
            "motion detection with smart phone alerts, two-way audio, weatherproof outdoor build, built-in rechargeable "
            "battery, wireless installation, and SD card plus cloud storage."
        ),
    },
    {
        "title": "Wi-Fi Security Camera — 1080P Indoor/Outdoor",
        "source_file": "Wifi_Camera_Catalog.pdf",
        "content": (
            "FuelTracks Wi-Fi Camera: Full HD 1080P video clarity, strong Wi-Fi connectivity, night vision up to 30m, "
            "motion detection & alerts, real-time two-way audio, IP66 weatherproof housing, and local SD card (up to 128GB) "
            "plus cloud storage with remote mobile app viewing."
        ),
    },
    {
        "title": "Dashcam DC 01 S — Dual Front & Rear Car Dash Camera",
        "source_file": "Dash_Cam_Catalog.pdf",
        "content": (
            "FuelTracks Dashcam DC 01 S: Dual front & rear recording with 2-inch IPS inbuilt screen, 2K front video "
            "recording, 130-degree wide angle view, night vision, loop recording, G-sensor auto-lock on impact, "
            "heat & water resistant, and supports up to 256GB SD card. Built for tankers, commercial fleets, cabs, and cars."
        ),
    },
    {
        "title": "Car LCD Monitor — 4.3-inch HD TFT Reverse Camera Kit",
        "source_file": "Car_LCD_Monitor_Catalog.pdf",
        "content": (
            "FuelTracks Car LCD Monitor: 4.3-inch HD TFT screen with automatic reversing priority (switches to rear view "
            "automatically when reversing), 360-degree rotatable angle adjustment, low power consumption, and 3M/mounting bracket. "
            "Complete kit includes LCD monitor, rear camera, video & power cables, and mounting bracket for cars, SUVs, and trucks."
        ),
    },
    {
        "title": "Relay Cutoff Switch — 12V 40A Remote Engine & Fuel Cutoff",
        "source_file": "Relay_Cutoff_Switch_Catalog.pdf",
        "content": (
            "FuelTracks Relay Cutoff Switch (HKVF4-5C12-B, 12V 40A): Heavy-duty SPDT relay with pre-wired 4-wire harness "
            "(yellow, green, white) that connects to a GPS tracker's DOUT1/relay wire. Features: instant remote power "
            "disconnection to fuel pump, fuel injector, ignition, or ECU to prevent theft and unauthorized use. "
            "Best for: cars, bikes, trucks, buses, and generators."
        ),
    },
    {
        "title": "AC Temperature Sensor for Trucks",
        "source_file": "AC_Temperature_Sensor_Catalog.pdf",
        "content": (
            "FuelTracks AC Temperature Sensor for Truck: Precise real-time temperature measurement for truck AC and "
            "refrigerated cargo monitoring. Rugged probe built for harsh road and climate conditions with plug-and-play "
            "installation."
        ),
    },
    {
        "title": "Borewell Rod Count & RPM Count Digital Systems",
        "source_file": "Borewell_Rod_Count_Catalog.pdf",
        "content": (
            "FuelTracks Borewell Drilling Instruments: (1) Borewell Rod Count Solution: high-precision digital display showing "
            "current, forward, reverse, and previous rod timings for every single rod. (2) Borewell RPM Count Solution: "
            "real-time digital display for diesel RPM and drilling RPM to optimize drilling speed and reduce downtime."
        ),
    },
    {
        "title": "FuelTracks Web Dashboard & Mobile App Platform",
        "source_file": "fueltracks1/README.md",
        "content": (
            "FuelTracks Fleet Tracking Platform includes a React Web Dashboard and a cross-platform Flutter Mobile App "
            "(Android & iOS). Features: real-time live map tracking (OpenStreetMap & Google Maps), route playback & history, "
            "geofencing polygon alerts, overspeed/SOS/ignition/power-disconnect alerts, push notifications (FCM), WhatsApp & "
            "email alerts, and analytical reports (trips, distance, engine runtime, stoppages, speed violations)."
        ),
    },
    {
        "title": "FuelTracks Supported GPS Protocols & Hardware Compatibility",
        "source_file": "fueltracks1/README.md",
        "content": (
            "FuelTracks multi-port TCP ingestion server supports: BSTPL-17, BSTPL-17IS, AIS140 / tNavIC, AIS140 V2, "
            "Concox (V5 / VL149 / GT800), Volty / VoltyFuel, and Teltonika FMB920 GPS tracking devices. Multi-tenant "
            "platform supports Superadmin, Dealer, and Customer roles with vehicle group access control."
        ),
    },
    {
        "title": "FuelTracks License Tiers & Fuel Sensor Capability",
        "source_file": "fueltracks1/frontend/src/utils/licenseUtils.js",
        "content": (
            "FuelTracks vehicle license tiers: Standard (BC / formerly Basic), Standard Pro (ST / formerly Starter), "
            "Advanced (AD), and Premium (EN/PR). Physical hardware digital fuel sensor monitoring (capacitive rod calibration, "
            "live fuel level, refill & theft alerts) is supported on Advanced and Premium tiers; Standard and Standard Pro "
            "tiers do not include physical fuel sensor hardware."
        ),
    },
    {
        "title": "FuelTracks Vehicle-to-Device Recommendation Guide",
        "source_file": "Fuel_Tracks_Catalog.pdf",
        "content": (
            "Which FuelTracks GPS device fits each vehicle type: "
            "(1) 2-Wheelers / Bikes / Scooters: Volty Basic NavIC, EC33 2G/4G (9-90V), V5 2G/4G, or Teltonika FMB910. "
            "(2) EVs / E-Rickshaws / Electric Vehicles (high voltage): EC33 2G or EC33 4G (supports wide 9-90V). "
            "(3) Cars / SUVs / Sedans / Cabs (no wire cutting): OBD GPS Tracker (16-pin plug-and-play); or V5 / FMB910 / FMC920 for hidden wired install + relay cutoff. "
            "(4) Vans / Autos / Light Commercial Vehicles: V5 2G/4G, Volty VLTD 2G, EC33 4G, or Teltonika FMB910/FMB920. "
            "(5) Heavy Trucks / Logistics / Buses: Teltonika FMB920 (2G+BLE), FMC920 (4G+BLE), V5 4G, or AIS 140 VLTD. "
            "(6) Mining Tippers / Tankers / Excavators / Dual-Tank / Fuel Monitoring: Teltonika FMC125 (4G+BLE+RS232/RS485) or FMB920 paired with Italian/Italon wired or Bluetooth BLE/C capacitive fuel sensor. "
            "(7) Generators / DG Sets / Borewell Rigs: Relay Cutoff Switch, Bluetooth/Wired Fuel Sensor, Borewell Rod Count & RPM Count."
        ),
    },
    {
        "title": "FuelTracks B2B Integration API & Document Scanner",
        "source_file": "fueltracks1/README.md",
        "content": (
            "FuelTracks provides a Public B2B Integration API (/api/v1/*) with API-key authorization for enterprise ERP/TMS "
            "integrations, plus an automated Document Scanner for RC books, driving licenses, and Aadhaar cards (storing "
            "only masked Aadhaar numbers XXXX-XXXX-1234 and irreversible hashes for privacy compliance)."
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
        "keywords": "fuel sensor, italon, italian, bluetooth, ble, wired, theft alert, accuracy, capacitive",
        "question": "What fuel sensors does FuelTracks offer (Italian wired vs Bluetooth)?",
        "answer": (
            "FuelTracks offers 99.2%-accurate aviation-grade aluminum capacitive fuel sensors (up to 3m) in two options: "
            "(1) Wired Italian/Italon RS232/RS485 sensors (paired with Teltonika FMC125/FMB120) and (2) Wireless Bluetooth "
            "(BLE/C) fuel sensors (paired with FMB910/FMB920/FMC920/FMC125). Both detect refills, drains, and fuel theft "
            "in real time—ideal for trucks, tankers, tippers, buses, generators, and mining/construction machinery."
        ),
    },
    {
        "category": "gps_trackers",
        "keywords": "volty, v5, v5 4g, v5 2g, ec33, ec33 4g, ec33 2g, obd, plug and play, tracker",
        "question": "Which GPS trackers does FuelTracks sell (Volty, V5, EC33, OBD) and for which vehicles?",
        "answer": (
            "FuelTracks offers: (1) Volty VLTD 2G / Basic NavIC (for 2-wheelers, cars, standard logistics), "
            "(2) V5 2G & V5 4G with ACC & relay cutoff (for bikes, cars, autos, vans, trucks), "
            "(3) EC33 2G & EC33 4G with 9-90V support & 300mAh battery (for 2-wheelers, EVs/e-rickshaws, cars, trucks), "
            "and (4) OBD Plug-and-Play 16-pin tracker (for cars, SUVs, cabs, and light commercial vehicles)."
        ),
    },
    {
        "category": "teltonika",
        "keywords": "teltonika, fmb910, fmb920, fmc920, fmc125, fmc, 4g, 2g, ble, rs232, rs485",
        "question": "What is the difference between Teltonika FMB910, FMB920, FMC920, and FMC125?",
        "answer": (
            "FMB910 (2G + Bluetooth) & FMB920 (2G + BLE) are 6-30V trackers for cars, vans, and commercial fleets. "
            "FMC920 (4G LTE + BLE, 10-30V) upgrades to 4G for modern trucks, buses, and logistics. "
            "FMC125 (4G LTE + BLE + RS232/RS485/1-Wire, 10-30V) is built for heavy trucks, tankers, mining tippers, "
            "excavators, and dual-tank vehicles needing wired digital fuel sensors."
        ),
    },
    {
        "category": "cameras",
        "keywords": "solar cam, dashcam, dc 01 s, wifi camera, ptz, 4g",
        "question": "What cameras and dashcams does FuelTracks offer?",
        "answer": (
            "FuelTracks offers: (1) Solar Cam (100% solar-powered, 4G LTE, mobile app viewing), "
            "(2) Wi-Fi Security Camera (1080P, night vision, two-way audio, motion alerts), "
            "(3) Dashcam DC 01 S (front & rear 2K recording, loop recording, G-sensor), and (4) Solar PTZ Camera (360-degree view)."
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
    {
        "category": "troubleshooting",
        "keywords": "kilometres, km, odometer, distance, running, show agala, not updating, trips, reports",
        "question": "Why are kilometres or odometer readings not updating when live tracking is working?",
        "answer": (
            "If live tracking is active/moving but kilometres are not updating: (1) Daily km resets at midnight and updates "
            "as GPS points sync—pull-to-refresh the app and check the Trips / Reports tab. (2) Do not check fuses or wiring "
            "if the vehicle is already online/moving. If distance stays stuck, contact +91 73374 33350 so support can refresh "
            "odometer sync from the backend."
        ),
    },
    {
        "category": "software_login",
        "keywords": "login, app login, password, user id, username, otp, forgot password, mobile app",
        "question": "How do customers log in to the FuelTracks mobile app and web portal?",
        "answer": (
            "FuelTracks login uses a Username / User ID and Password (never mobile OTP). Customers can use 'Forgot Password' "
            "with their registered email or contact support at +91 73374 33350 for credential assistance."
        ),
    },
    {
        "category": "software_features",
        "keywords": "mobile app, android, ios, web dashboard, reports, alerts, geofence, playback",
        "question": "What features are available in the FuelTracks software and mobile app?",
        "answer": (
            "FuelTracks offers a Web Dashboard and Android/iOS Mobile App with live map tracking, trip & route playback, "
            "geofence alerts, overspeed/SOS/ignition/power-cut alerts, push/WhatsApp notifications, and reports for "
            "trips, distance, engine runtime, stoppages, and fuel consumption."
        ),
    },
    {
        "category": "licenses",
        "keywords": "license, licence, tier, standard, standard pro, advanced, premium, plan, subscription",
        "question": "What are the FuelTracks license tiers and which ones support fuel sensors?",
        "answer": (
            "FuelTracks has four license tiers: Standard, Standard Pro, Advanced, and Premium. Physical hardware fuel "
            "sensor monitoring is supported on Advanced and Premium tiers (Standard and Standard Pro do not include "
            "physical fuel sensor hardware)."
        ),
    },
    {
        "category": "protocols",
        "keywords": "protocol, supported devices, bstpl, concox, volty, teltonika, tnavic, ais140",
        "question": "Which GPS tracker models and protocols are supported by FuelTracks software?",
        "answer": (
            "FuelTracks software supports BSTPL-17, BSTPL-17IS, AIS140 / tNavIC, AIS140 V2, Concox (V5 / VL149 / GT800), "
            "Volty / VoltyFuel, and Teltonika FMB920 devices."
        ),
    },
    {
        "category": "vehicle_guide",
        "keywords": "bike, car, truck, lorry, tipper, tanker, ev, e-rickshaw, bus, auto, excavator, which tracker, best for",
        "question": "Which GPS tracker should I choose for my bike, car, EV, truck, or tanker?",
        "answer": (
            "Recommended devices by vehicle: Bikes/2-wheelers: Volty Basic, EC33, V5, or FMB910. "
            "EVs/e-rickshaws (up to 90V): EC33 2G/4G. Cars/SUVs/cabs (no wire cutting): OBD Plug-and-Play (or V5/FMB910/FMC920 for relay cutoff). "
            "Vans/LCVs: V5 4G, Volty, FMB910/FMB920. Heavy trucks/buses: FMB920 (2G), FMC920 (4G), or AIS 140. "
            "Tankers/mining tippers/fuel monitoring: FMC125 or FMB920 with Italian wired or Bluetooth BLE/C fuel sensor."
        ),
    },
    {
        "category": "accessories",
        "keywords": "relay cutoff, engine cutoff, ac temperature sensor, lcd monitor, borewell, rod count, rpm",
        "question": "What fleet accessories and borewell solutions does FuelTracks provide?",
        "answer": (
            "FuelTracks provides a 12V 40A Relay Cutoff Switch (remote fuel/ignition cutoff), AC Temperature Sensor for trucks, "
            "4.3-inch Car LCD Monitor with reverse camera kit, and Borewell Rod Count & RPM Count digital display systems."
        ),
    },
]


class Command(BaseCommand):
    help = "Rebuild the FuelTracks chatbot RAG knowledge index (PDF catalogs + FAQs + KnowledgeDocuments)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--seed",
            action="store_true",
            help="Seed default FuelTracks FAQs (creates missing entries without duplicating existing ones).",
        )
        parser.add_argument(
            "--seed-specs",
            action="store_true",
            help="Seed structured product & software KnowledgeDocuments (updates existing or creates new).",
        )

    def handle(self, *args, **options):
        if options.get("seed"):
            created_faqs = 0
            updated_faqs = 0
            for item in DEFAULT_FAQS:
                _, created = FAQEntry.objects.update_or_create(
                    question=item["question"],
                    defaults={
                        "category": item["category"],
                        "keywords": item["keywords"],
                        "answer": item["answer"],
                        "is_active": True,
                    },
                )
                if created:
                    created_faqs += 1
                else:
                    updated_faqs += 1
            self.stdout.write(
                self.style.SUCCESS(f"Synced FAQs: {created_faqs} created, {updated_faqs} updated.")
            )

        if options.get("seed_specs"):
            created_docs = 0
            updated_docs = 0
            for spec in DEFAULT_CATALOG_SPECS:
                _, created = KnowledgeDocument.objects.update_or_create(
                    title=spec["title"],
                    defaults={
                        "source_file": spec["source_file"],
                        "content": spec["content"],
                        "is_active": True,
                    },
                )
                if created:
                    created_docs += 1
                else:
                    updated_docs += 1
            self.stdout.write(
                self.style.SUCCESS(f"Synced KnowledgeDocuments: {created_docs} created, {updated_docs} updated.")
            )

        stats = rebuild_knowledge_index()
        self.stdout.write(
            self.style.SUCCESS(
                f"RAG Knowledge Index rebuilt: {stats['total_chunks']} chunks, {stats['unique_terms']} unique terms."
            )
        )
