#!/usr/bin/env python3
"""External HTTPS probe and README SVG generator (Python stdlib + curl).

No SSH, database access, Cloudflare token or third-party monitoring service.
The output directory belongs to a dedicated Git branch, not the application.
"""
import argparse
import json
import math
import re
import subprocess
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

HOST = 'distro-space.xyz'
URL = f'https://{HOST}/?uptime_probe=1'
MARKER = 'Distro.space — выбери свой Linux'.encode('utf-8').lower()
INTERVAL = 300
DAY = 86400
DAYS = 90
SLOW_MS = 1500
CACHED = {'HIT', 'STALE', 'UPDATING', 'REVALIDATED'}


def result(state, reason, ms=None, code=None):
    return {'state': state, 'reason': reason, 'ms': ms, 'http': code}


def classify(code, ms, headers, body, final_url):
    """Differentiate failed requests from ambiguous/blocked observations."""
    if headers.get('cf-mitigated', '').lower() == 'challenge':
        return result('unknown', 'Cloudflare challenge', code=code)
    if code in (401, 403, 429):
        return result('unknown', f'Probe blocked (HTTP {code})', code=code)
    if code != 200:
        return result('down', f'HTTP {code}', code=code)
    target = urlsplit(final_url)
    if target.scheme != 'https' or target.hostname != HOST:
        return result('down', 'Unexpected redirect', code=code)
    if MARKER not in body.lower():
        return result('down', 'Expected homepage title missing', code=code)
    if headers.get('cf-cache-status', '').upper() in CACHED:
        return result('unknown', 'Cached response; origin not verified', code=code)
    return result('slow' if ms >= SLOW_MS else 'up', 'OK', ms, code)


def probe():
    with tempfile.TemporaryDirectory() as directory:
        body = Path(directory) / 'body'
        headers = Path(directory) / 'headers'
        cmd = ['curl', '--silent', '--show-error', '--location', '--max-redirs', '3',
               '--proto', '=https', '--proto-redir', '=https', '--connect-timeout', '8',
               '--max-time', '20', '--max-filesize', '2097152', '--compressed',
               '--user-agent', 'Distro-space-Uptime/1.0',
               '--header', 'Cache-Control: no-cache', '--dump-header', str(headers),
               '--output', str(body), '--write-out', '%{http_code}\t%{time_total}\t%{url_effective}', URL]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        except subprocess.TimeoutExpired:
            return result('down', 'Probe timeout')
        except OSError:
            return result('unknown', 'Probe execution error')
        if proc.returncode:
            # Curl transport, DNS and TLS errors reflect external reachability.
            if proc.returncode in (5, 23, 26, 27, 48, 63):
                return result('unknown', f'Probe error (curl {proc.returncode})')
            return result('down', f'Connection error (curl {proc.returncode})')
        try:
            code, seconds, final_url = proc.stdout.strip().split('\t')
            code, ms = int(code), round(float(seconds) * 1000)
            # Only inspect the final header block after redirects or proxy CONNECT.
            blocks = re.split(r'\r?\n\r?\n', headers.read_text(encoding='latin-1'))
            last = [block for block in blocks if block.startswith('HTTP/')][-1]
            values = dict((k.strip().lower(), v.strip()) for k, v in
                          (line.split(':', 1) for line in last.splitlines()[1:] if ':' in line))
            return classify(code, ms, values, body.read_bytes(), final_url)
        except (ValueError, IndexError, OSError):
            return result('unknown', 'Invalid probe output')


def load_history(path):
    if not path.exists():
        return []
    rows = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(rows, list) or any(
            not isinstance(r, dict) or type(r.get('ts')) is not int or
            r.get('state') not in ('up', 'slow', 'down', 'unknown') or
            (r['state'] in ('up', 'slow') and
             (type(r.get('ms')) is not int or r['ms'] < 0)) for r in rows):
        raise ValueError('Invalid history.json; refusing to overwrite it')
    return rows


