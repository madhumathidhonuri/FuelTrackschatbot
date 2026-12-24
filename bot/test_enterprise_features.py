import json
import os
import tempfile
from unittest.mock import MagicMock, patch
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from bot.kpi_service import compute_kpi_report
from bot.knowledge_service import (
    format_knowledge_context,
    invalidate_knowledge_cache,
    rebuild_knowledge_index,
    search_knowledge,
)
from bot.lead_service import capture_lead_qualification, format_customer_lead_context
from bot.models import ChatFeedback, ChatMessage, FAQEntry, FleetCustomer, KnowledgeDocument
from bot.tools_service import execute_tool_call, run_chat_with_tools


class KnowledgeServiceTests(TestCase):
    def setUp(self):
        invalidate_knowledge_cache()

    def test_faq_indexing_and_cache_invalidation(self):
        FAQEntry.objects.create(
            question="What is the warranty on Teltonika FMB920?",
            answer="Teltonika FMB920 includes a 1-year standard hardware warranty.",
            category="warranty",
            keywords="teltonika, fmb920, warranty",
            is_active=True,
        )
        hits = search_knowledge("teltonika fmb920 warranty")
        self.assertTrue(any("warranty" in h["source"].lower() for h in hits))

        ctx = format_knowledge_context("teltonika fmb920 warranty")
        self.assertIn("RETRIEVED KNOWLEDGE BASE CONTEXT", ctx)
        self.assertIn("1-year standard hardware warranty", ctx)

    def test_knowledge_document_retrieval(self):
        KnowledgeDocument.objects.create(
            title="Mining AIS 140 Compliance SOP",
            content="All sand and mineral transport vehicles in Telangana require AIS 140 GPS.",
            is_active=True,
        )
        hits = search_knowledge("Telangana sand mineral AIS 140")
        self.assertTrue(any("Mining AIS 140 Compliance SOP" in h["source"] for h in hits))

    def test_offtopic_query_returns_no_hits(self):
        rebuild_knowledge_index()
        hits = search_knowledge("What is the weather in Hyderabad today?")
        self.assertEqual(hits, [])

    def test_cross_worker_cache_detects_direct_db_update(self):
        faq = FAQEntry.objects.create(
            question="Does FuelTracks support excavator tracking?",
            answer="Yes, FuelTracks supports excavators and JCBs.",
            category="excavator",
            is_active=True,
        )
        hits1 = search_knowledge("excavator tracking")
        self.assertTrue(len(hits1) > 0)

        # Simulate another Gunicorn worker updating the DB without firing local signals
        from django.utils import timezone
        FAQEntry.objects.filter(pk=faq.pk).update(
            answer="Yes, FuelTracks supports excavators, JCBs, and heavy earthmovers.",
            updated_at=timezone.now(),
        )
        hits2 = search_knowledge("earthmovers")
        self.assertTrue(any("earthmovers" in h["text"] for h in hits2))


