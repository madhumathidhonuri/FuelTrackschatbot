from django.test import TestCase, TransactionTestCase, Client
from unittest.mock import patch, MagicMock
from django.urls import reverse
from bot.models import FleetCustomer, ChatMessage, AdCampaign, WhatsAppTemplate, AgentNotificationLog
from bot.views import AGENT_NOTIFY_PHONES
import json
import os
from django.conf import settings
settings.DISABLE_INCOMING_NOTIFICATIONS = True


class WebhookTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Clean database state before test
        FleetCustomer.objects.all().delete()
        ChatMessage.objects.all().delete()

        # Create standard customer
        self.customer = FleetCustomer.objects.create(
            phone_number="1234567890",
            owner_name="Test Customer",
            is_active=True
        )

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_ais_140_query(self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check and set API keys/vars
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client completion responses
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is some info about AIS 140 tracker."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing an AIS 140 query
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_ais_140",
                                        "type": "text",
                                        "text": {"body": "Can you tell me about the AIS 140 GPS tracker?"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect 2 calls: one for the AI text explanation, and one for the
        # catalog document.
        self.assertEqual(mock_post.call_count, 2)

        # Verify AI explanation sent
        _, kwargs_explanation = mock_post.call_args_list[0]
        self.assertEqual(kwargs_explanation["json"]["type"], "text")
        self.assertEqual(
            kwargs_explanation["json"]["text"]["body"],
            "Here is some info about AIS 140 tracker.")

        # Verify AIS 140 Catalog sent
        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "AIS_140_GPS_Tracker_Catalog.pdf")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["caption"],
            "Here is the AIS 140 GPS Tracker Catalog: 📄")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_dynamic_phone_number_routing(
            self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check and set API keys/vars
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client completion responses
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(message=MagicMock(content="Dynamic phone test reply."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing an incoming message with specific
        # metadata.phone_number_id
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {
                                    "display_phone_number": "917337433356",
                                    "phone_number_id": "112310527583236"
                                },
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_dynamic_test",
                                        "type": "text",
                                        "text": {"body": "Hello"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # Verify mock_post was called with the dynamic phone number ID in URL
        self.assertGreater(mock_post.call_count, 0)
        args, _ = mock_post.call_args_list[0]
        url = args[0]
        self.assertIn("112310527583236", url)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_fuel_monitoring_query(
            self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client completion responses
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is some info about our Smart Fuel monitoring sensor."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing a fuel sensor query
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_fuel_sensor",
                                        "type": "text",
                                        "text": {"body": "How does the fuel monitoring sensor work?"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect 2 calls: one for the AI text explanation, and one for the
        # catalog document.
        self.assertEqual(mock_post.call_count, 2)

        # Verify AI explanation sent
        _, kwargs_explanation = mock_post.call_args_list[0]
        self.assertEqual(kwargs_explanation["json"]["type"], "text")
        self.assertEqual(
            kwargs_explanation["json"]["text"]["body"],
            "Here is some info about our Smart Fuel monitoring sensor.")

        # Verify Fuel Monitoring Catalog sent
        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Smart_Fuel_Monitoring_Catalog.pdf")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["caption"],
            "Here is the Smart Fuel Monitoring Catalog: 📄")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_general_query(self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client completion responses
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Hello! How can I help you today?"))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing a general query (no specific device keywords)
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_general",
                                        "type": "text",
                                        "text": {"body": "Hello"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect only 1 call for the general message reply, and NO catalogs.
        self.assertEqual(mock_post.call_count, 1)
        _, kwargs_explanation = mock_post.call_args_list[0]
        self.assertEqual(kwargs_explanation["json"]["type"], "text")
        self.assertEqual(
            kwargs_explanation["json"]["text"]["body"],
            "Hello! How can I help you today?")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_location_tracker_telugu_query_bypass(
            self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client completion responses
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="అవును, మేము ప్రభుత్వ ఆమోదం పొందిన లొకేషన్ ట్రాకర్లను అందిస్తాము."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing "గవర్నమెంట్ ఆమోదించిన లొకేషన్ ట్రాకర్లు లభిస్తాయా?" (Do you get government-approved location trackers?)
        # It contains "లొకేషన్" (which triggers location) but also "ట్రాకర్లు"
        # (device trigger), so it should bypass office location pin!
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_bypass",
                                        "type": "text",
                                        "text": {"body": "గవర్నమెంట్ ఆమోదించిన లొకేషన్ ట్రాకర్లు లభిస్తాయా?"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect 2 calls: one for AI explanation and one for the AIS 140 catalog PDF.
        # It should NOT send the office location coordinate map pin!
        self.assertEqual(mock_post.call_count, 2)

        # Verify AI explanation sent (Telugu)
        _, kwargs_explanation = mock_post.call_args_list[0]
        self.assertEqual(kwargs_explanation["json"]["type"], "text")
        self.assertEqual(
            kwargs_explanation["json"]["text"]["body"],
            "అవును, మేము ప్రభుత్వ ఆమోదం పొందిన లొకేషన్ ట్రాకర్లను అందిస్తాము.")

        # Verify AIS 140 Catalog sent (Telugu caption because of Telugu script
        # in user query)
        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "AIS_140_GPS_Tracker_Catalog.pdf")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["caption"],
            "ఇదిగోండి AIS 140 GPS ట్రాకర్ కేటలాగ్: 📄")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_gratitude_query(self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client completion responses
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Thank you for contacting Fuel Tracks Technologies, Test Customer garu. Have a great day ahead!"))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing "Thank you"
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_gratitude",
                                        "type": "text",
                                        "text": {"body": "Thank you"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect only 1 call for the polite closing message reply, and NO
        # off-topic redirect or catalogs.
        self.assertEqual(mock_post.call_count, 1)
        _, kwargs_explanation = mock_post.call_args_list[0]
        self.assertEqual(kwargs_explanation["json"]["type"], "text")
        self.assertEqual(
            kwargs_explanation["json"]["text"]["body"],
            "Thank you for contacting Fuel Tracks Technologies, Test Customer garu. Have a great day ahead!")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_contact_hijack_how_can_i_contact(
            self, mock_getenv, mock_groq, mock_post):
        # Prevent signature check
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing "How can I contact"
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_contact_hijack",
                                        "type": "text",
                                        "text": {"body": "How can I contact"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # We expect calls: one for contact_reply to customer, and for agent notifications.
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))

        _, kwargs_intro = mock_post.call_args_list[0]
        self.assertEqual(kwargs_intro["json"]["type"], "text")
        self.assertIn(
            "Technical Sales Expert",
            kwargs_intro["json"]["text"]["body"])

        called_numbers = [call[1]["json"]["to"] for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_contact_hijack_talk_to_sales(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing "Talk to sales"
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_talk_to_sales",
                                        "type": "text",
                                        "text": {"body": "Talk to sales"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # We expect calls: one for contact_reply to customer, and for agent notifications.
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))
        _, kwargs_intro = mock_post.call_args_list[0]
        self.assertEqual(kwargs_intro["json"]["type"], "text")
        self.assertIn(
            "Technical Sales Expert",
            kwargs_intro["json"]["text"]["body"])

        called_numbers = [call[1]["json"]["to"] for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_contact_hijack_during_name_flow(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        new_phone = "9876543219"

        # 1. First send "Hello" to initiate the name flow and trigger the name
        # prompt
        payload_1 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_1", "type": "text", "text": {"body": "Hello"}}]}}]}]
        }
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_1),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_post.call_count, 2)

        # Reset mock
        mock_post.reset_mock()

        # 2. Second send "I want to contact sales" - this should bypass the
        # name flow and directly return the contact card
        payload_2 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_2", "type": "text", "text": {"body": "I want to contact sales"}}]}}]}]
        }
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_2),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # We expect calls: contact_reply and agent notifications
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))
        _, kwargs_intro = mock_post.call_args_list[0]
        self.assertEqual(kwargs_intro["json"]["type"], "text")
        self.assertIn(
            "Technical Sales Expert",
            kwargs_intro["json"]["text"]["body"])

        called_numbers = [call[1]["json"]["to"] for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_ask_name_flow(self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Use a new phone number that doesn't exist in database
        new_phone = "9876543210"

        # 1. First message should trigger name request
        payload_1 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_1", "type": "text", "text": {"body": "Hello"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_1),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_post.call_count, 2)

        # First call is the interactive welcome menu
        _, kwargs_welcome = mock_post.call_args_list[0]
        self.assertEqual(kwargs_welcome["json"]["type"], "interactive")
        self.assertEqual(
            kwargs_welcome["json"]["interactive"]["type"],
            "button")

        # Second call is the text prompt asking for the name
        _, kwargs_name_req = mock_post.call_args_list[1]
        self.assertEqual(kwargs_name_req["json"]["type"], "text")
        self.assertIn(
            "May I know your name, please?",
            kwargs_name_req["json"]["text"]["body"])

        # Reset mocks
        mock_post.reset_mock()
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        # Mock details extraction to return Madhu
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content='{"name": "Madhu", "truck_number": null}'))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # 2. Second message giving name should set it and show welcome menu
        # with buttons
        payload_2 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_2", "type": "text", "text": {"body": "Madhu"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_2),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Verify customer's name is saved
        customer = FleetCustomer.objects.get(phone_number="91" + new_phone)
        self.assertEqual(customer.owner_name, "Madhu")

        # Verify friendly text reply was sent
        self.assertEqual(mock_post.call_count, 1)
        _, kwargs_reply = mock_post.call_args_list[0]
        self.assertEqual(kwargs_reply["json"]["type"], "text")
        self.assertIn(
            "Thank you, Madhu garu!",
            kwargs_reply["json"]["text"]["body"])

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_general_products_catalog(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here are our products: AIS 140 GPS tracker and Smart Fuel Monitoring."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload asking "What are your products"
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_general_products",
                                        "type": "text",
                                        "text": {"body": "What are your products"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect 2 calls: AI response (text) and the general catalog
        # (document)
        self.assertEqual(mock_post.call_count, 2)

        _, kwargs_explanation = mock_post.call_args_list[0]
        self.assertEqual(kwargs_explanation["json"]["type"], "text")
        self.assertEqual(
            kwargs_explanation["json"]["text"]["body"],
            "Here are our products: AIS 140 GPS tracker and Smart Fuel Monitoring.")

        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Fuel_Tracks_Catalog.pdf")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_multiline_button_reply(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing a copy-pasted/forwarded welcome menu button
        # click (with "Products")
        multiline_body = (
            "Welcome to Fuel Tracks Technologies Private Limited! \n\n"
            "We are India's trusted provider of high-end GPS Tracking Systems, "
            "AIS 140 Certified Devices, and Smart Fuel Monitoring Solutions.\n\n"
            "How can we help your business today? Select an option below:\n"
            "Products"
        )
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_multiline_button",
                                        "type": "text",
                                        "text": {"body": multiline_body}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # We expect 1 call: sending the main Fuel Tracks Catalog PDF
        self.assertEqual(mock_post.call_count, 1)

        _, kwargs_catalog = mock_post.call_args_list[0]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Fuel_Tracks_Catalog.pdf")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["caption"],
            "Here is our official Fuel Tracks Product Catalog Guide! 📄")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_device_catalog_match_direct(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_chat = mock_groq.return_value.chat.completions.create
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(
                message=MagicMock(
                    content="We have the Teltonika FMB120 which is an AIS 140 certified GPS tracker."))
        ]
        mock_chat.return_value = mock_response

        mock_post_resp = MagicMock()
        mock_post_resp.status_code = 200
        mock_post_resp.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_post_resp

        # Set customer name first so it doesn't prompt for name
        self.customer.owner_name = "Test User"
        self.customer.save()

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_direct_device",
                                        "type": "text",
                                        "text": {"body": "Teltonika FMB120"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # We expect 2 calls: AI response (text) and catalog (document)
        self.assertEqual(mock_post.call_count, 2)
        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "AIS_140_GPS_Tracker_Catalog.pdf")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_device_catalog_match_history(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_chat = mock_groq.return_value.chat.completions.create

        mock_response_1 = MagicMock()
        mock_response_1.choices = [
            MagicMock(
                message=MagicMock(
                    content="We have the solar security camera with high resolution."))
        ]

        mock_response_2 = MagicMock()
        mock_response_2.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is the PDF for the solar camera."))
        ]

        mock_chat.side_effect = [mock_response_1, mock_response_2]

        mock_post_resp = MagicMock()
        mock_post_resp.status_code = 200
        mock_post_resp.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_post_resp

        # Set customer name and truck number first to bypass details extraction
        self.customer.owner_name = "Test User"
        self.customer.truck_number = "TS09EX1234"
        self.customer.save()

        # 1. Send first message discussing solar camera
        payload_1 = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_history_1",
                                        "type": "text",
                                        "text": {"body": "Tell me about the solar camera"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_1),
            content_type="application/json")

        # 2. Send generic "Send pdf" message
        mock_post.reset_mock()
        payload_2 = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_history_2",
                                        "type": "text",
                                        "text": {"body": "Send pdf"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_2),
            content_type="application/json")
        self.assertEqual(response.status_code, 200)

        # The generic query should result in sending Solar_Cam_Catalog.pdf
        # based on history
        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Solar_Cam_Catalog.pdf")

    def test_export_customers_excel(self):
        # Create some test customers
        FleetCustomer.objects.all().delete()
        FleetCustomer.objects.create(
            phone_number="919000666914",
            owner_name="Ravi Teja",
            truck_number="TS09EX1234",
            is_active=True)
        FleetCustomer.objects.create(
            phone_number="919999999999",
            owner_name="Suresh Kumar",
            truck_number=None,
            is_active=False)

        from django.contrib.auth import get_user_model
        User = get_user_model()
        user, _ = User.objects.get_or_create(
            username="test_exporter",
            defaults={"is_staff": True, "is_superuser": True}
        )
        self.client.force_login(user)
        response = self.client.get(reverse("export_customers_excel"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn(
            'attachment; filename="customers.csv"',
            response['Content-Disposition'])

        # Decode the CSV content
        content = response.content.decode('utf-8')

        # Check that it starts with the BOM and contains the correct headers
        # and content
        self.assertTrue(content.startswith('\ufeff'))

        # Strip BOM for easier checking
        clean_content = content.lstrip('\ufeff')

        # Split rows
        import csv
        import io
        reader = csv.reader(io.StringIO(clean_content))
        rows = list(reader)

        self.assertEqual(len(rows), 3)  # Header + 2 data rows
        self.assertEqual(rows[0],
                         ['Phone Number',
                          'Customer Name',
                          'Truck Number',
                          'Is Active',
                          'Date Created'])

        # Find which row is Suresh and which is Ravi
        suresh_row = next(r for r in rows if r[0] == '="919999999999"')
        ravi_row = next(r for r in rows if r[0] == '="919000666914"')

        self.assertEqual(suresh_row[1], "Suresh Kumar")
        self.assertEqual(suresh_row[2], "")
        self.assertEqual(suresh_row[3], "No")

        self.assertEqual(ravi_row[1], "Ravi Teja")
        self.assertEqual(ravi_row[2], "TS09EX1234")
        self.assertEqual(ravi_row[3], "Yes")

    def test_serve_catalog_success(self):
        for filename in ["Fuel_Tracks_Catalog.pdf", "AIS_140_GPS_Tracker_Catalog.pdf",
                         "Smart_Fuel_Monitoring_Catalog.pdf", "Wifi_Camera_Catalog.pdf",
                         "Solar_Cam_Catalog.pdf", "Dash_Cam_Catalog.pdf", "PTZ_Camera_Catalog.pdf",
                         "Borewell_Rod_Count_Catalog.pdf", "Borewell_RPM_Count_Catalog.pdf",
                         "AC_Temperature_Sensor_Catalog.pdf", "Car_LCD_Monitor_Catalog.pdf",
                         "Relay_Cutoff_Switch_Catalog.pdf"]:
            response = self.client.get(
                reverse(
                    "serve_catalog", kwargs={
                        "filename": filename}))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'application/pdf')

    def test_serve_catalog_not_found(self):
        response = self.client.get(
            reverse(
                "serve_catalog", kwargs={
                    "filename": "non_existent_catalog.pdf"}))
        self.assertEqual(response.status_code, 404)

    def test_serve_catalog_invalid_name(self):
        response = self.client.get(
            reverse(
                "serve_catalog", kwargs={
                    "filename": "invalid_file_name.txt"}))
        self.assertEqual(response.status_code, 404)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_camera_query(self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is some info about the Wifi Camera."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_camera",
                                        "type": "text",
                                        "text": {"body": "Tell me about the wifi camera"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_post.call_count, 2)

        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Wifi_Camera_Catalog.pdf")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_borewell_query(self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is some info about the Borewell Rod count."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_borewell",
                                        "type": "text",
                                        "text": {"body": "borewell rod count solution"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_post.call_count, 2)

        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Borewell_Rod_Count_Catalog.pdf")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_webhook_accessory_query(self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is some info about AC Temperature sensor."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_accessory",
                                        "type": "text",
                                        "text": {"body": "what about ac temperature sensor"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_post.call_count, 2)

        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "AC_Temperature_Sensor_Catalog.pdf")


class ExcelUploadAndBroadcastTests(TransactionTestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.admin_user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='password123'
        )
        self.client.login(username='admin', password='password123')
        FleetCustomer.objects.all().delete()

    def test_parse_csv(self):
        import io
        from bot.utils import parse_excel_or_csv
        csv_data = "Phone Number,Customer Name,Truck Number,Is Active\n918888888888,John Doe,TRUCK123,yes\n917777777777,Jane Smith,TRUCK456,no\n"
        csv_file = io.StringIO(csv_data)
        parsed = parse_excel_or_csv(csv_file, filename="test.csv")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]['phone_number'], '918888888888')
        self.assertEqual(parsed[0]['owner_name'], 'John Doe')
        self.assertEqual(parsed[0]['truck_number'], 'TRUCK123')
        self.assertTrue(parsed[0]['is_active'])

        self.assertEqual(parsed[1]['phone_number'], '917777777777')
        self.assertEqual(parsed[1]['owner_name'], 'Jane Smith')
        self.assertEqual(parsed[1]['truck_number'], 'TRUCK456')
        self.assertFalse(parsed[1]['is_active'])

    def test_parse_excel(self):
        import io
        import pandas as pd
        from bot.utils import parse_excel_or_csv
        df = pd.DataFrame({
            'Phone Number': ['916666666666', '915555555555'],
            'Customer Name': ['Bob Ross', 'Alice Cooper'],
            'Truck Number': ['TRUCK789', None],
            'Is Active': ['yes', 'no']
        })
        excel_io = io.BytesIO()
        df.to_excel(excel_io, index=False)
        excel_io.seek(0)
        parsed = parse_excel_or_csv(excel_io, filename="test.xlsx")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]['phone_number'], '916666666666')
        self.assertEqual(parsed[0]['owner_name'], 'Bob Ross')
        self.assertEqual(parsed[0]['truck_number'], 'TRUCK789')
        self.assertTrue(parsed[0]['is_active'])

        self.assertEqual(parsed[1]['phone_number'], '915555555555')
        self.assertEqual(parsed[1]['owner_name'], 'Alice Cooper')
        self.assertIsNone(parsed[1]['truck_number'])
        self.assertFalse(parsed[1]['is_active'])

    def test_admin_upload_csv(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        csv_data = "Phone Number,Customer Name,Truck Number,Is Active\n918888888888,John Doe,TRUCK123,yes\n"
        uploaded_file = SimpleUploadedFile(
            "test_list.csv",
            csv_data.encode('utf-8'),
            content_type="text/csv")

        response = self.client.post(
            reverse("admin:bot_fleetcustomer_upload_excel"),
            {"excel_file": uploaded_file}
        )
        # Redirects back to changelist
        self.assertEqual(response.status_code, 302)

        # Verify customer was imported to database
        self.assertTrue(
            FleetCustomer.objects.filter(
                phone_number="918888888888").exists())
        customer = FleetCustomer.objects.get(phone_number="918888888888")
        self.assertEqual(customer.owner_name, "John Doe")
        self.assertEqual(customer.truck_number, "TRUCK123")
        self.assertTrue(customer.is_active)

    @patch("bot.broadcast.requests.post")
    def test_run_massive_broadcast_with_file(self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        from bot.broadcast import run_massive_broadcast

        # Create a CSV file
        csv_data = "Phone Number,Customer Name,Truck Number,Is Active\n914444444444,Target User,TRUCK999,yes\n"
        csv_file_path = "media/test_broadcast_list.csv"
        # Ensure media directory exists
        os.makedirs("media", exist_ok=True)
        with open(csv_file_path, "w") as f:
            f.write(csv_data)

        try:
            # Let's run the broadcast targeting this CSV file
            run_massive_broadcast("hello_world", "en", csv_file_path)

            # Verify the mock post was called once for the customer in the file
            self.assertEqual(mock_post.call_count, 1)
            _, kwargs = mock_post.call_args
            self.assertEqual(kwargs["json"]["to"], "914444444444")
            self.assertEqual(kwargs["json"]["template"]["name"], "hello_world")
        finally:
            if os.path.exists(csv_file_path):
                os.remove(csv_file_path)

    @patch("bot.broadcast.requests.post")
    def test_send_whatsapp_template_en_fallback(self, mock_post):
        from bot.broadcast import send_whatsapp_template
        import copy

        # Define mock responses
        mock_response_fail = MagicMock()
        mock_response_fail.status_code = 404
        mock_response_fail.json.return_value = {
            "error": {
                "message": "(#132001) Template name does not exist in the translation",
                "code": 132001,
                "type": "OAuthException"
            }
        }

        mock_response_success = MagicMock()
        mock_response_success.status_code = 200
        mock_response_success.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response_success.text = '{"success": true}'

        # Capture deep copies of call payloads to avoid mutation-in-place
        # issues in mock call history
        call_payloads = []

        def side_effect(*args, **kwargs):
            call_payloads.append(copy.deepcopy(kwargs.get("json")))
            if len(call_payloads) == 1:
                return mock_response_fail
            return mock_response_success

        mock_post.side_effect = side_effect

        # Call send_whatsapp_template with language_code='en'
        success, error = send_whatsapp_template(
            to_phone="919999999999",
            template_name="gps_tracking_device",
            language_code="en"
        )

        # Verify success and calls
        self.assertTrue(success)
        self.assertIsNone(error)
        self.assertEqual(mock_post.call_count, 2)

        # First call has 'en'
        self.assertEqual(
            call_payloads[0]["template"]["language"]["code"], "en")

        # Second call has 'en_US'
        self.assertEqual(
            call_payloads[1]["template"]["language"]["code"],
            "en_US")


class FacebookAdsIntegrationTests(TestCase):
    def setUp(self):
        self.client = Client()
        AdCampaign.objects.all().delete()
        FleetCustomer.objects.all().delete()
        ChatMessage.objects.all().delete()

        # Create campaigns
        self.campaign_wifi = AdCampaign.objects.create(
            campaign_name="Wifi Camera Promo",
            ad_id="wifi_ad_123",
            headline_keywords="wifi camera, wifi security",
            welcome_message="Hello, welcome to our Wifi Camera ad campaign!",
            custom_system_prompt="Focus on Wifi camera setup and night vision.",
            catalog_file="Wifi_Camera_Catalog.pdf",
            is_active=True
        )

        self.campaign_gps = AdCampaign.objects.create(
            campaign_name="GPS Tracker Promo",
            ad_id="gps_ad_456",
            headline_keywords="gps tracker, location tracker",
            welcome_message="Welcome! Learn about our GPS Trackers.",
            custom_system_prompt="Focus strictly on GPS trackers and government AIS 140 certification.",
            catalog_file="AIS_140_GPS_Tracker_Catalog.pdf",
            is_active=True
        )

    @patch("bot.views.requests.post")
    @patch("bot.views.os.getenv")
    def test_webhook_matches_ad_by_id(self, mock_getenv, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_post_resp = MagicMock(status_code=200)

        mock_post_resp.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}

        mock_post.return_value = mock_post_resp

        # Incoming webhook payload with referral block containing wifi ad ID
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "919999999999",
                            "id": "wamid.referral_id_1",
                            "type": "text",
                            "text": {"body": "Interested in camera"},
                            "referral": {
                                "source_id": "wifi_ad_123",
                                "source_type": "ad",
                                "headline": "High-Quality Wifi Camera",
                                "body": "Protect your assets."
                            }
                        }]
                    }
                }]
            }]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # Verify customer was created and referred_by was set
        customer = FleetCustomer.objects.get(phone_number="919999999999")
        self.assertEqual(customer.referred_by, self.campaign_wifi)

        # We expect 2 calls: 1 for welcome message, 1 for catalog document
        self.assertEqual(mock_post.call_count, 2)

        # Verify welcome message
        _, kwargs_welcome = mock_post.call_args_list[0]
        self.assertEqual(
            kwargs_welcome["json"]["text"]["body"],
            "Hello, welcome to our Wifi Camera ad campaign!")

        # Verify catalog message
        _, kwargs_catalog = mock_post.call_args_list[1]
        self.assertEqual(kwargs_catalog["json"]["type"], "document")
        self.assertEqual(
            kwargs_catalog["json"]["document"]["filename"],
            "Wifi_Camera_Catalog.pdf")

    @patch("bot.views.requests.post")
    @patch("bot.views.os.getenv")
    def test_webhook_matches_ad_by_headline_keywords(
            self, mock_getenv, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_post_resp = MagicMock(status_code=200)

        mock_post_resp.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}

        mock_post.return_value = mock_post_resp

        # Incoming webhook payload with referral block matching keywords
        # (location tracker -> gps)
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918888888888",
                            "id": "wamid.referral_id_2",
                            "type": "text",
                            "text": {"body": "Interested"},
                            "referral": {
                                "source_id": "unknown_ad_id",
                                "source_type": "ad",
                                "headline": "Best Location Tracker",
                                "body": "Realtime updates."
                            }
                        }]
                    }
                }]
            }]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # Verify customer was created and referred_by was set to GPS campaign
        customer = FleetCustomer.objects.get(phone_number="918888888888")
        self.assertEqual(customer.referred_by, self.campaign_gps)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_ai_response_injects_ad_context(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Groq client
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(message=MagicMock(content="Mocked camera reply."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion
        mock_post_resp = MagicMock(status_code=200)
        mock_post_resp.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_post_resp

        # Create a customer already associated with the WiFi camera campaign
        customer = FleetCustomer.objects.create(
            phone_number="917777777777",
            owner_name="Ad Customer",
            referred_by=self.campaign_wifi
        )

        # Customer sends a follow-up message (no referral block in webhook this
        # time)
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "917777777777",
                            "id": "wamid.follow_up_msg",
                            "type": "text",
                            "text": {"body": "Tell me more about it."}
                        }]
                    }
                }]
            }]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)

        # Verify Groq was called
        self.assertTrue(mock_ai_instance.chat.completions.create.called)

        # Verify the custom ad instructions were present in the system prompt
        call_args = mock_ai_instance.chat.completions.create.call_args
        messages_payload = call_args[1]["messages"]
        system_message = next(
            msg for msg in messages_payload if msg["role"] == "system")

        self.assertIn(
            "Focus on Wifi camera setup and night vision.",
            system_message["content"])
        self.assertIn(
            "The customer arrived via the ad campaign: 'Wifi Camera Promo'",
            system_message["content"])


class WhatsAppTemplateSyncTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.admin_user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='password123'
        )
        self.client.login(username='admin', password='password123')
        WhatsAppTemplate.objects.all().delete()

    @patch("bot.admin.requests.get")
    @patch("bot.admin.os.getenv")
    def test_sync_whatsapp_templates_from_meta(self, mock_getenv, mock_get):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_TOKEN": "fake_token",
            "WHATSAPP_BUSINESS_ACCOUNT_ID": "fake_waba_id"
        }.get(key, default)

        # Mock Meta API template response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.json.return_value = {
            "data": [
                {
                    "name": "hello_world",
                    "status": "APPROVED",
                    "category": "UTILITY",
                    "language": "en_US",
                    "components": [{"type": "BODY", "text": "Hello World"}]
                },
                {
                    "name": "gps_tracking_device",
                    "status": "APPROVED",
                    "category": "MARKETING",
                    "language": "en_US",
                    "components": [{"type": "BODY", "text": "AIS 140 tracker details"}]
                },
                {
                    "name": "gps_tracking_device",
                    "status": "APPROVED",
                    "category": "MARKETING",
                    "language": "te",
                    "components": [{"type": "BODY", "text": "AIS 140 tracker details in Telugu"}]
                },
                {
                    "name": "fuel_alert",
                    "status": "APPROVED",
                    "category": "UTILITY",
                    "language": "en_US",
                    "components": [{"type": "BODY", "text": "Fuel drop alert for {{1}}"}]
                },
                {
                    "name": "ais_140_gps_mining_device",
                    "status": "APPROVED",
                    "category": "UTILITY",
                    "language": "en_US",
                    "components": [
                        {"type": "HEADER", "format": "IMAGE"},
                        {"type": "BODY", "text": "Mining details"}
                    ]
                },
                {
                    "name": "pending_template",
                    "status": "PENDING",
                    "category": "UTILITY",
                    "language": "en_US",
                    "components": [{"type": "BODY", "text": "Hello"}]
                }
            ]
        }
        mock_get.return_value = mock_response

        from bot.admin import sync_whatsapp_templates_from_meta
        result = sync_whatsapp_templates_from_meta()

        self.assertIsNotNone(result)
        self.assertIn("hello_world", result)
        self.assertIn("gps_tracking_device", result)
        self.assertIn("fuel_alert", result)
        self.assertIn("ais_140_gps_mining_device", result)
        # Should filter out pending
        self.assertNotIn("pending_template", result)

        self.assertEqual(result["hello_world"], ["en_US"])
        self.assertEqual(result["gps_tracking_device"], ["en_US", "te"])
        self.assertEqual(result["fuel_alert"], ["en_US"])
        self.assertEqual(result["ais_140_gps_mining_device"], ["en_US"])

        # Check DB objects
        t_hello = WhatsAppTemplate.objects.get(template_name="hello_world")
        self.assertFalse(t_hello.has_variables)
        self.assertFalse(t_hello.has_header)
        self.assertEqual(t_hello.header_type, "none")
        self.assertEqual(t_hello.languages, "en_US")

        t_fuel = WhatsAppTemplate.objects.get(template_name="fuel_alert")
        self.assertTrue(t_fuel.has_variables)
        self.assertFalse(t_fuel.has_header)
        self.assertEqual(t_fuel.languages, "en_US")

        t_gps = WhatsAppTemplate.objects.get(
            template_name="gps_tracking_device")
        self.assertFalse(t_gps.has_variables)
        self.assertFalse(t_gps.has_header)
        self.assertEqual(t_gps.languages, "en_US,te")

        t_mining = WhatsAppTemplate.objects.get(
            template_name="ais_140_gps_mining_device")
        self.assertFalse(t_mining.has_variables)
        self.assertTrue(t_mining.has_header)
        self.assertEqual(t_mining.header_type, "image")

    @patch("bot.admin.requests.get")
    @patch("bot.admin.os.getenv")
    def test_broadcast_view_contains_template_mapping(
            self, mock_getenv, mock_get):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_TOKEN": "fake_token",
            "WHATSAPP_BUSINESS_ACCOUNT_ID": "fake_waba_id"
        }.get(key, default)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.json.return_value = {
            "data": [
                {
                    "name": "gps_tracking_device",
                    "status": "APPROVED",
                    "category": "MARKETING",
                    "language": "en_US",
                    "components": []
                }
            ]
        }
        mock_get.return_value = mock_response

        url = reverse("admin:bot_fleetcustomer_broadcast")
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertIn("templates_mapping_json", response.context)

        # Verify custom template and synced templates are in mapping
        mapping = json.loads(response.context["templates_mapping_json"])
        self.assertIn("gps_tracking_device", mapping)
        self.assertEqual(mapping["gps_tracking_device"], ["en_US"])


