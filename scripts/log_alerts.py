#!/usr/bin/env python3
"""Detect attacks in TechMarket's JSON audit logs and ModSecurity (WAF) JSON audit lines.

Reads log lines from a file or stdin ("docker compose logs" prefixes are handled):

    docker compose logs --no-color web | python scripts/log_alerts.py
    python scripts/log_alerts.py app.log --window 60

Exit code 1 when at least one alert fires, so it also works as a scheduled check.
Standard library only.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime

LOGIN_HINTS = ('/login', '/auth/')


def parse_time(value):
    for fmt in ('%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%dT%H:%M:%S'):
        try:
            return datetime.strptime(value, fmt).timestamp()
        except (TypeError, ValueError):
            continue
    return None


def read_events(stream):
    for line in stream:
        start = line.find('{')
        if start < 0:
            continue
        try:
            yield json.loads(line[start:])
        except ValueError:
            continue


def burst(timestamps, window, threshold):
    """True if `threshold` events fall inside any `window`-second span."""
    timestamps = sorted(timestamps)
    for i in range(len(timestamps) - threshold + 1):
        if timestamps[i + threshold - 1] - timestamps[i] <= window:
            return True
    return False


def analyse(events, window, brute, errors, probes, waf):
    by_ip = {k: defaultdict(list) for k in ('login_fail', 'throttled', 'admin_probe', 'waf_block')}
    server_errors = []
    for e in events:
        ts = parse_time(e.get('time'))
        if 'transaction' in e:  # ModSecurity JSON audit record
            tx = e['transaction']
            code = tx.get('response', {}).get('http_code')
            ts = ts or datetime.now().timestamp()
            if code in (403, 406):
                by_ip['waf_block'][tx.get('client_ip', '?')].append(ts)
            continue
        if ts is None or e.get('logger') != 'audit':
            continue
        ip, path, status = e.get('ip') or '?', e.get('path', ''), e.get('status')
        if e.get('event') == 'http_request':
            if status == 401 and any(h in path for h in LOGIN_HINTS):
                by_ip['login_fail'][ip].append(ts)
            if status == 429:
                by_ip['throttled'][ip].append(ts)
            if path.startswith('/admin') and status in (301, 302, 401, 403, 404) and e.get('user') is None:
                by_ip['admin_probe'][ip].append(ts)
            if isinstance(status, int) and status >= 500:
                server_errors.append(ts)
    alerts = []
    for ip, times in by_ip['login_fail'].items():
        if burst(times, window, brute):
            alerts.append(('HIGH', 'brute_force', f'{len(times)} failed logins from {ip}'))
    for ip, times in by_ip['throttled'].items():
        if burst(times, window, brute):
            alerts.append(('MEDIUM', 'rate_limited', f'{len(times)} throttled requests from {ip} (possible flooding)'))
    for ip, times in by_ip['admin_probe'].items():
        if burst(times, window, probes):
            alerts.append(('MEDIUM', 'admin_probe', f'{len(times)} unauthenticated /admin requests from {ip}'))
    for ip, times in by_ip['waf_block'].items():
        if burst(times, window, waf):
            alerts.append(('HIGH', 'waf_blocks', f'{len(times)} requests blocked by the WAF from {ip}'))
    if burst(server_errors, window, errors):
        alerts.append(('MEDIUM', 'error_burst', f'{len(server_errors)} server errors (5xx) in the log'))
    return alerts


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('logfile', nargs='?', help='log file (default: stdin)')
    p.add_argument('--window', type=int, default=60, help='seconds (default 60)')
    p.add_argument('--brute', type=int, default=5, help='failed logins / throttled requests per window')
    p.add_argument('--errors', type=int, default=10, help='5xx responses per window')
    p.add_argument('--probes', type=int, default=3, help='admin probes per window')
    p.add_argument('--waf', type=int, default=3, help='WAF blocks per window')
    p.add_argument('--json', action='store_true', help='print alerts as JSON')
    args = p.parse_args()
    stream = open(args.logfile) if args.logfile else sys.stdin
    alerts = analyse(read_events(stream), args.window, args.brute, args.errors, args.probes, args.waf)
    if args.json:
        print(json.dumps([{'severity': s, 'type': t, 'detail': d} for s, t, d in alerts], indent=2))
    elif alerts:
        for severity, kind, detail in alerts:
            print(f'[ALERT {severity}] {kind}: {detail}')
    else:
        print('No alerts.')
    sys.exit(1 if alerts else 0)


if __name__ == '__main__':
    main()