class ToolCallingServiceTests(TestCase):
    @patch("bot.tools_service.get_http_session")
    def test_execute_vehicle_status_tool(self, mock_session_fn):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "success": True,
            "vehicles": [
                {
                    "plate": "AP09BX1234",
                    "imei": "869925070566102",
                    "speed": 45,
                    "ignition": True,
                    "voltage": 24.1,
                    "fuel_level": 180,
                    "fuel_percent": 72,
                    "lat": 17.385,
                    "lng": 78.486,
                    "last_seen": "2026-12-22T10:00:00Z",
                }
            ],
        }
        mock_session_fn.return_value.get.return_value = mock_resp

        out = execute_tool_call(
            "get_vehicle_live_status",
            json.dumps({"vehicle_plate": "AP09BX1234"}),
            "919876543210",
        )
        parsed = json.loads(out)
        self.assertTrue(parsed["found"])
        self.assertEqual(parsed["vehicles"][0]["plate"], "AP09BX1234")
        self.assertEqual(parsed["vehicles"][0]["speed_kmh"], 45)

    @patch("bot.tools_service.get_http_session")
    def test_execute_credentials_tool(self, mock_session_fn):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "success": True,
            "accounts": [{"name": "Ravi", "username": "ravi_fleet", "password": "223344"}],
        }
        mock_session_fn.return_value.get.return_value = mock_resp

        out = execute_tool_call("get_customer_credentials", "{}", "919876543210")
        parsed = json.loads(out)
        self.assertTrue(parsed["found"])
        self.assertEqual(parsed["accounts"][0]["username"], "ravi_fleet")

    @patch("bot.tools_service.get_http_session")
    def test_run_chat_with_tools_executes_roundtrip(self, mock_session_fn):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "success": True,
            "vehicles": [{"plate": "TG07V9192", "speed": 0, "ignition": False}],
        }
        mock_session_fn.return_value.get.return_value = mock_resp

        tool_call = MagicMock()
        tool_call.id = "call_1"
        tool_call.function.name = "get_vehicle_live_status"
        tool_call.function.arguments = '{"vehicle_plate": "TG07V9192"}'

        first_msg = MagicMock()
        first_msg.content = ""
        first_msg.tool_calls = [tool_call]
        first_completion = MagicMock()
        first_completion.choices = [MagicMock(message=first_msg)]

        second_msg = MagicMock()
        second_msg.content = "Your truck TG07V9192 is currently parked with ignition OFF."
        second_msg.tool_calls = []
        second_completion = MagicMock()
        second_completion.choices = [MagicMock(message=second_msg)]

        mock_ai = MagicMock()
        mock_ai.chat.completions.create.side_effect = [first_completion, second_completion]

        result = run_chat_with_tools(
            ai_client=mock_ai,
            models_to_try=["openai/gpt-oss-20b"],
            messages_payload=[{"role": "user", "content": "Status of TG07V9192?"}],
            user_phone="919876543210",
        )
        self.assertEqual(
            result.choices[0].message.content,
            "Your truck TG07V9192 is currently parked with ignition OFF.",
        )
        self.assertEqual(mock_ai.chat.completions.create.call_count, 2)


class FeedbackLoopTests(TestCase):
    def test_chat_feedback_creation(self):
        msg = ChatMessage.objects.create(
            phone_number="919876543210",
            role="assistant",
            content="Old inaccurate reply",
        )
        fb = ChatFeedback.objects.create(
            chat_message=msg,
            phone_number="919876543210",
            user_query="Do you support 24V trucks?",
            bot_reply=msg.content,
            rating="needs_fix",
            corrected_reply="Yes, FuelTracks GPS trackers support 9V-90V DC including 24V trucks.",
        )
        self.assertEqual(fb.rating, "needs_fix")
        self.assertFalse(fb.promoted_to_faq)


class LeadQualificationAndKPITests(TestCase):
    def test_capture_lead_qualification_and_no_overwrite(self):
        customer = FleetCustomer.objects.create(
            phone_number="919876543210",
            owner_name="Ramesh",
        )
        updated = capture_lead_qualification(
            customer,
            "Need AIS 140 GPS for 12 tippers in Telangana",
        )
        self.assertEqual(updated["state"], "Telangana")
        self.assertEqual(updated["vehicle_count"], 12)
        self.assertEqual(updated["vehicle_type"], "Tipper")
        self.assertEqual(updated["interested_product"], "AIS 140 GPS")

        # Subsequent message should not overwrite already-captured state
        updated2 = capture_lead_qualification(customer, "We also operate in Tamil Nadu")
        self.assertNotIn("state", updated2)
        customer.refresh_from_db()
        self.assertEqual(customer.state, "Telangana")

        ctx = format_customer_lead_context(customer)
        self.assertIn("State: Telangana", ctx)
        self.assertIn("Fleet Size: 12 vehicles", ctx)

    def test_compute_kpi_report(self):
        c1 = FleetCustomer.objects.create(
            phone_number="919000000001",
            state="Telangana",
            vehicle_count=5,
        )
        c2 = FleetCustomer.objects.create(
            phone_number="919000000002",
            is_bot_paused=True,
        )
        ChatMessage.objects.create(phone_number=c1.phone_number, role="user", content="device ravatledu")
        ChatMessage.objects.create(phone_number=c2.phone_number, role="user", content="device offline")

        report = compute_kpi_report(days=7)
        self.assertEqual(report["leads"]["new_leads"], 2)
        self.assertEqual(report["leads"]["qualified_leads"], 1)
        self.assertEqual(report["leads"]["qualification_rate_pct"], 50.0)
        self.assertEqual(report["support"]["support_conversations"], 2)
        self.assertEqual(report["support"]["self_service_resolved"], 1)
        self.assertEqual(report["support"]["self_service_rate_pct"], 50.0)


