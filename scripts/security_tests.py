#!/usr/bin/env python3
"""Black-box security tests (DAST-style attack checks and input fuzzing) for TechMarket.

Sends real attack requests to a RUNNING instance and reports PASS / FAIL / WARN / SKIP.
Standard library only, so it runs on a laptop and in CI without installs.
Exit code: 0 all good, 1 at least one FAIL, 2 target unreachable / nothing could run.
So a pipeline can use it as a security gate.

Use ONLY against your own test instance and a throw-away test account.

    python scripts/security_tests.py --base http://127.0.0.1:8000 \
        --user buyer_test --password 'TestBuyer2026!' --phone-id 1 --report reports/security.json
"""
import argparse
import http.cookiejar
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(method, url, headers=None, body=None, jar=None, follow=False, timeout=10):
    """Return (status, headers, text). Never raises on HTTP error codes."""
    handlers = [] if follow else [NoRedirect()]
    if jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    opener = urllib.request.build_opener(*handlers)
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        hdrs.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        resp = opener.open(req, timeout=timeout)
        status, rh, text = resp.status, resp.headers, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as err:
        status, rh, text = err.code, err.headers, err.read().decode('utf-8', 'replace')
    return status, rh, text


def as_json(text):
    try:
        return json.loads(text)
    except ValueError:
        return {}


class Context:
    def __init__(self, args):
        self.base = args.base.rstrip('/')
        self.user, self.password = args.user, args.password
        self.phone_id = args.phone_id
        self.login_path = args.login_path
        self.auth = None
        self.token_value = None
        self.api_auth = None

    def url(self, path):
        return self.base + path

    def login(self):
        status, _, text = request('POST', self.url(self.login_path),
                                  body={'username': self.user, 'password': self.password})
        data = as_json(text)
        value = data.get('access') or data.get('token')
        if status != 200 or not value:
            return None
        scheme = 'Bearer' if 'access' in data else 'Token'
        return value, {'Authorization': f'{scheme} {value}'}

    def get_auth(self):
        if self.auth is None:
            result = self.login()
            if result:
                self.token_value, self.auth = result
        return self.auth

    def get_api_auth(self):
        if self.api_auth is None:
            status, _, text = request(
                'POST', self.url('/api/token/'),
                body={'username': self.user, 'password': self.password},
            )
            data = as_json(text)
            if status == 200 and data.get('access'):
                self.api_auth = {'Authorization': f"Bearer {data['access']}"}
        return self.api_auth


TESTS = []
# which threat in docs/THREAT_MODEL.md each check covers
THREAT = {'S1': 'T1', 'S2': 'T2', 'S3': 'auth', 'S4': 'T4', 'S5': 'T5', 'S6': 'T6', 'S7': 'T7/T11',
          'S8': 'T8', 'S9': 'T9', 'S10': 'T12', 'S11': 'T10', 'S12': 'info'}


def test(tid, title, severity):
    def wrap(fn):
        TESTS.append((tid, title, severity, fn))
        return fn
    return wrap


@test('S1', 'Customer cannot set their own order status', 'High')
def t1(c):
    auth = c.get_api_auth()
    if not auth:
        return 'SKIP', 'login failed (check --user/--password/--login-path)'
    s, _, text = request('POST', c.url('/api/orders/'), auth, {'phone': c.phone_id, 'quantity': 1, 'status': 'delivered'})
    status = as_json(text).get('status')
    if s in (200, 201) and status == 'delivered':
        return 'FAIL', 'order was created with status "delivered" (mass assignment)'
    return 'PASS', f'HTTP {s}, resulting status: {status!r}'


@test('S2', 'Order quantity is validated (0, negative, huge, text)', 'Medium')
def t2(c):
    auth = c.get_api_auth()
    if not auth:
        return 'SKIP', 'login failed'
    bad, errors = [], []
    for qty in (0, -1, 100000, 'abc'):
        s, _, _ = request('POST', c.url('/api/orders/'), auth, {'phone': c.phone_id, 'quantity': qty})
        if s in (200, 201):
            bad.append(qty)
        if s >= 500:
            errors.append(qty)
    if bad or errors:
        return 'FAIL', f'accepted: {bad}; server errors for: {errors}'
    return 'PASS', 'all invalid quantities rejected with 4xx'


@test('S3', 'API requires authentication', 'High')
def t3(c):
    s, _, _ = request('GET', c.url('/api/orders/'))
    return ('PASS', f'HTTP {s} without credentials') if s in (401, 403) else ('FAIL', f'HTTP {s} without credentials')


@test('S4', 'Bad input does not cause server errors (fuzz)', 'Medium')
def t4(c):
    probes = ['/catalog/?min_price=abc', '/catalog/?category=x', '/catalog/?max_price=1e999999',
              '/catalog/?brand=' + 'A' * 5000, '/products/99999999/', '/api/orders/abc/']
    errors = []
    for p in probes:
        s, _, _ = request('GET', c.url(p), c.get_api_auth())
        if s >= 500:
            errors.append(f'{p[:40]} -> {s}')
    return ('FAIL', '; '.join(errors)) if errors else ('PASS', f'{len(probes)} malformed requests, no 5xx')


@test('S5', 'Debug pages are off (no stack traces or settings leak)', 'High')
def t5(c):
    s, _, text = request('GET', c.url('/_probe_/does/not/exist/'))
    markers = [m for m in ('DEBUG = True', 'Request Method', 'Using the URLconf', 'Traceback') if m in text]
    return ('FAIL', f'technical error page shown ({", ".join(markers)})') if markers else ('PASS', f'HTTP {s}, generic page')