class WhatsAppTemplateHeaderTests(TestCase):
    def setUp(self):
        WhatsAppTemplate.objects.all().delete()
        # Patch upload_media_to_meta globally for this test suite to avoid real
        # API calls on save()
        self.upload_patcher = patch(
            "bot.utils.upload_media_to_meta",
            return_value="fake_media_id_123")
        self.mock_upload = self.upload_patcher.start()

    def tearDown(self):
        try:
            self.upload_patcher.stop()
        except RuntimeError:
            pass

    @patch("requests.post")
    @patch("bot.utils.os.getenv")
    def test_upload_media_to_meta_success(self, mock_getenv, mock_post):
        # Stop the class-level patcher so we can test the real utility
        self.upload_patcher.stop()
        try:
            mock_getenv.side_effect = lambda key, default=None: {
                "WHATSAPP_TOKEN": "fake_token",
                "PHONE_NUMBER_ID": "fake_phone_id"
            }.get(key, default)

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "messages": [{"id": "fake_msg_id"}], "success": True}
            mock_response.json.return_value = {
                "id": "meta_returned_media_id_999"}
            mock_post.return_value = mock_response

            from bot.utils import upload_media_to_meta
            # Pass a local file path that physically exists
            import sys
            import os
            test_file_path = os.path.abspath(__file__)
            media_id = upload_media_to_meta(test_file_path)

            self.assertEqual(media_id, "meta_returned_media_id_999")
            self.assertEqual(mock_post.call_count, 1)
        finally:
            self.upload_patcher.start()

    @patch("bot.broadcast.requests.post")
    def test_send_whatsapp_template_with_header_media_id(self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.text = '{"success": true}'
        mock_post.return_value = mock_response

        # Create template with header_media_id set
        WhatsAppTemplate.objects.create(
            template_name="ais_140_gps_mining_device",
            description="Mining Device Info",
            has_variables=False,
            has_header=True,
            header_type="image",
            header_media_id="meta_media_id_123",
            languages="en_US"
        )

        from bot.broadcast import send_whatsapp_template
        success, error = send_whatsapp_template(
            to_phone="916281670029",
            template_name="ais_140_gps_mining_device",
            language_code="en_US"
        )

        self.assertTrue(success)
        self.assertEqual(mock_post.call_count, 1)

        _, kwargs = mock_post.call_args
        payload = kwargs["json"]
        self.assertIn("components", payload["template"])
        components = payload["template"]["components"]
        self.assertEqual(components[0]["type"], "header")
        self.assertEqual(components[0]["parameters"][0]["type"], "image")
        self.assertEqual(
            components[0]["parameters"][0]["image"]["id"],
            "meta_media_id_123")
        self.assertNotIn("link", components[0]["parameters"][0]["image"])

    @patch("bot.broadcast.requests.post")
    def test_send_whatsapp_template_with_image_header_url(self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.text = '{"success": true}'
        mock_post.return_value = mock_response

        # Create template with image header using URL and empty media ID
        WhatsAppTemplate.objects.create(
            template_name="ais_140_gps_mining_device",
            description="Mining Device Info",
            has_variables=False,
            has_header=True,
            header_type="image",
            header_image_url="https://your-public-image-url.com/mining-header.jpg",
            header_media_id="",
            languages="en_US"
        )

        from bot.broadcast import send_whatsapp_template
        success, error = send_whatsapp_template(
            to_phone="916281670029",
            template_name="ais_140_gps_mining_device",
            language_code="en_US"
        )

        self.assertTrue(success)
        self.assertIsNone(error)
        self.assertEqual(mock_post.call_count, 1)

        _, kwargs = mock_post.call_args
        payload = kwargs["json"]
        self.assertEqual(
            payload["template"]["name"],
            "ais_140_gps_mining_device")

        # Verify components structure fallback to link
        self.assertIn("components", payload["template"])
        components = payload["template"]["components"]
        self.assertEqual(len(components), 1)
        self.assertEqual(components[0]["type"], "header")
        self.assertEqual(components[0]["parameters"][0]["type"], "image")
        self.assertEqual(
            components[0]["parameters"][0]["image"]["link"],
            "https://your-public-image-url.com/mining-header.jpg")

    @patch("bot.broadcast.requests.post")
    def test_send_whatsapp_template_with_image_header_id_fallback(
            self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.text = '{"success": true}'
        mock_post.return_value = mock_response

        # Create template with image header using Meta media ID (numeric ID in
        # image_url field)
        WhatsAppTemplate.objects.create(
            template_name="ais_140_gps_mining_device",
            description="Mining Device Info",
            has_variables=False,
            has_header=True,
            header_type="image",
            header_image_url="123456789012345",
            header_media_id="",
            languages="en_US"
        )

        from bot.broadcast import send_whatsapp_template
        success, error = send_whatsapp_template(
            to_phone="916281670029",
            template_name="ais_140_gps_mining_device",
            language_code="en_US"
        )

        self.assertTrue(success)
        self.assertEqual(mock_post.call_count, 1)

        _, kwargs = mock_post.call_args
        payload = kwargs["json"]
        components = payload["template"]["components"]
        self.assertEqual(
            components[0]["parameters"][0]["image"]["id"],
            "123456789012345")
        self.assertNotIn("link", components[0]["parameters"][0]["image"])

    @patch("bot.broadcast.requests.post")
    def test_send_whatsapp_template_with_no_header(self, mock_post):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.text = '{"success": true}'
        mock_post.return_value = mock_response

        # Create template with no header
        WhatsAppTemplate.objects.create(
            template_name="simple_template",
            description="No Header Info",
            has_variables=False,
            has_header=False,
            header_type="none",
            header_image_url="",
            header_media_id="",
            languages="en_US"
        )

        from bot.broadcast import send_whatsapp_template
        success, error = send_whatsapp_template(
            to_phone="916281670029",
            template_name="simple_template",
            language_code="en_US"
        )

        self.assertTrue(success)
        self.assertEqual(mock_post.call_count, 1)

        _, kwargs = mock_post.call_args
        payload = kwargs["json"]
        self.assertNotIn("components", payload["template"])

    @patch("bot.broadcast.requests.post")
    def test_send_whatsapp_template_with_image_header_uploaded_file(
            self, mock_post):
        from django.core.files.uploadedfile import SimpleUploadedFile
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_response.text = '{"success": true}'
        mock_post.return_value = mock_response

        # Temporarily mock upload_media_to_meta to return a dummy so it runs save hook
        # Actually it's already mocked in setUp to return fake_media_id_123

        # Create template with uploaded image file
        mock_file = SimpleUploadedFile(
            "my_downloaded_image.jpg",
            b"fake_image_bytes",
            content_type="image/jpeg")
        template = WhatsAppTemplate.objects.create(
            template_name="ais_140_gps_mining_device",
            description="Mining Device Info",
            has_variables=False,
            has_header=True,
            header_type="image",
            header_file=mock_file,
            header_media_id="",  # will get populated by save hook to fake_media_id_123
            languages="en_US"
        )

        self.assertEqual(template.header_media_id, "fake_media_id_123")

        from bot.broadcast import send_whatsapp_template
        success, error = send_whatsapp_template(
            to_phone="916281670029",
            template_name="ais_140_gps_mining_device",
            language_code="en_US"
        )

        self.assertTrue(success)
        self.assertEqual(mock_post.call_count, 1)

        _, kwargs = mock_post.call_args
        payload = kwargs["json"]
        self.assertIn("components", payload["template"])
        components = payload["template"]["components"]
        self.assertEqual(
            components[0]["parameters"][0]["image"]["id"],
            "fake_media_id_123")

        # Clean up the file created by SimpleUploadedFile
        if template.header_file and os.path.exists(template.header_file.path):
            try:
                os.remove(template.header_file.path)
            except Exception:
                pass


class AdditionalBotFlowTests(TestCase):
    def setUp(self):
        self.client = Client()
        # Clean database state before test
        FleetCustomer.objects.all().delete()
        ChatMessage.objects.all().delete()
        WhatsAppTemplate.objects.all().delete()

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_new_customer_cost_query_and_name_collection(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        # 1. Mock Groq response for the AI reply
        mock_completion_1 = MagicMock()
        mock_completion_1.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is the price of our tracker."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion_1

        # Mock response from Meta Graph Server
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Post specific query from a new phone number
        new_phone = "919000285220"
        payload_1 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_cost", "type": "text", "text": {"body": "Cost antha"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_1),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # AI should be called (not intercepted by the generic welcome)
        self.assertTrue(mock_ai_instance.chat.completions.create.called)

        # Let's inspect the message sent to WhatsApp: it should contain the AI
        # response + name request suffix
        _, kwargs_post = mock_post.call_args
        sent_body = kwargs_post["json"]["text"]["body"]
        self.assertIn("Here is the price of our tracker.", sent_body)
        self.assertIn("May I know your name, please?", sent_body)

        # 2. Next message, the customer replies with their name "Narender"
        # Reset mocks
        mock_post.reset_mock()
        mock_ai_instance.chat.completions.create.reset_mock()

        mock_completion_2 = MagicMock()
        mock_completion_2.choices = [
            MagicMock(
                message=MagicMock(
                    content='{"name": "Narender", "truck_number": null}'))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion_2

        payload_2 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_name", "type": "text", "text": {"body": "Narender"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_2),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Customer's name should be extracted and saved to DB
        customer = FleetCustomer.objects.get(phone_number=new_phone)
        self.assertEqual(customer.owner_name, "Narender")

        # Friendly response should be sent to user acknowledging their name
        _, kwargs_post_2 = mock_post.call_args
        self.assertIn("Narender garu", kwargs_post_2["json"]["text"]["body"])

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_broadcast_template_context_routing(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="Yes, our GPS tracker is waterproof."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        # Mock response from Meta Graph Server
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Create a customer with a name
        customer = FleetCustomer.objects.create(
            phone_number="919999999999",
            owner_name="Narender",
            is_active=True
        )

        # Create a WhatsAppTemplate with a custom system prompt instruction
        template = WhatsAppTemplate.objects.create(
            template_name="gps_tracking_device",
            description="Promo for GPS Tracker",
            custom_system_prompt="Focus strictly on the GPS tracker's waterproof capabilities and remote engine cutoff."
        )

        # Simulate system sent broadcast message in ChatMessage history
        ChatMessage.objects.create(
            phone_number=customer.phone_number,
            role="assistant",
            content=f"[System Sent Broadcast: {
                template.template_name} - {
                template.description}]"
        )

        # Customer replies "Is it waterproof?"
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": customer.phone_number, "id": "msg_reply", "type": "text", "text": {"body": "Is it waterproof?"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Verify Groq was called and custom system prompt is injected
        self.assertTrue(mock_ai_instance.chat.completions.create.called)
        call_args = mock_ai_instance.chat.completions.create.call_args
        system_prompt = call_args[1]["messages"][0]["content"]
        self.assertIn(
            "Focus strictly on the GPS tracker's waterproof capabilities and remote engine cutoff.",
            system_prompt)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_welcome_and_agent_contact_numbers(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock response from Meta
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # 1. Check welcome message support numbers on greeting
        new_phone = "919000111222"
        payload_1 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_hello", "type": "text", "text": {"body": "Hello"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_1),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # First call is the interactive welcome message
        _, kwargs_welcome = mock_post.call_args_list[0]
        welcome_text = kwargs_welcome["json"]["interactive"]["body"]["text"]
        self.assertIn("73374 33350", welcome_text)
        self.assertIn("73374 33351", welcome_text)
        self.assertIn("73374 33356", welcome_text)

        # 2. Check talk to an agent numbers
        mock_post.reset_mock()
        payload_2 = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_agent", "type": "text", "text": {"body": "talk to an agent"}}]}}]}]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_2),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        _, kwargs_agent = mock_post.call_args_list[0]
        agent_body = kwargs_agent["json"]["text"]["body"]
        self.assertIn("73374 33350", agent_body)
        self.assertIn("73374 33351", agent_body)
        self.assertIn("73374 33356", agent_body)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_paperwork_guardrails_system_prompt(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(
                message=MagicMock(
                    content="I cannot process official documents, but Mr. Karunakar Reddy has been notified."))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_paperwork",
                                        "type": "text",
                                        "text": {"body": "Please send us the signed and stamped copy on the letter head"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Verify Groq was called and the system prompt contains the guardrail
        self.assertTrue(mock_ai_instance.chat.completions.create.called)
        call_args = mock_ai_instance.chat.completions.create.call_args
        system_prompt = call_args[1]["messages"][0]["content"]
        self.assertIn(
            "CRITICAL PAPERWORK & ADMINISTRATIVE REQUEST GUARDRAIL",
            system_prompt)

        # Verify that the agents were notified
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))
        called_numbers = [call[1]["json"]["to"]
                          for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_contact_card_notification(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Trigger Contact Card Hijack override via contacting sales
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_contact",
                                        "type": "text",
                                        "text": {"body": "give me phone number of the human agent"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Expecting post calls: contact reply to user + notifications to AGENT_NOTIFY_PHONES
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))
        called_numbers = [call[1]["json"]["to"]
                          for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_ais_140_mining_system_prompts(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Pre-create the customer to bypass the name extraction and
        # welcome/name collection flow
        customer = FleetCustomer.objects.create(
            phone_number="1234567890",
            owner_name="Ravi",
            truck_number="AP12XX1234",
            is_active=True
        )

        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance

        mock_completion = MagicMock()
        mock_completion.choices = [
            MagicMock(message=MagicMock(content="Mock response"))
        ]
        mock_ai_instance.chat.completions.create.return_value = mock_completion

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # 1. Test English Query system prompt contains AIS 140 mining facts
        payload_en = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": "1234567890", "id": "msg_en", "type": "text", "text": {"body": "Tell me about GPS trackers"}}]}}]}]
        }
        self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_en),
            content_type="application/json")
        call_args = mock_ai_instance.chat.completions.create.call_args
        sys_prompt = call_args[1]["messages"][0]["content"]
        self.assertIn(
            "officially approved for mining vehicles and operations in telangana",
            sys_prompt.lower())
        self.assertIn("mandatory for mining compliance", sys_prompt.lower())

        # 2. Test Telugu Query system prompt contains AIS 140 mining facts
        mock_ai_instance.chat.completions.create.reset_mock()
        payload_te = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": "1234567890", "id": "msg_te", "type": "text", "text": {"body": "జీపిఎస్ ట్రాకర్ల గురించి చెప్పండి"}}]}}]}]
        }
        self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_te),
            content_type="application/json")
        call_args = mock_ai_instance.chat.completions.create.call_args
        sys_prompt = call_args[1]["messages"][0]["content"]
        self.assertIn("తెలంగాణ ప్రభుత్వ మైనింగ్ డిపార్ట్‌మెంట్", sys_prompt)
        self.assertIn("మైనింగ్ వాహనాలకు", sys_prompt)

        # 3. Test Tenglish Query system prompt contains AIS 140 mining facts
        mock_ai_instance.chat.completions.create.reset_mock()
        payload_teng = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": "1234567890", "id": "msg_teng", "type": "text", "text": {"body": "mana trackers gurinchi cheppandi"}}]}}]}]
        }
        self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_teng),
            content_type="application/json")
        call_args = mock_ai_instance.chat.completions.create.call_args
        sys_prompt = call_args[1]["messages"][0]["content"]
        self.assertIn(
            "telangana, tamil nadu, mariyu itara states lo mining vehicles/operations ki approved",
            sys_prompt.lower())
        self.assertIn(
            "ee ais 140 device mandatory",
            sys_prompt.lower())

        # 4. Test recent broadcast context for ais_140_gps_mining_device
        WhatsAppTemplate.objects.create(
            template_name="ais_140_gps_mining_device",
            description="Mining Tracker promo",
            languages="en_US",
            has_header=True,
            header_type="image"
        )
        ChatMessage.objects.create(
            phone_number="911234567890",
            role="assistant",
            content="[System Sent Broadcast: ais_140_gps_mining_device - Description]"
        )
        mock_ai_instance.chat.completions.create.reset_mock()
        payload_reply = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": "1234567890", "id": "msg_broadcast_reply", "type": "text", "text": {"body": "Tell me about GPS trackers"}}], "metadata": {"phone_number_id": "fake_id"}}}]}]
        }
        self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_reply),
            content_type="application/json")
        call_args = mock_ai_instance.chat.completions.create.call_args
        sys_prompt = call_args[1]["messages"][0]["content"]
        self.assertIn("ais_140_gps_mining_device", sys_prompt)
        self.assertIn(
            "focus strictly on our ais 140 certified gps tracking devices approved for mining vehicles in telangana",
            sys_prompt.lower())

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_template_button_click_contact_sales(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Pre-create standard customer
        customer = FleetCustomer.objects.create(
            phone_number="1234567890",
            owner_name="Ravi",
            truck_number="AP12XX1234",
            is_active=True
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Payload representing clicking "సేల్స్ టీమ్ని సంప్రదించండి"
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_template_btn_click",
                                        "type": "button",
                                        "button": {
                                            "text": "సేల్స్ టీమ్ని సంప్రదించండి",
                                            "payload": "contact_sales"
                                        }
                                    }
                                ],
                                "metadata": {
                                    "phone_number_id": "fake_id"
                                }
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Expecting post calls: contact reply to user + notification to AGENT_NOTIFY_PHONES
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))
        called_numbers = [call[1]["json"]["to"]
                          for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

        # Payload representing clicking "Talk to Sales"
        payload_en = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "1234567890",
                                        "id": "msg_template_btn_click_en",
                                        "type": "button",
                                        "button": {
                                            "text": "Talk to Sales",
                                            "payload": "contact_sales_en"
                                        }
                                    }
                                ],
                                "metadata": {
                                    "phone_number_id": "fake_id"
                                }
                            }
                        }
                    ]
                }
            ]
        }

        mock_post.reset_mock()
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_en),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_post.call_count, 1 + len(AGENT_NOTIFY_PHONES))
        called_numbers_en = [call[1]["json"]["to"]
                             for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers_en)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_name_request_count_limits(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock AI response
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_ai_instance.chat.completions.create.return_value.choices = [
            MagicMock(
                message=MagicMock(
                    content="Here is the info about trackers."))
        ]

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # 1. First greeting message (shows welcome message and name request)
        new_phone = "917777111222"
        payload_greeting = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_greet_1", "type": "text", "text": {"body": "hello"}}]}}]}]
        }
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_greeting),
            content_type="application/json")
        self.assertEqual(response.status_code, 200)

        # ChatMessage count for assistant should have 1 name request ("May I
        # know your name, please?")
        name_asks = ChatMessage.objects.filter(
            phone_number=new_phone,
            role="assistant",
            content__icontains="your name")
        self.assertEqual(name_asks.count(), 1)

        # 2. Customer replies with something that is NOT a valid name (e.g. "i want trackers")
        # Since they are in the name flow, the bot attempts to extract name,
        # fails, and sends a retry name request
        payload_retry = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_retry_1", "type": "text", "text": {"body": "i want trackers"}}]}}]}]
        }
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_retry),
            content_type="application/json")
        self.assertEqual(response.status_code, 200)

        # ChatMessage count for assistant name requests should now be 2 ("Could
        # you please tell me your name...")
        name_asks = ChatMessage.objects.filter(
            phone_number=new_phone,
            role="assistant",
            content__icontains="your name")
        self.assertEqual(name_asks.count(), 2)

        # 3. Customer sends another message (e.g. "solar cam").
        # Since the request count is >= 2, the bot should NOT trigger the name loop, nor ask for name anymore.
        # It should invoke Groq and respond normally.
        mock_post.reset_mock()
        payload_normal = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": new_phone, "id": "msg_normal_1", "type": "text", "text": {"body": "tell me about solar cam"}}]}}]}]
        }
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_normal),
            content_type="application/json")
        self.assertEqual(response.status_code, 200)

        # Verify it went to Groq
        self.assertTrue(mock_ai_instance.chat.completions.create.called)

        # Verify name suffix was NOT appended to the AI response
        last_msg = ChatMessage.objects.filter(
            phone_number=new_phone,
            role="assistant").order_by('-id').first()
        self.assertNotIn("May I know your name, please?", last_msg.content)
        self.assertNotIn("మీ పేరు తెలుసుకోవచ్చా", last_msg.content)

        # 4. Verification that if name is already set (e.g. customer name is
        # known), it doesn't ask at all
        known_phone = "917777333444"
        FleetCustomer.objects.create(
            phone_number=known_phone,
            owner_name="Ravi Kumar",
            is_active=True)
        payload_known = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"value": {"messages": [{"from": known_phone, "id": "msg_known_1", "type": "text", "text": {"body": "hello"}}]}}]}]
        }
        mock_post.reset_mock()
        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_known),
            content_type="application/json")
        self.assertEqual(response.status_code, 200)

        # It goes directly to Groq, no name request suffix is appended
        last_msg_known = ChatMessage.objects.filter(
            phone_number=known_phone, role="assistant").order_by('-id').first()
        self.assertNotIn(
            "May I know your name, please?",
            last_msg_known.content)
        self.assertNotIn("మీ పేరు తెలుసుకోవచ్చా", last_msg_known.content)


