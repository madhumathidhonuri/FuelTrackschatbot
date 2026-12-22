import threading
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_SESSION_LOCK = threading.Lock()
_HTTP_SESSION = None


def get_http_session():
    """
    Return a process-wide pooled requests.Session with automatic retries
    for transient 5xx/429 responses on idempotent GET requests.
    """
    global _HTTP_SESSION
    with _SESSION_LOCK:
        if _HTTP_SESSION is None:
            session = requests.Session()
            retry = Retry(
                total=2,
                backoff_factor=0.3,
                status_forcelist=[429, 500, 502, 503, 504],
                allowed_methods=frozenset(["GET"]),
            )
            adapter = HTTPAdapter(
                pool_connections=10,
                pool_maxsize=20,
                max_retries=retry,
            )
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            _HTTP_SESSION = session
        return _HTTP_SESSION
