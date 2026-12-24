# FuelTracks WhatsApp AI Bot

A Django-based WhatsApp AI assistant integrated with Groq Cloud and the Meta Graph API. This bot automates customer queries, recommends GPS trackers & fuel sensors by vehicle type, sends product images and PDF catalogs dynamically, troubleshoots issues, raises support tickets in FuelTracks Admin, and supports marketing broadcast campaigns.

---

## ✨ Key Capabilities

* **Multilingual Conversations**: Automatically detects and replies in **English**, **Telugu**, **Tenglish**, **Tamil**, **Tanglish**, and **Hindi/Hinglish** with sticky language inheritance for short follow-ups (e.g. `"Okay"`, `"Price?"`).
* **BM25 RAG Knowledge Base (`bot/knowledge_service.py`)**: Indexes product specs, vehicle-to-device recommendations, FuelTracks Web/Mobile App features, license tiers, and troubleshooting FAQs (`python manage.py index_knowledge --seed --seed-specs`).
* **Automatic Device Images & PDF Catalogs**:
  * Sends clean product photos from `media/devices/` via `/api/device-image/<filename>` when customers ask about specific hardware (Volty, V5 4G/2G, EC33 4G/2G, OBD, Relay 12V 40A, Teltonika FMB910/FMB920/FMC920/FMC125, and Capacitive Fuel Sensors).
  * Sends PDF brochures from `media/` via `/api/catalog/<filename>` when customers request catalogs/PDFs.
* **FuelTracks Backend & Admin Integration (`bot/tools_service.py`)**:
  * `get_vehicle_live_status`: Fetches live speed, ignition, battery, fuel, and GPS coordinates.
  * `get_customer_credentials`: Retrieves customer portal login details (Username/User ID + Password).
  * `create_support_ticket`: Raises software/app/backend tickets directly in **FuelTracks Admin** (`POST /api/tickets/bot-create`) and returns the ticket number to the customer.
* **Hardware Vision Diagnostics (`bot/hardware_service.py`)**: Analyzes customer-sent photos and videos of trackers, LEDs, and dashboard screenshots.

---

## 🛠️ Local Development Setup

### 1. Prerequisites
*   Python 3.10+
*   Meta Developer Account (with WhatsApp Business API access)
*   Groq API Key

### 2. Environment Setup
1.  Clone the repository to your local machine.
2.  Create and activate a virtual environment:
    ```bash
    # Windows (PowerShell)
    python -m venv venv
    .\venv\Scripts\Activate.ps1

    # macOS/Linux
    python3 -m venv venv
    source venv/bin/activate
    ```
3.  Install dependencies:
    ```bash
    pip install -r requirements.txt
    ```

### 3. Environment Variables Configuration
Create a `.env` file in the root of your project directory (this file is ignored by Git). Set the following variables:

```env
# Meta WhatsApp API Credentials
WHATSAPP_TOKEN=your_whatsapp_access_token_here
PHONE_NUMBER_ID=your_whatsapp_phone_number_id_here
WHATSAPP_BUSINESS_ACCOUNT_ID=your_whatsapp_business_account_id_here
VERIFY_TOKEN=your_webhook_verify_token_here
WHATSAPP_APP_SECRET=your_meta_app_secret_here

# Groq Cloud AI API Key
GROQ_API_KEY=your_groq_api_key_here

# FuelTracks Backend API (shared WHATSAPP_APP_SECRET for x-bot-secret auth)
FUELTRACKS_API_URL=https://api.fueltracks.in

# Django Configurations
DJANGO_DEBUG=True
DJANGO_SECRET_KEY=your_django_secret_key_here
ALLOWED_HOSTS=localhost,127.0.0.1
```

### 4. Running Migrations, Knowledge Indexing & Local Server
Prepare the local SQLite database, index the RAG knowledge base, and start the development server:
```bash
python manage.py migrate
python manage.py index_knowledge --seed --seed-specs
python manage.py runserver
```
Once started, you can access the admin panel at `http://127.0.0.1:8000/admin/`.

### 5. Running Tests & RAG Evaluation
To verify all unit tests and RAG retrieval checks pass:
```bash
python manage.py test
python manage.py eval_chatbot
# Optional: run live Groq prompt regression checks (requires GROQ_API_KEY)
python manage.py eval_chatbot --live
```

---

## 🚀 Production Deployment Configuration

The application is built to be cloud-ready and supports standard hosting platforms (e.g. Render, Heroku, AWS).

### 1. Database (PostgreSQL Support)
*   By default, the application runs on **SQLite** locally.
*   In production, if you specify the **`DATABASE_URL`** environment variable (e.g., `postgres://user:password@host:5432/db`), Django will automatically connect to your PostgreSQL database.

### 2. Static Files (WhiteNoise Middleware)
*   Django disables built-in static files serving when `DEBUG = False`.
*   The application includes **WhiteNoise** support. If `whitenoise` is installed in the environment, Django will automatically compress and serve static files (CSS, JS, images) in production without needing a separate Nginx/CDN config.
*   Ensure your build command runs `python manage.py collectstatic --no-input` (configured in `build.sh`).

### 3. Webhook Payload Verification
*   Ensure **`WHATSAPP_APP_SECRET`** is set in your production environment settings. When provided, the webhook endpoint automatically validates signatures on incoming Meta HTTP payloads to guarantee requests originate from Meta.

### 4. Required Production `.env` / Environment Variables
Ensure these are configured in your production host dashboard:
*   `DJANGO_DEBUG=False`
*   `DJANGO_SECRET_KEY=a-secure-long-random-string`
*   `ALLOWED_HOSTS=your-app-domain.com,your-subdomain.onrender.com`
*   `DATABASE_URL=postgres://...`
*   `WHATSAPP_BUSINESS_ACCOUNT_ID=your-business-account-id`

### 5. Deploying to Render via Blueprints
We have included a `render.yaml` file in the root of the project to allow for seamless deployment using Render Blueprints.

1. Create a Render account at [render.com](https://render.com).
2. Connect your GitHub/GitLab account to Render.
3. In your Render Dashboard, click **New +** and select **Blueprint**.
4. Select the repository containing your bot code.
5. Render will automatically parse the `render.yaml` file and prompt you to:
   - Configure your service name.
   - Enter your required environment variables (`WHATSAPP_TOKEN`, `PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, and `GROQ_API_KEY`).
6. Click **Approve** to provision both the **PostgreSQL Database** (Free tier) and the **Django Web Service**.
7. Once the deploy succeeds, Render will provide a live URL (e.g. `https://whatsapp-ai-bot-xxx.onrender.com`). Set this URL (specifically the `/webhook/` endpoint) in your Meta developer dashboard as the WhatsApp Webhook URL.