class AgentNotificationTests(TestCase):
    def setUp(self):
        from django.conf import settings
        settings.DISABLE_INCOMING_NOTIFICATIONS = False
        self.client = Client()
        FleetCustomer.objects.all().delete()
        ChatMessage.objects.all().delete()
        AgentNotificationLog.objects.all().delete()

    def tearDown(self):
        from django.conf import settings
        settings.DISABLE_INCOMING_NOTIFICATIONS = True

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_incoming_customer_message_notification_and_log(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock AI response
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_ai_instance.chat.completions.create.return_value.choices = [
            MagicMock(
                message=MagicMock(
                    content="Hello! How can I help you today?"))
        ]

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # 1. Normal customer messages the bot
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "917777777777",
                                        "id": "msg_normal_123",
                                        "type": "text",
                                        "text": {"body": "I want to buy a GPS tracker"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Verify that notification was sent to all AGENT_NOTIFY_PHONES
        called_numbers = [call[1]["json"]["to"]
                          for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

        # Check notification content contains "Customer Message Alert" and user
        # message
        notification_payloads = [
            call[1]["json"] for call in mock_post.call_args_list if call[1]["json"]["to"] == "919000666914"]
        self.assertTrue(len(notification_payloads) > 0)
        self.assertIn("Customer Message Alert",
                      notification_payloads[0]["text"]["body"])
        self.assertIn(
            "I want to buy a GPS tracker",
            notification_payloads[0]["text"]["body"])

        # Check AgentNotificationLog was created
        logs = AgentNotificationLog.objects.filter(phone_number="917777777777")
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        self.assertFalse(log.is_template_reply)
        self.assertIsNone(log.template_name)
        self.assertEqual(log.message_content, "I want to buy a GPS tracker")
        self.assertTrue(log.notification_sent)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_incoming_template_reply_notification_and_log(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock AI response
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_ai_instance.chat.completions.create.return_value.choices = [
            MagicMock(message=MagicMock(content="Awesome, thank you."))
        ]

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Setup last message sent as a template broadcast
        ChatMessage.objects.create(
            phone_number="918888888888",
            role="assistant",
            content="[System Sent Broadcast: gps_tracking_device - Description]"
        )

        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "918888888888",
                                        "id": "msg_template_reply_123",
                                        "type": "text",
                                        "text": {"body": "Yes, I am interested"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Verify notification was sent
        called_numbers = [call[1]["json"]["to"]
                          for call in mock_post.call_args_list]
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            self.assertIn(clean_p, called_numbers)

        # Check notification content contains "Template Reply Alert" and
        # template name
        notification_payloads = [
            call[1]["json"] for call in mock_post.call_args_list if call[1]["json"]["to"] == "919000666914"]
        self.assertTrue(len(notification_payloads) > 0)
        self.assertIn("Template Reply Alert",
                      notification_payloads[0]["text"]["body"])
        self.assertIn(
            "gps_tracking_device",
            notification_payloads[0]["text"]["body"])
        self.assertIn("Yes, I am interested",
                      notification_payloads[0]["text"]["body"])

        # Check log creation
        logs = AgentNotificationLog.objects.filter(phone_number="918888888888")
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        self.assertTrue(log.is_template_reply)
        self.assertEqual(log.template_name, "gps_tracking_device")
        self.assertEqual(log.message_content, "Yes, I am interested")

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_no_notification_for_agent_himself(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock AI response
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_ai_instance.chat.completions.create.return_value.choices = [
            MagicMock(message=MagicMock(content="Hello Agent."))
        ]

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Message is sent from AGENT_NOTIFY_PHONES (+919000666914 or
        # 917337433356)
        payload = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "919000666914",
                                        "id": "msg_agent_123",
                                        "type": "text",
                                        "text": {"body": "How many leads today?"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }

        response = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)

        # Verify that NO notification was sent to agent phones
        called_numbers = [call[1]["json"]["to"]
                          for call in mock_post.call_args_list]
        self.assertEqual(len(called_numbers), 1)

        # Check that AgentNotificationLog WAS created for Excel export, but notification_sent is False
        self.assertEqual(AgentNotificationLog.objects.count(), 1)
        self.assertFalse(AgentNotificationLog.objects.first().notification_sent)

        # Also test message from the second agent number 917337433352
        mock_post.reset_mock()
        payload_2 = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "917337433352",
                                        "id": "msg_agent_456",
                                        "type": "text",
                                        "text": {"body": "Any update on fleet?"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        response_2 = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_2),
            content_type="application/json"
        )
        self.assertEqual(response_2.status_code, 200)
        called_numbers_2 = [call[1]["json"]["to"]
                            for call in mock_post.call_args_list]
        self.assertEqual(len(called_numbers_2), 1)

        # Also test message from the third agent number 916281670029
        mock_post.reset_mock()
        payload_3 = {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "from": "916281670029",
                                        "id": "msg_agent_789",
                                        "type": "text",
                                        "text": {"body": "Checking leads"}
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
        response_3 = self.client.post(
            reverse("whatsapp_webhook"),
            data=json.dumps(payload_3),
            content_type="application/json"
        )
        self.assertEqual(response_3.status_code, 200)
        called_numbers_3 = [call[1]["json"]["to"]
                            for call in mock_post.call_args_list]
        self.assertEqual(len(called_numbers_3), 1)

    @patch("bot.views.requests.post")
    @patch("bot.views.Groq")
    @patch("bot.views.os.getenv")
    def test_incoming_message_deduplication(
            self, mock_getenv, mock_groq, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_APP_SECRET": None,
            "GROQ_API_KEY": "fake_key",
            "PHONE_NUMBER_ID": "fake_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock AI response
        mock_ai_instance = MagicMock()
        mock_groq.return_value = mock_ai_instance
        mock_ai_instance.chat.completions.create.return_value.choices = [
            MagicMock(message=MagicMock(content="Hello!"))
        ]

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        # Post 3 consecutive messages
        messages = ["Hi", "Babu", "dash cam"]
        for idx, text in enumerate(messages):
            payload = {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "messages": [
                                        {
                                            "from": "917777777777",
                                            "id": f"msg_dedup_{idx}",
                                            "type": "text",
                                            "text": {"body": text}
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            }
            response = self.client.post(
                reverse("whatsapp_webhook"),
                data=json.dumps(payload),
                content_type="application/json"
            )
            self.assertEqual(response.status_code, 200)

        # Check notification logs in DB (each incoming message creates a log entry for Excel exports)
        logs = list(AgentNotificationLog.objects.filter(phone_number="917777777777").order_by('id'))
        self.assertEqual(len(logs), 3)
        self.assertEqual(logs[0].message_content, "Hi")
        self.assertEqual(logs[1].message_content, "Babu")
        self.assertEqual(logs[2].message_content, "dash cam")

        # Verify notifications sent to all configured agents
        for agent_p in AGENT_NOTIFY_PHONES:
            clean_p = ''.join(c for c in agent_p if c.isdigit())
            agent_notifications = [
                call[1]["json"] for call in mock_post.call_args_list if call[1].get(
                    "json", {}).get("to") == clean_p]
            self.assertEqual(len(agent_notifications), 3)

    def test_find_recent_broadcast_template_lookup(self):
        from bot.views import find_recent_broadcast_template
        from bot.models import BroadcastTask, BroadcastRecipient
        # Create broadcast recipient entry
        task = BroadcastTask.objects.create(template_name="ais_140_notice_telugu", language_code="en")
        BroadcastRecipient.objects.create(
            task=task,
            phone_number="919999888777",
            status="sent"
        )
        template_name = find_recent_broadcast_template("919999888777")
        self.assertEqual(template_name, "ais_140_notice_telugu")

    def test_excel_export_contains_template_reply_columns(self):
        from bot.models import FleetCustomer, AgentNotificationLog
        from bot.admin import AgentNotificationLogAdmin
        from django.contrib.admin.sites import AdminSite
        from django.test import RequestFactory

        customer = FleetCustomer.objects.create(owner_name="Test Owner", phone_number="919999888777")
        AgentNotificationLog.objects.create(
            customer=customer,
            phone_number="919999888777",
            message_content="సేల్స్ ని సంప్రదించండి",
            is_template_reply=True,
            template_name="ais_140_notice_telugu",
            notification_sent=True
        )

        admin = AgentNotificationLogAdmin(AgentNotificationLog, AdminSite())
        factory = RequestFactory()
        request = factory.post(reverse("admin:bot_agentnotificationlog_export_excel"))
        request.user = MagicMock()
        response = admin.export_excel(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


class MarketingMessagesAPITests(TestCase):
    def setUp(self):
        WhatsAppTemplate.objects.all().delete()

    @patch("bot.broadcast.requests.post")
    @patch("bot.broadcast.os.getenv")
    def test_send_whatsapp_template_marketing_uses_marketing_messages_endpoint(
            self, mock_getenv, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "PHONE_NUMBER_ID": "fake_phone_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Create marketing template
        WhatsAppTemplate.objects.create(
            template_name="marketing_promo",
            category="marketing",
            has_variables=False
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        from bot.broadcast import send_whatsapp_template, PHONE_NUMBER_ID
        success, err = send_whatsapp_template(
            "919999999999", "marketing_promo")
        self.assertTrue(success)
        self.assertIsNone(err)

        # Check endpoint contains marketing_messages
        called_url = mock_post.call_args[0][0]
        self.assertIn("graph.facebook.com", called_url)
        self.assertIn(f"/{PHONE_NUMBER_ID}/marketing_messages", called_url)

    @patch("bot.broadcast.requests.post")
    @patch("bot.broadcast.os.getenv")
    def test_send_whatsapp_template_utility_uses_messages_endpoint(
            self, mock_getenv, mock_post):
        mock_getenv.side_effect = lambda key, default=None: {
            "PHONE_NUMBER_ID": "fake_phone_id",
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Create utility template
        WhatsAppTemplate.objects.create(
            template_name="utility_alert",
            category="utility",
            has_variables=False
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "messages": [{"id": "fake_msg_id"}], "success": True}
        mock_post.return_value = mock_response

        from bot.broadcast import send_whatsapp_template, PHONE_NUMBER_ID
        success, err = send_whatsapp_template("919999999999", "utility_alert")
        self.assertTrue(success)
        self.assertIsNone(err)

        # Check endpoint contains messages (not marketing_messages)
        called_url = mock_post.call_args[0][0]
        self.assertIn("graph.facebook.com", called_url)
        self.assertIn(f"/{PHONE_NUMBER_ID}/messages", called_url)
        self.assertNotIn("marketing_messages", called_url)

    @patch("requests.get")
    @patch("os.getenv")
    def test_download_media_from_meta_and_audio_webhook(self, mock_getenv, mock_get):
        mock_getenv.side_effect = lambda key, default=None: {
            "WHATSAPP_TOKEN": "fake_token",
        }.get(key, default)

        # Mock Meta API responses
        meta_url_resp = MagicMock()
        meta_url_resp.status_code = 200
        meta_url_resp.json.return_value = {
            "url": "https://lookaside.fbsbx.com/media_download",
            "mime_type": "audio/ogg; codecs=opus"
        }

        media_bytes_resp = MagicMock()
        media_bytes_resp.status_code = 200
        media_bytes_resp.content = b"OggS_fake_audio_bytes"

        mock_get.side_effect = [meta_url_resp, media_bytes_resp]

        from bot.utils import download_media_from_meta
        msg_obj = {
            "type": "audio",
            "audio": {"id": "123456789", "mime_type": "audio/ogg"}
        }
        rel_url = download_media_from_meta(msg_obj, message_id="wamid_test_audio")
        self.assertIsNotNone(rel_url)
        self.assertTrue(rel_url.startswith("/media/incoming_media/wamid_test_audio"))


class BroadcastTemplateResolutionTests(TestCase):
    def test_resolve_broadcast_content_existing_marker(self):
        from bot.admin import resolve_broadcast_content
        customer = FleetCustomer.objects.create(
            phone_number="919550685179",
            owner_name="JALA YEDUKONDALU",
            truck_number="TS08UB1234"
        )
        content = "[System Sent Broadcast: ais_140_notice_telugu - Broadcast template: ais_140_notice_telugu]"
        resolved = resolve_broadcast_content(content, customer)
        self.assertIn("ప్రభుత్వ నోటీసు", resolved)
        self.assertNotIn("[System Sent Broadcast:", resolved)

    def test_resolve_broadcast_content_with_variables(self):
        from bot.admin import resolve_broadcast_content
        customer = FleetCustomer.objects.create(
            phone_number="919876543210",
            owner_name="MANJUNATH REDDY",
            truck_number="KA01AB1234"
        )
        content = "[System Sent Broadcast: gps_tracking_device]"
        resolved = resolve_broadcast_content(content, customer)
        self.assertIn("Hello MANJUNATH REDDY!", resolved)
        self.assertIn("vehicle KA01AB1234", resolved)
        self.assertNotIn("[System Sent Broadcast:", resolved)

    def test_api_chat_history_renders_real_whatsapp_template(self):
        from django.contrib.auth.models import User
        admin_user = User.objects.create_superuser("admin", "admin@example.com", "password")
        self.client.force_login(admin_user)

        customer = FleetCustomer.objects.create(
            phone_number="919550685179",
            owner_name="JALA YEDUKONDALU",
            truck_number="TS08UB1234"
        )
        ChatMessage.objects.create(
            phone_number=customer.phone_number,
            role="assistant",
            content="[System Sent Broadcast: ais_140_notice_telugu - Broadcast template: ais_140_notice_telugu]"
        )

        url = reverse("admin:bot_fleetcustomer_chat_history", args=[customer.phone_number])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        messages = data.get("messages", [])
        self.assertEqual(len(messages), 1)
        self.assertIn("ప్రభుత్వ నోటీసు", messages[0]["content"])
        self.assertNotIn("[System Sent Broadcast:", messages[0]["content"])


class FailSafeLeadsExportTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        self.user = User.objects.create_superuser(
            username='admin',
            email='admin@example.com',
            password='password123'
        )
        self.client.login(username='admin', password='password123')
        self.customer = FleetCustomer.objects.create(
            phone_number="919876543210",
            owner_name="Test Customer",
            is_active=True
        )
        self.msg = ChatMessage.objects.create(
            phone_number="919876543210",
            role="user",
            content="సేల్స్ ని సంప్రదించండి"
        )

    def test_export_today_live_chat_leads_excel(self):
        url = reverse("admin:bot_fleetcustomer_live_chat_export_excel")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

    def test_chat_message_export_excel(self):
        url = reverse("admin:bot_chatmessage_export_excel")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

    def test_todays_leads_view(self):
        url = reverse("admin:bot_fleetcustomer_todays_leads")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Today's Active Sales Leads")
        self.assertContains(response, "919876543210")
        self.assertContains(response, "Test Customer")


class ImageCompressionTests(TestCase):
    def test_compress_image_if_needed(self):
        from bot.utils import compress_image_if_needed
        from PIL import Image
        import tempfile
        import os

        # Create a temporary large image
        tmp_img = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        img = Image.new("RGB", (3000, 3000), color="red")
        img.save(tmp_img.name, format="PNG")
        tmp_img.close()

        try:
            # Force max_bytes to 10KB so it triggers compression
            result_path, is_temp, mime_type = compress_image_if_needed(tmp_img.name, max_bytes=10 * 1024)
            self.assertTrue(is_temp)
            self.assertEqual(mime_type, "image/jpeg")
            self.assertTrue(os.path.getsize(result_path) <= os.path.getsize(tmp_img.name) or os.path.getsize(result_path) < 100 * 1024)
            if is_temp and os.path.exists(result_path):
                os.remove(result_path)
        finally:
            if os.path.exists(tmp_img.name):
                os.remove(tmp_img.name)



