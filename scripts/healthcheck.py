"""Container healthcheck: authentication must be enforced."""
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

URL = 'http://127.0.0.1:8000/api/orders/'

parsed = urlparse(URL)
if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1':
    sys.exit(1)

req = urllib.request.Request(
    URL,
    headers={'X-Forwarded-Proto': 'https'},
)

opener = urllib.request.build_opener(urllib.request.HTTPHandler())

try:
    opener.open(req, timeout=3)
except urllib.error.HTTPError as err:
    sys.exit(0 if err.code in (401, 403) else 1)
except Exception:
    sys.exit(1)

sys.exit(1)