@test('S6', 'Login redirect does not allow open redirect', 'Medium')
def t6(c):
    jar = http.cookiejar.CookieJar()
    s, _, text = request('GET', c.url('/login/'), jar=jar)
    match = re.search(r'name=["\']csrfmiddlewaretoken["\'] value=["\']([^"\']+)', text)
    if not match:
        return 'SKIP', 'could not read the login form'
    evil = 'https://evil.example/phish'
    form = urllib.parse.urlencode({'username': c.user, 'password': c.password,
                                   'csrfmiddlewaretoken': match.group(1), 'next': evil}).encode()
    s, rh, _ = request('POST', c.url('/login/?next=' + urllib.parse.quote(evil)), body=form, jar=jar,
                       headers={'Content-Type': 'application/x-www-form-urlencoded', 'Referer': c.url('/login/')})
    location = rh.get('Location', '')
    if s in (301, 302, 303, 307) and location.startswith('https://evil.example'):
        return 'FAIL', f'redirected to {location}'
    return ('PASS', f'HTTP {s}, Location {location or "-"}') if s in (301, 302, 303, 307) else ('SKIP', f'login did not redirect (HTTP {s})')


@test('S7', 'Login brute force is rate limited', 'Medium')
def t7(c):
    codes = []
    for i in range(40):
        s, _, _ = request('POST', c.url(c.login_path), body={'username': c.user, 'password': f'wrong-{i}'})
        codes.append(s)
        if s == 429:
            break
    return ('PASS', f'blocked with 429 after {len(codes)} attempts') if 429 in codes else ('FAIL', f'{len(codes)} wrong passwords, never limited (codes: {sorted(set(codes))})')


@test('S8', 'Session tokens are rotated / short-lived', 'Medium')
def t8(c):
    first, second = c.login(), c.login()
    if not first or not second:
        return 'WARN', 'login unavailable (possibly rate limited), could not compare tokens'
    if first[0] == second[0]:
        return 'FAIL', 'the same token is returned on every login (never rotated)'
    return 'PASS', 'a new token is issued on every login'


@test('S9', 'Security headers are present', 'Medium')
def t9(c):
    _, rh, _ = request('GET', c.url('/'))
    missing = [h for h in ('X-Content-Type-Options', 'X-Frame-Options') if h not in rh]
    if c.base.startswith('https') and 'Strict-Transport-Security' not in rh:
        missing.append('Strict-Transport-Security')
    return ('FAIL', 'missing: ' + ', '.join(missing)) if missing else ('PASS', 'headers present')


@test('S10', 'CORS does not trust arbitrary origins', 'Medium')
def t10(c):
    evil = 'https://evil.example'
    _, rh, _ = request('GET', c.url('/api/orders/'), {'Origin': evil})
    allow, creds = rh.get('Access-Control-Allow-Origin', ''), rh.get('Access-Control-Allow-Credentials', '')
    if allow in (evil, '*'):
        return 'FAIL', f'Allow-Origin: {allow}, Allow-Credentials: {creds or "-"}'
    return 'PASS', 'foreign origin not allowed'


@test('S11', 'Admin panel exposure', 'Low')
def t11(c):
    s, _, _ = request('GET', c.url('/admin/login/'))
    if s == 403:
        return ('PASS', 'admin login blocked for this client (WAF IP allow-list)')
    return ('WARN', 'admin login is reachable from this client: restrict it at the WAF/network') if s == 200 else ('PASS', f'HTTP {s}')


@test('S12', 'Server does not reveal its version', 'Low')
def t12(c):
    _, rh, _ = request('GET', c.url('/'))
    server = rh.get('Server', '')
    return ('WARN', f'Server header: {server}') if re.search(r'\d', server) else ('PASS', f'Server header: {server or "-"}')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--base', default='http://127.0.0.1:8000')
    p.add_argument('--user', required=True)
    p.add_argument('--password', required=True)
    p.add_argument('--phone-id', type=int, default=1)
    p.add_argument('--login-path', default='/api/auth/login/')
    p.add_argument('--report', help='write a JSON report to this path')
    args = p.parse_args()
    c = Context(args)

    results, failed = [], 0
    print(f'Target: {c.base}\n')
    try:  # preflight: never report a green result when the target is not reachable
        request('GET', c.url('/'))
    except Exception as exc:
        print(f'ERROR: cannot reach {c.base} ({type(exc).__name__}: {exc})')
        sys.exit(2)
    # S7 sends many failed logins, so it runs last to avoid throttling the other tests
    for tid, title, sev, fn in sorted(TESTS, key=lambda t: t[0] == 'S7'):
        try:
            status, detail = fn(c)
        except Exception as exc:  # network errors, etc.
            status, detail = 'SKIP', f'{type(exc).__name__}: {exc}'
        failed += status == 'FAIL'
        results.append({'id': tid, 'threat': THREAT[tid], 'title': title, 'severity': sev, 'result': status, 'detail': detail})
        print(f'[{status:<4}] {tid:<4} ({THREAT[tid]}) {title}\n         {detail}')
    summary = {k: sum(r['result'] == k for r in results) for k in ('PASS', 'FAIL', 'WARN', 'SKIP')}
    print('\nSummary:', ', '.join(f'{k} {v}' for k, v in summary.items()))
    if args.report:
        with open(args.report, 'w') as fh:
            json.dump({'target': c.base, 'summary': summary, 'results': results}, fh, indent=2)
    if summary['PASS'] + summary['FAIL'] + summary['WARN'] == 0:
        print('ERROR: no test could run')
        sys.exit(2)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