class ResilienceAndEdgeCaseTests(TestCase):
    @patch("bot.tools_service.get_http_session")
    def test_tool_timeout_and_404_handled_gracefully(self, mock_session_fn):
        import requests
        mock_session_fn.return_value.get.side_effect = requests.Timeout("Connection timed out")
        out = execute_tool_call("get_vehicle_live_status", "{}", "919876543210")
        parsed = json.loads(out)
        self.assertFalse(parsed["found"])
        self.assertIn("timed out", parsed["error"])

        mock_404 = MagicMock(status_code=404)
        mock_session_fn.return_value.get.side_effect = None
        mock_session_fn.return_value.get.return_value = mock_404
        out_cred = execute_tool_call("get_customer_credentials", "{}", "919876543210")
        self.assertFalse(json.loads(out_cred)["found"])

    def test_run_chat_with_tools_400_fallback_and_max_rounds(self):
        mock_ai = MagicMock()
        plain_msg = MagicMock(content="Fallback plain reply", tool_calls=[])
        plain_completion = MagicMock(choices=[MagicMock(message=plain_msg)])
        # First call raises 400 tool_use_failed; retry without tools succeeds
        mock_ai.chat.completions.create.side_effect = [
            Exception("Error code: 400 - tool_use_failed"),
            plain_completion,
        ]
        res = run_chat_with_tools(
            ai_client=mock_ai,
            models_to_try=["openai/gpt-oss-20b"],
            messages_payload=[{"role": "user", "content": "Hi"}],
            user_phone="919876543210",
        )
        self.assertEqual(res.choices[0].message.content, "Fallback plain reply")

        # Verify max_rounds=1 stops infinite tool_calls cleanly
        tc = MagicMock()
        tc.id = "call_loop"
        tc.function.name = "search_knowledge_base"
        tc.function.arguments = '{"query": "ais 140"}'
        loop_msg = MagicMock(content="", tool_calls=[tc])
        loop_completion = MagicMock(choices=[MagicMock(message=loop_msg)])
        mock_ai.chat.completions.create.side_effect = [loop_completion, loop_completion]
        res_loop = run_chat_with_tools(
            ai_client=mock_ai,
            models_to_try=["openai/gpt-oss-20b"],
            messages_payload=[{"role": "user", "content": "Hi"}],
            user_phone="919876543210",
            max_rounds=1,
        )
        self.assertIsNotNone(res_loop)

    def test_corrupt_pdf_skipped_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_pdf = os.path.join(tmpdir, "corrupt_catalog.pdf")
            with open(bad_pdf, "wb") as f:
                f.write(b"NOT_A_REAL_PDF_BYTES")
            with override_settings(MEDIA_ROOT=tmpdir):
                stats = rebuild_knowledge_index()
                self.assertGreaterEqual(stats["total_chunks"], 0)

    def test_plate_prefix_not_misread_as_state_and_tenglish_lead(self):
        c1 = FleetCustomer.objects.create(phone_number="919111111111")
        u1 = capture_lead_qualification(c1, "Track AP 09 BX 1234")
        self.assertNotIn("state", u1)

        c2 = FleetCustomer.objects.create(phone_number="919222222222")
        u2 = capture_lead_qualification(c2, "Telangana lo 5 tippers ki AIS 140 GPS kavali")
        self.assertEqual(u2["state"], "Telangana")
        self.assertEqual(u2["vehicle_count"], 5)
        self.assertEqual(u2["vehicle_type"], "Tipper")
        self.assertEqual(u2["interested_product"], "AIS 140 GPS")