def update_history(rows, sample, now):
    # Use at most one observation per five-minute UTC slot. Never fill gaps.
    slot = now // INTERVAL * INTERVAL
    cutoff = now - DAYS * DAY
    indexed = {r['ts'] // INTERVAL: r for r in rows if cutoff <= r['ts'] <= now}
    indexed[slot // INTERVAL] = dict(sample, ts=now)
    return sorted(indexed.values(), key=lambda r: r['ts'])


def utc(ts, fmt='%Y-%m-%d %H:%M UTC'):
    return datetime.fromtimestamp(ts, timezone.utc).strftime(fmt)


def summarize(rows, now):
    rows = [r for r in rows if now - DAYS * DAY <= r['ts'] <= now]
    valid = [r for r in rows if r['state'] != 'unknown']
    successful = [r for r in valid if r['state'] in ('up', 'slow')]
    expected = DAYS * DAY // INTERVAL
    coverage = min(100, 100 * len(valid) / expected)
    ratio = 100 * len(successful) / len(valid) if valid else None
    # Count observed outage episodes; a missing/unknown slot breaks continuity.
    incidents = sum(r['state'] == 'down' and
                    (i == 0 or rows[i-1]['state'] != 'down' or
                     r['ts']//INTERVAL - rows[i-1]['ts']//INTERVAL > 1)
                    for i, r in enumerate(rows))
    recent = [r['ms'] for r in successful if r['ts'] > now - DAY]
    return ratio, coverage, incidents, round(sum(recent)/len(recent)) if recent else None


def daily_bars(rows, now):
    today = now // DAY * DAY
    buckets = defaultdict(list)
    for r in rows:
        buckets[r['ts'] // DAY * DAY].append(r)
    for i in range(DAYS):
        start = today - (DAYS - 1 - i) * DAY
        group = buckets[start]
        valid = [r for r in group if r['state'] != 'unknown']
        expected = min(DAY // INTERVAL, max(1, (now-start)//INTERVAL+1))
        failures = sum(r['state'] == 'down' for r in valid)
        slow = sum(r['state'] == 'slow' for r in valid)
        if failures:
            state = 'down' if failures == len(valid) else 'slow'
        elif slow:
            state = 'slow'
        elif len(valid) >= 0.8 * expected:
            state = 'up'
        else:
            state = 'unknown'
        yield start, state, len(valid), expected, failures


def hourly_points(rows, now):
    # 24 contiguous one-hour windows ending at the last observation.
    bins = [[] for _ in range(24)]
    for r in rows:
        age = now - r['ts']
        if 0 <= age < DAY and r['state'] in ('up', 'slow'):
            bins[23 - age // 3600].append(r['ms'])
    return [round(sum(b)/len(b)) if b else None for b in bins]


def render(rows, now, dark=False):
    bg, fg, muted, border, panel = (('#0d1117', '#f0f6fc', '#9198a1', '#30363d', '#161b22') if dark
                                    else ('#ffffff', '#1f2328', '#59636e', '#d0d7de', '#f6f8fa'))
    colors = {'up': '#3fb950' if dark else '#1a7f37',
              'slow': '#d29922' if dark else '#9a6700',
              'down': '#f85149' if dark else '#cf222e', 'unknown': muted}
    state = rows[-1]['state'] if rows else 'unknown'
    labels = {'up': 'Operational', 'slow': 'Degraded', 'down': 'Unavailable', 'unknown': 'Unverified'}
    reason = rows[-1]['reason'] if rows else 'Awaiting first check'
    ratio, coverage, incidents, latency = summarize(rows, now)
    text_ratio = f'{ratio:.2f}%' if ratio is not None else 'N/A'
    text_latency = f'{latency:,} ms' if latency is not None else 'N/A'
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="920" height="398" viewBox="0 0 920 398" role="img" aria-labelledby="title desc">',
           '<title id="title">Distro-space public service status</title>',
           f'<desc id="desc">Last result: {labels[state]}. Observed uptime: {text_ratio}. Coverage: {coverage:.1f} percent. Updated {utc(now)}.</desc>']
    def rect(x, y, w, h, fill, radius=0, stroke=None):
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}"' + (f' stroke="{stroke}"' if stroke else '') + '/>')
    def text(x, y, value, size=13, fill=fg, weight=400, anchor='start'):
        svg.append(f'<text x="{x}" y="{y}" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Arial,sans-serif" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{escape(str(value))}</text>')
    def line(x1, y1, x2, y2, color=border, dashed=False):
        svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}"' + (' stroke-dasharray="3 4"' if dashed else '') + '/>')
    def circle(x,y,r,fill):
        svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"/>')
    rect(0.5, 0.5, 919, 397, bg, 13, border)
    text(24, 34, 'Distro-space / Service status', 21, fg, 650)
    text(24, 55, 'distro-space.xyz  ·  Public HTTPS via Cloudflare', 12, muted)
    circle(720, 30, 5, colors[state]); text(896, 35, labels[state], 16, colors[state], 650, 'end')
    text(896, 55, reason, 11, muted, anchor='end')
    for i, (name, value, color, sub) in enumerate([
        ('Observed uptime · 90d', text_ratio, colors['up'] if ratio == 100 else fg, 'Successful / valid checks'),
        ('Avg. response · 24h', text_latency, fg, 'HTTPS · successful checks'),
        ('Incidents · 90d', str(incidents), fg, 'Observed outage episodes'),
        ('Coverage · 90d', f'{coverage:.1f}%', fg, 'Valid / scheduled slots')]):
        x = 24 + i*222
        rect(x, 72, 206, 84, panel, 8, border)
        text(x+12, 92, name, 12, muted, 550)
        text(x+12, 122, value, 25, color, 650)
        text(x+12, 144, sub, 10, muted)
    text(24, 181, 'Availability history', 14, fg, 600)
    text(896, 181, 'UTC · 90 calendar days', 11, muted, anchor='end')
    for i, (day, status, count, expected, failures) in enumerate(daily_bars(rows, now)):
        x = 24 + i*(872/90)
        svg.append(f'<rect x="{x:.2f}" y="192" width="7.4" height="27" rx="2" fill="{colors[status]}" opacity="{0.38 if status == "unknown" else 0.92}"><title>{utc(day, "%Y-%m-%d")}: {count}/{expected} valid checks, {failures} failed</title></rect>')
    text(24, 236, '89 days ago', 11, muted)
    text(896, 236, 'Today', 11, muted, anchor='end')
    for x, status, label in [(238,'up','Operational'),(365,'slow','Degraded / mixed'),(531,'down','Outage'),(630,'unknown','No / limited data')]:
        rect(x, 227, 8, 8, colors[status], 2); text(x+12, 235, label, 11, muted)
    line(24, 249, 896, 249)
    text(24, 270, 'Response time', 14, fg, 600)
    text(896, 270, 'Last 24h · hourly mean', 11, muted, anchor='end')
    points = hourly_points(rows, now)
    observed = [v for v in points if v is not None]
    peak = max(observed, default=0)
    top = max(100, math.ceil(peak / 100) * 100)
    x0, x1, y0, y1 = 78, 896, 286, 344
    for k in range(3):
        y = y1-(y1-y0)*k/2
        line(x0, y, x1, y, dashed=True)
        text(x0-8, y+4, f'{top*k/2:g} ms', 10, muted, anchor='end')
    prev = None
    for i, value in enumerate(points):
        if value is None:
            prev = None
            continue
        x = x0+(x1-x0)*i/23
        y = y1-(y1-y0)*value/top
        if prev:
            svg.append(f'<line x1="{prev[0]:.2f}" y1="{prev[1]:.2f}" x2="{x:.2f}" y2="{y:.2f}" stroke="{colors["up"]}" stroke-width="2" stroke-linecap="round"/>')
        circle(round(x,2), round(y,2), 2.5, colors['up'])
        prev = (x,y)
    if not observed:
        text(487, 318, 'No successful observations yet', 13, muted, anchor='middle')
    text(x0, 360, '24h ago', 10, muted)
    text(x1, 360, 'Now', 10, muted, anchor='end')
    line(24, 369, 896, 369)
    text(24, 386, 'External monitor · every 5 min (best effort)', 11, muted)
    text(896, 386, 'Updated: '+utc(now), 11, muted, anchor='end')
    svg.append('</svg>')
    return '\n'.join(svg)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    history = args.output / 'history.json'
    old = load_history(history)
    sample = probe()
    now = int(time.time())
    rows = update_history(old, sample, now)
    history.write_text(json.dumps(rows, ensure_ascii=False, separators=(',', ':'))+'\n', encoding='utf-8')
    for theme in ('light', 'dark'):
        (args.output/f'status-{theme}.svg').write_text(render(rows, now, theme=='dark'), encoding='utf-8')
    print(f'{utc(now)}: {sample["state"]} / {sample["reason"]} / {sample["ms"]} ms')
    # An outage is a valid observation, not a workflow error.


if __name__ == '__main__':
    main()
