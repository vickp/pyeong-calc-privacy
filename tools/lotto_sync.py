#!/usr/bin/env python3
"""Weekly Lotto 6/45 result sync for the Edenbit lotto app (com.edenbit.lottoqr).

Reads the same public JSON the dhlottery.co.kr result page (/lt645/result) loads,
one request per missing 10-draw window, and writes:
  lotto/draws.json   all draws, newest first
  lotto/latest.json  newest 20 draws (what the app polls)
Row format: [no, "YYYY-MM-DD", [n1..n6], bonus, [prize1..prize5 per game], [winners1..winners5]]
Usage: lotto_sync.py            # newest draws + up to 10 older windows (normal run)
       lotto_sync.py --all      # first-time backfill (polite: 2 s between requests)
"""
import json, os, sys, time, datetime, urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'lotto')
URL = 'https://www.dhlottery.co.kr/lt645/selectPstLt645InfoNew.do?srchDir=center&srchLtEpsd={}'
KST = datetime.timezone(datetime.timedelta(hours=9))
FIRST = datetime.datetime(2002, 12, 7, 20, 45, tzinfo=KST)


def expected_latest(now=None):
    """Newest draw whose results should be out (draw at 20:35 KST, allow until 21:00)."""
    now = now or datetime.datetime.now(KST)
    n = 1 + int((now - FIRST - datetime.timedelta(minutes=15)).total_seconds() // (7 * 86400))
    return max(n, 1)


def fetch(no):
    req = urllib.request.Request(URL.format(no), headers={
        'User-Agent': 'Mozilla/5.0 (compatible; edenbit-lotto-weekly-sync)',
        'X-Requested-With': 'XMLHttpRequest',
        'Referer': 'https://www.dhlottery.co.kr/lt645/result'})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = json.loads(r.read().decode('utf-8'))
    rows = []
    for d in (body.get('data') or {}).get('list') or []:
        nums = sorted(int(d['tm%dWnNo' % i]) for i in range(1, 7))
        ymd = str(d['ltRflYmd'])
        row = [int(d['ltEpsd']), '%s-%s-%s' % (ymd[:4], ymd[4:6], ymd[6:8]), nums, int(d['bnsWnNo']),
               [int(d.get('rnk%dWnAmt' % k) or 0) for k in range(1, 6)],
               [int(d.get('rnk%dWnNope' % k) or 0) for k in range(1, 6)]]
        if len(set(nums)) == 6 and all(1 <= x <= 45 for x in nums + [row[3]]):
            rows.append(row)
    return rows


def main():
    full = '--all' in sys.argv
    os.makedirs(ROOT, exist_ok=True)
    path = os.path.join(ROOT, 'draws.json')
    have = {}
    if os.path.exists(path):
        for r in json.load(open(path, encoding='utf-8'))['draws']:
            have[r[0]] = r
    target = expected_latest()
    recent = [n for n in range(max(1, target - 60), target + 1) if n not in have]
    older = [n for n in range(1, target + 1) if n not in have and n not in recent]
    # gentle history backfill: at most BACKFILL windows of 10 draws per run (newest gaps first)
    BACKFILL = 400 if full else 10
    picked, seen_windows = [], 0
    for n in sorted(older, reverse=True):
        if seen_windows >= BACKFILL: break
        if not picked or n <= picked[-1] - 10 or n not in range(picked[-1] - 9, picked[-1] + 1):
            seen_windows += 1
        picked.append(n)
    missing = recent + [n for n in picked if n not in recent]
    requests = 0
    fails = 0
    while missing and requests < 400 and fails < 4:
        top = max(missing)
        got = None
        for attempt in range(2):
            try:
                got = fetch(top); break
            except Exception as e:
                print('fetch %d failed (%d): %s' % (top, attempt + 1, e), flush=True); time.sleep(5)
        requests += 1
        if got is None:
            fails += 1; missing.remove(top); continue
        fails = 0
        if not got:
            print('no data for %d yet' % top); missing.remove(top); continue
        for r in got:
            have[r[0]] = r
        missing = [n for n in missing if n not in have and n != top]
        time.sleep(1.5)
    draws = sorted(have.values(), key=lambda r: -r[0])
    if not draws:
        print('nothing'); return 1
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    out = {'v': 1, 'latest': draws[0][0], 'count': len(draws), 'updated': now,
           'source': 'dhlottery.co.kr public result page data, collected weekly; not an official feed',
           'draws': draws}
    old = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else None
    if old and old.get('draws') == draws:
        print('unchanged, latest %d (expected %d), %d requests' % (draws[0][0], target, requests)); return 0
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    lat = dict(out); lat['draws'] = draws[:20]
    with open(os.path.join(ROOT, 'latest.json'), 'w', encoding='utf-8') as f:
        json.dump(lat, f, ensure_ascii=False, separators=(',', ':'))
    print('wrote latest %d (expected %d), %d draws, %d requests' % (draws[0][0], target, len(draws), requests))
    return 0


if __name__ == '__main__':
    sys.exit(main())