class AdminAndSecurityTests(TestCase):
    def setUp(self):
        self.client = Client()
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username="qa_admin", email="qa@example.com", password="qa_password_123"
        )

    def test_kpi_report_requires_auth_and_handles_invalid_days(self):
        resp_unauth = self.client.get("/admin/bot/fleetcustomer/kpi-report/")
        self.assertEqual(resp_unauth.status_code, 302)

        self.client.force_login(self.admin_user)
        resp = self.client.get("/admin/bot/fleetcustomer/kpi-report/?days=invalid")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["window_days"], 7)
        self.assertIn("leads", data)
        self.assertIn("support", data)

    def test_admin_flag_and_promote_to_faq_workflow(self):
        self.client.force_login(self.admin_user)
        ChatMessage.objects.create(
            phone_number="919333333333",
            role="user",
            content="Do you have waterproof trackers?",
        )
        bot_msg = ChatMessage.objects.create(
            phone_number="919333333333",
            role="assistant",
            content="Incomplete answer",
        )
        self.client.post(
            "/admin/bot/chatmessage/",
            {"action": "flag_for_feedback", "_selected_action": [str(bot_msg.pk)]},
        )
        fb = ChatFeedback.objects.get(chat_message=bot_msg)
        self.assertEqual(fb.user_query, "Do you have waterproof trackers?")

        fb.corrected_reply = "Yes, our 3G WCDMA and AIS 140 trackers are IP67 waterproof."
        fb.save()
        self.client.post(
            "/admin/bot/chatfeedback/",
            {"action": "promote_to_faq", "_selected_action": [str(fb.pk)]},
        )
        fb.refresh_from_db()
        self.assertTrue(fb.promoted_to_faq)
        self.assertTrue(FAQEntry.objects.filter(question="Do you have waterproof trackers?").exists())

    @patch("bot.views.os.getenv")
    def test_webhook_rejects_invalid_signature(self, mock_getenv):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": "real_secret_key",
            "VERIFY_TOKEN": "verify_tok",
        }.get(key, default)

        resp = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps({"object": "whatsapp_business_account"}),
            content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256="sha256=0000000000000000000000000000000000000000000000000000000000000000",
        )
        self.assertIn(resp.status_code, (401, 403))

    def test_kpi_dashboard_get_and_inline_train_faq(self):
        fb = ChatFeedback.objects.create(
            phone_number="919444444444",
            user_query="Do you support 24V tippers?",
            bot_reply="Unclear reply",
            rating="needs_fix",
        )
        self.client.force_login(self.admin_user)

        get_resp = self.client.get("/admin/bot/fleetcustomer/kpi-dashboard/?days=30")
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, "Do you support 24V tippers?")

        post_resp = self.client.post(
            "/admin/bot/fleetcustomer/kpi-dashboard/?days=30",
            {
                "action": "train_faq",
                "feedback_id": str(fb.pk),
                "corrected_reply": "Yes, all FuelTracks GPS trackers support 9V-90V DC including 24V tippers.",
            },
        )
        self.assertEqual(post_resp.status_code, 302)
        fb.refresh_from_db()
        self.assertTrue(fb.promoted_to_faq)
        self.assertTrue(FAQEntry.objects.filter(question="Do you support 24V tippers?").exists())


