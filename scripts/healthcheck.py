"""Container healthcheck: the app is healthy when it answers an unauthenticated API call
with 401/403 (it is up and authentication is enforced)."""
import sys
import urllib.error
import urllib.request

req = urllib.request.Request('http://127.0.0.1:8000/api/orders/', headers={'X-Forwarded-Proto': 'https'})
try:
    urllib.request.urlopen(req, timeout=3)
except urllib.error.HTTPError as err:
    sys.exit(0 if err.code in (401, 403) else 1)
except Exception:
    sys.exit(1)
sys.exit(1)  # a 200 without credentials means authentication is broken
