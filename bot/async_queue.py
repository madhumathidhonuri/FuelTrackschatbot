import logging
from concurrent.futures import ThreadPoolExecutor
from django.conf import settings
from django.db import close_old_connections

logger = logging.getLogger(__name__)

_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="wa-webhook")


def _run_task(fn, *args, **kwargs):
    close_old_connections()
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        logger.exception("Async webhook task failed: %s", exc)
    finally:
        close_old_connections()


def submit_webhook_task(fn, *args, **kwargs):
    """
    Dispatch webhook processing asynchronously when WEBHOOK_ASYNC is enabled,
    or execute synchronously in test/sync mode.
    """
    if getattr(settings, "WEBHOOK_ASYNC", False):
        return _EXECUTOR.submit(_run_task, fn, *args, **kwargs)
    return fn(*args, **kwargs)