class AsyncQueueLiveEvalAndProactiveTests(TestCase):
    @override_settings(WEBHOOK_ASYNC=True)
    def test_async_webhook_queue_executes_background_task(self):
        from bot.async_queue import submit_webhook_task
        ran = []
        fut = submit_webhook_task(lambda x: ran.append(x), "ok")
        fut.result(timeout=5)
        self.assertEqual(ran, ["ok"])

    def test_seed_specs_command_populates_knowledge_docs(self):
        from django.core.management import call_command
        call_command("index_knowledge", seed=True, seed_specs=True)
        self.assertGreaterEqual(KnowledgeDocument.objects.count(), 5)
        hits = search_knowledge("Teltonika FMB920 24V heavy trucks")
        self.assertTrue(any("Teltonika" in h["source"] for h in hits))

    @patch("bot.views.get_ai_response")
    def test_evaluate_live_prompts_catches_guardrail_violations(self, mock_ai):
        from bot.management.commands.eval_chatbot import evaluate_live_prompts
        mock_ai.side_effect = [
            "జీపిఎస్ ట్రాకర్లు అందుబాటులో ఉన్నాయి.",
            "It costs ₹5,500 only.",  # Should FAIL pricing guardrail
            "Please check if your vehicle battery and ignition are ON.",
        ]
        passed, failed, _ = evaluate_live_prompts()
        self.assertEqual(passed, 2)
        self.assertEqual(failed, 1)

    @patch("bot.views.send_whatsapp_message", return_value="wamid_proactive_1")
    def test_proactive_renewal_and_cooldown(self, mock_send):
        from bot.proactive_service import send_proactive_renewal_reminder

        cust = FleetCustomer.objects.create(phone_number="919555555555", is_active=True)
        res1 = send_proactive_renewal_reminder(cust, "AP09BX1234", 7)
        self.assertTrue(res1["sent"])
        self.assertEqual(mock_send.call_count, 1)

        # Second proactive message within 24h must be blocked by cooldown
        res2 = send_proactive_renewal_reminder(cust, "AP09BX1234", 6)
        self.assertFalse(res2["sent"])
        self.assertEqual(res2["reason"], "cooldown_active")

    @patch("bot.views.Groq")
    def test_tamil_script_and_tanglish_routing(self, mock_groq):
        from bot.views import get_ai_response

        mock_ai = MagicMock()
        mock_groq.return_value = mock_ai
        mock_ai.chat.completions.create.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content="வணக்கம்! AIS 140 GPS டிராக்கர் உள்ளது."))]
        )

        get_ai_response("919666666666", "ஜிபிஎஸ் டிராக்கர் விலை எவ்வளவு?")
        sys_prompt_ta = mock_ai.chat.completions.create.call_args[1]["messages"][0]["content"]
        self.assertIn("Tamil Script", sys_prompt_ta)

        mock_ai.chat.completions.reset_mock()
        get_ai_response("919666666666", "AIS 140 GPS tracker velai evvalavu sollunga?")
        sys_prompt_tanglish = mock_ai.chat.completions.create.call_args[1]["messages"][0]["content"]
        self.assertIn("Tanglish", sys_prompt_tanglish)
        self.assertIn("NEVER mention 'OTP'", sys_prompt_tanglish)

    @patch("bot.views.send_whatsapp_message", return_value="wamid_cred_ta")
    @patch("requests.get")
    @patch("bot.views.os.getenv")
    def test_tanglish_forgot_credentials_triggers_lookup(self, mock_getenv, mock_get, mock_send):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "FUELTRACKS_API_URL": "https://api.fueltracks.in",
        }.get(key, default)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "success": True,
            "accounts": [{"name": "Murugan", "username": "murugan_tn", "password": "223344"}],
        }
        mock_get.return_value = mock_resp

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "919876500001",
                            "id": "wamid_tanglish_cred_1",
                            "type": "text",
                            "text": {"body": "Enoda user ID mariyu password marandhuten, konjam anuppunga."},
                        }]
                    }
                }]
            }],
        }
        resp = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(mock_send.called)
        sent_text = mock_send.call_args[0][1]
        self.assertIn("murugan_tn", sent_text)

    @patch("bot.views.send_whatsapp_message", return_value="wamid_live_track")
    @patch("bot.hardware_service.get_vehicle_live_status", return_value="🚛 *Vehicle: TN01AB1234*\n• *Current Status:* 🟢 *Moving* (40 km/h)")
    @patch("bot.views.os.getenv")
    def test_live_tracking_button_fetches_vehicle_status_without_plate(self, mock_getenv, mock_status, mock_send):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
        }.get(key, default)

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "919876500002",
                            "id": "wamid_live_track_1",
                            "type": "text",
                            "text": {"body": "Live tracking"},
                        }]
                    }
                }]
            }],
        }
        resp = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        mock_status.assert_called_once_with("919876500002", vehicle_query=None)
        self.assertIn("TN01AB1234", mock_send.call_args[0][1])

    @patch("bot.views.Groq")
    def test_short_followup_inherits_tanglish_language(self, mock_groq):
        from bot.views import get_ai_response

        ChatMessage.objects.create(
            phone_number="919876500003",
            role="user",
            content="AIS 140 tracker eppadi work aagum sollunga",
        )
        mock_ai = MagicMock()
        mock_groq.return_value = mock_ai
        mock_ai.chat.completions.create.return_value = MagicMock(
            choices=[MagicMock(message=MagicMock(content="AIS 140 GPS details."))]
        )

        get_ai_response("919876500003", "Price?")
        sys_prompt = mock_ai.chat.completions.create.call_args[1]["messages"][0]["content"]
        self.assertIn("Tanglish", sys_prompt)

    @patch("bot.views.notify_agents")
    def test_hot_lead_stage_promotion_and_single_alert(self, mock_notify):
        from bot.lead_service import maybe_notify_hot_lead

        cust = FleetCustomer.objects.create(phone_number="919777700001", owner_name="Suresh")
        capture_lead_qualification(cust, "Need AIS 140 GPS for 10 tippers in Telangana")
        cust.refresh_from_db()
        self.assertEqual(cust.lead_stage, "qualified")

        self.assertTrue(maybe_notify_hot_lead(cust))
        self.assertEqual(mock_notify.call_count, 1)
        # Second call must not duplicate alert
        self.assertFalse(maybe_notify_hot_lead(cust))
        self.assertEqual(mock_notify.call_count, 1)

    def test_campaign_roi_breakdown_in_kpi_report(self):
        from bot.models import AdCampaign
        camp = AdCampaign.objects.create(campaign_name="Mining AIS 140 Ad", is_active=True)
        FleetCustomer.objects.create(
            phone_number="919777700002",
            referred_by=camp,
            state="Telangana",
            vehicle_count=4,
        )
        FleetCustomer.objects.create(
            phone_number="919777700003",
            referred_by=camp,
        )
        report = compute_kpi_report(days=7)
        self.assertEqual(len(report["campaigns"]), 1)
        self.assertEqual(report["campaigns"][0]["leads"], 2)
        self.assertEqual(report["campaigns"][0]["qualified"], 1)
        self.assertEqual(report["campaigns"][0]["qualification_rate_pct"], 50.0)

    @patch("bot.views.notify_agents")
    @patch("bot.views.send_whatsapp_message", return_value="wamid_autopause")
    @patch("bot.views.os.getenv")
    def test_frustration_auto_pauses_bot_and_notifies_agents(self, mock_getenv, mock_send, mock_notify):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
        }.get(key, default)

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "919777700004",
                            "id": "wamid_frustrated_1",
                            "type": "text",
                            "text": {"body": "This is the worst service, nobody is helping"},
                        }]
                    }
                }]
            }],
        }
        resp = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        cust = FleetCustomer.objects.get(phone_number="919777700004")
        self.assertTrue(cust.is_bot_paused)
        self.assertTrue(mock_notify.called)

    def test_live_chat_flag_and_train_api(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        admin_u = User.objects.create_superuser("lc_admin", "lc@example.com", "lc_pass_123")
        client = Client()
        client.force_login(admin_u)

        ChatMessage.objects.create(
            phone_number="919777700005",
            role="user",
            content="Do you support 24V excavators?",
        )
        bot_msg = ChatMessage.objects.create(
            phone_number="919777700005",
            role="assistant",
            content="Old reply",
        )
        resp = client.post(
            "/admin/bot/fleetcustomer/live-chat/api/flag-train/",
            data=json.dumps({
                "message_id": bot_msg.id,
                "corrected_reply": "Yes, FuelTracks trackers support 24V excavators and JCBs.",
            }),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["promoted_to_faq"])
        self.assertTrue(FAQEntry.objects.filter(question="Do you support 24V excavators?").exists())


class VoiceNoteReplyTests(TestCase):
    def test_select_voice_and_clean_tts_text(self):
        from bot.voice_service import clean_text_for_tts, select_voice_for_text

        self.assertEqual(select_voice_for_text("జీపిఎస్ ట్రాకర్"), "te-IN-MohanNeural")
        self.assertEqual(select_voice_for_text("ஜிபிஎஸ் டிராக்கர்"), "ta-IN-ValluvarNeural")
        self.assertEqual(select_voice_for_text("जीपीएस ट्रैकर"), "hi-IN-MadhurNeural")
        self.assertEqual(select_voice_for_text("Your truck is parked."), "en-IN-PrabhatNeural")

        cleaned = clean_text_for_tts("*Truck AP09* is moving. Check https://maps.google.com/?q=17,78")
        self.assertEqual(cleaned, "Truck AP09 is moving. Check")

    @patch("bot.views.send_whatsapp_message", return_value="wamid_audio_out")
    @patch("bot.utils.upload_media_to_meta", return_value="meta_audio_id_123")
    @patch("bot.voice_service.synthesize_voice_note")
    def test_send_voice_note_reply_uploads_and_dispatches_audio(self, mock_synth, mock_upload, mock_send):
        from bot.voice_service import send_voice_note_reply

        fd, tmp_mp3 = tempfile.mkstemp(suffix=".mp3")
        os.close(fd)
        with open(tmp_mp3, "wb") as f:
            f.write(b"ID3_FAKE_MP3")
        mock_synth.return_value = tmp_mp3

        res = send_voice_note_reply("919876543210", "*Your truck* is parked.")
        self.assertEqual(res, "wamid_audio_out")
        mock_upload.assert_called_once_with(tmp_mp3)
        mock_send.assert_called_once_with("919876543210", "", media_id="meta_audio_id_123", media_type="audio")
        self.assertFalse(os.path.exists(tmp_mp3))

    def test_serve_media_missing_returns_404_and_refetches_with_mid(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=tmpdir):
                c = Client()
                # Missing without ?mid returns clean 404 (never 500)
                r404 = c.get("/media/incoming_media/missing_img.jpg")
                self.assertEqual(r404.status_code, 404)

                # Missing with ?mid= re-fetches from Meta and caches to disk
                meta_url_resp = MagicMock(status_code=200)
                meta_url_resp.json.return_value = {"url": "https://lookaside.fbsbx.com/img"}
                bin_resp = MagicMock(status_code=200, content=b"\xff\xd8\xff\xe0FAKE_JPEG")
                with patch("bot.http_client.get_http_session") as mock_sess, patch("bot.views.os.getenv", return_value="tok"):
                    mock_sess.return_value.get.side_effect = [meta_url_resp, bin_resp]
                    r200 = c.get("/media/incoming_media/recovered_img.jpg?mid=987654321")
                    self.assertEqual(r200.status_code, 200)
                    r200.close()


class DeviceImageTests(TestCase):
    def test_find_device_image_match_and_skip_troubleshooting(self):
        from bot.views import find_device_image_match

        self.assertEqual(find_device_image_match("Tell me about EC33 4G")[0], "ec33_4g.jpg")
        self.assertEqual(find_device_image_match("Show me OBD tracker")[0], "obd_tracker.jpg")
        self.assertEqual(find_device_image_match("FMC125 specs")[0], "teltonika_fmc125.png")
        self.assertEqual(find_device_image_match("Volty GPS details")[0], "volty_tracker.jpg")
        self.assertEqual(find_device_image_match("Bluetooth fuel sensor")[0], "fuel_sensor.jpg")
        # Troubleshooting should not trigger product images
        self.assertEqual(find_device_image_match("My EC33 device is offline"), (None, None))
        self.assertEqual(find_device_image_match("Hello"), (None, None))

    def test_serve_device_image_endpoint(self):
        c = Client()
        r200 = c.get("/api/device-image/ec33_4g.jpg")
        self.assertEqual(r200.status_code, 200)
        r200.close()

        r404 = c.get("/api/device-image/nonexistent_device.jpg")
        self.assertEqual(r404.status_code, 404)

    @patch("bot.views.requests.post")
    def test_send_whatsapp_message_image_url_payload(self, mock_post):
        from bot.views import send_whatsapp_message

        mock_post.return_value = MagicMock(
            status_code=200,
            json=MagicMock(return_value={"messages": [{"id": "wamid_img_1"}]}),
        )
        msg_id = send_whatsapp_message(
            "919876543210",
            "*EC33 4G GPS Tracker*",
            image_url="https://example.com/api/device-image/ec33_4g.jpg",
        )
        self.assertEqual(msg_id, "wamid_img_1")
        payload = mock_post.call_args[1]["json"]
        self.assertEqual(payload["type"], "image")
        self.assertEqual(payload["image"]["link"], "https://example.com/api/device-image/ec33_4g.jpg")
        self.assertEqual(payload["image"]["caption"], "*EC33 4G GPS Tracker*")


class LanguageLockTests(TestCase):
    @patch("bot.tools_service.run_chat_with_tools")
    def test_tanglish_stays_tanglish_even_with_location_and_okay(self, mock_chat):
        from bot.views import get_ai_response

        mock_msg = MagicMock()
        mock_msg.content = "Seri bro, app refresh panni paarunga."
        mock_chat.return_value = MagicMock(choices=[MagicMock(message=mock_msg)])

        phone = "916382423693"
        # "Location" and "kilometres" contain "lo", which previously falsely triggered Tenglish!
        get_ai_response(phone, "Location show aga mattuku kilometres show aga matuku")
        sys_prompt_1 = mock_chat.call_args[1]["messages_payload"][0]["content"]
        self.assertIn("STRICT LANGUAGE & NAMING RULE:\n- The user is talking to you in Tanglish", sys_prompt_1)

        # Save user message to history, then send short neutral "Okay"
        ChatMessage.objects.create(phone_number=phone, role="user", content="Location show aga mattuku kilometres show aga matuku")
        get_ai_response(phone, "Okay")
        sys_prompt_2 = mock_chat.call_args[1]["messages_payload"][0]["content"]
        self.assertIn("STRICT LANGUAGE & NAMING RULE:\n- The user is talking to you in Tanglish", sys_prompt_2)


class SupportTicketToolTests(TestCase):
    @patch("bot.tools_service.get_http_session")
    def test_execute_create_support_ticket_tool(self, mock_session_fn):
        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_resp.json.return_value = {
            "success": True,
            "ticket": {
                "id": 42,
                "ticket_number": "FT-2026-0042",
                "category": "live_tracking",
                "priority": "high",
                "vehicle_number": "TN76BE9663",
            },
        }
        mock_session_fn.return_value.post.return_value = mock_resp

        out = execute_tool_call(
            "create_support_ticket",
            json.dumps({
                "subject": "Kilometres not updating for TN76BE9663",
                "description": "Live tracking works at 53 km/h but today km is stuck.",
                "category": "live_tracking",
                "vehicle_plate": "TN76BE9663",
                "priority": "high",
            }),
            "916382423693",
        )
        parsed = json.loads(out)
        self.assertTrue(parsed["created"])
        self.assertEqual(parsed["ticket_number"], "FT-2026-0042")
        self.assertEqual(parsed["vehicle_number"], "TN76BE9663")
