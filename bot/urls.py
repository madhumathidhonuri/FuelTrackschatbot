from django.urls import path
from .views import (
    home,
    whatsapp_webhook,
    export_customers_excel,
    serve_catalog,
    serve_device_image,
    run_broadcast_chunk_view,
    broadcast_cron_trigger_view
)

urlpatterns = [
    path('', home, name='home'),
    path('webhook/', whatsapp_webhook, name='whatsapp_webhook'),
    path(
        'export-customers/',
        export_customers_excel,
        name='export_customers_excel'),
    path('catalog/<str:filename>', serve_catalog, name='serve_catalog'),
    path('device-image/<str:filename>', serve_device_image, name='serve_device_image'),
    path('broadcast/chunk/<int:task_id>/', run_broadcast_chunk_view, name='run_broadcast_chunk_view'),
    path('broadcast-cron/', broadcast_cron_trigger_view, name='broadcast_cron_trigger_view'),
]

