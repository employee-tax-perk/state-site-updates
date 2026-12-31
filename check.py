"""Checks the states' payroll tax sign-up sites and writes updates.json.

The State Payroll Setup page (https://state-payroll-setup.github.io) reads updates.json when someone opens it.

sites.json    what to check, one entry per sign-up site
notes.json    hand-written wording for closings we already know the story of
state.json    the last results, so one bad load never counts as a closing
updates.json  what the page shows

Nothing changes on one bad load. After two bad checks in a row, at least 75 minutes apart, a site is listed as not
working ("err"). It becomes "closed" when it has been that way for 20 hours, or when notes.json has the state's own
notice ("c": 1, with the link to it in "l"). It counts as open again after two good checks in a row.
Sites that never let an automatic check in are listed under "skip". Their entries only change by hand, in updates.json.

GitHub can start a scheduled check hours late, or skip it, so the schedule asks for one every hour and most of them have
nothing to do: a scheduled check only goes ahead between 6 AM and 8 PM Eastern, 100 minutes or more after the last one.
"""
import concurrent.futures as cf
import datetime as dt
import html
import http.cookiejar
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
UA = 'Mozilla/5.0 (compatible; HURF-StatePayrollSetup/1.0; +https://state-payroll-setup.github.io)'
NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
TODAY = NOW.astimezone(ZoneInfo('America/New_York')).date()
GAP = 75 * 60
LONG = 20 * 3600
REST = 100 * 60

SERVER = {500, 502, 503, 504, 520, 521, 522, 523, 524, 530}
DOWN = re.compile(r'(temporarily|currently|is|are) (unavailable|offline|down for|closed for)|temporarily down|(scheduled|system|emergency|undergoing) maintenance|down for maintenance|service unavailable|be back (soon|shortly)', re.I)
ROBOT = re.compile(r'just a moment|pardon our interruption|not a robot|access denied|request rejected|captcha|enable javascript and cookies|attention required|incapsula|you have been blocked|not allowed', re.I)


def load(name, default):
    try:
        with open(os.path.join(HERE, name), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write(name, data):
    path = os.path.join(HERE, name)
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write('\n')
    os.replace(path + '.new', path)


def words(page):
    page = re.sub(r'(?is)<(script|style|noscript|template)\b.*?</\1>|<!--.*?-->', ' ', page)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', page))).strip()


def fetch(url):
    """One polite page load. s = status (0 when nothing answered)."""
    jar = urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
    opener = urllib.request.build_opener(jar)
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml', 'Accept-Language': 'en-US,en;q=0.8'})
    out = {'s': 0, 'to': url, 'title': '', 'text': '', 'err': ''}
    try:
        try:
            r = opener.open(req, timeout=30)
        except urllib.error.HTTPError as e:
            r = e
        body = r.read(700_000).decode('utf-8', 'replace')
        out['s'], out['to'] = r.status if hasattr(r, 'status') else r.code, r.geturl()
        m = re.search(r'(?is)<title[^>]*>(.*?)</title>', body)
        out['title'], out['text'] = words(m.group(1))[:200] if m else '', words(body)
    except Exception as e:  # noqa: BLE001 - every failure to answer is a result here
        out['err'] = f'{type(e).__name__}: {e}'[:160]
    return out


def judge(r, bad=None):
    """ok, bad, gone, silent (nothing answered) or blocked (it answered, but not to us)."""
    all_ = ' '.join((r['to'], r['title'], r['text']))
    if bad and re.search(bad, all_, re.I):
        return 'bad'
    short = len(r['text']) < 1500
    if r['s'] in (404, 410):
        return 'gone'
    if short and ROBOT.search(all_):
        return 'blocked'
    if r['s'] in SERVER:
        return 'bad'
    if r['s'] == 200:
        if DOWN.search(r['title']) or (short and DOWN.search(r['text'])):
            return 'bad'
        return 'ok'
    if r['s'] == 0:
        return 'blocked' if 'CERTIFICATE' in r['err'] else 'silent'
    return 'blocked'


def look(site):
    res = []
    for c in site['check']:
        v = judge(fetch(c['url']), c.get('bad'))
        if v in ('bad', 'gone', 'silent'):  # one hiccup is not news
            time.sleep(20)
            v = judge(fetch(c['url']), c.get('bad'))
        res.append(v)
    for v in ('gone', 'bad', 'silent', 'blocked'):
        if v in res:
            return v
    return 'ok'


def notice(site):
    """The date a state last touched its own notice."""
    n = site.get('notice')
    if not n:
        return ''
    m = re.search(n['date'], fetch(n['url'])['text'])
    if not m:
        return ''
    for f in ('%B %d, %Y', '%m/%d/%y', '%b %d, %Y'):
        try:
            return dt.datetime.strptime(m.group(1), f).date().isoformat()
        except ValueError:
            pass
    return ''


def nice(iso):
    d = dt.date.fromisoformat(iso)
    return f'{d:%B} {d.day}'


def label(site):
    q, n = site['q'], site['n']
    if site.get('site'):
        return site['site']
    if 'w' in q and 'u' in q:
        return f"{n}'s sign-up page for withholding and unemployment"
    if 'u' in q:
        return f"{n}'s unemployment sign-up page"
    if 'w' in q:
        return f"{n}'s withholding sign-up page"
    return f"{n}'s sign-up page for {site.get('o', 'paid leave')}"


def call(site):
    return f"call {site['ph']}" if site.get('ph') else 'call the state'


def due(last):
    if os.environ.get('GITHUB_EVENT_NAME') != 'schedule':
        return True
    if not 6 <= NOW.astimezone(ZoneInfo('America/New_York')).hour < 20:
        return False  # many of these sites are down for upkeep at night
    return not last or (NOW - dt.datetime.fromisoformat(last.replace('Z', '+00:00'))).total_seconds() >= REST


def main():
    sites, notes = load('sites.json', []), load('notes.json', {})
    old, up = load('state.json', {}), load('updates.json', {'now': [], 'log': []})
    if not due(up.get('checked')):
        print(f"Nothing to do. The last check was {up.get('checked')}.")
        return 0
    with cf.ThreadPoolExecutor(10) as pool:
        found = dict(zip([s['id'] for s in sites], pool.map(look, sites)))
        dates = dict(zip([s['id'] for s in sites], pool.map(notice, sites)))
    if sum(v == 'ok' for v in found.values()) < len(sites) * .3:
        print('Most pages did not load, so the trouble is probably on this side. Nothing was changed.')
        return 1

    now, log, state, skip = {e['id']: e for e in up['now']}, list(up['log']), {}, []
    for s in sites:
        i, v = s['id'], found[s['id']]
        was = old.get(i, {})
        if v == 'silent' and not was.get('ok'):
            v = 'blocked'  # it has never answered us, so this says nothing about the site
        kind = {'ok': 'open', 'bad': 'closed', 'silent': 'closed', 'gone': 'moved'}.get(v)
        ok = NOW.isoformat() if v == 'ok' else was.get('ok') or ''
        me = {'saw': v, 'kind': kind or was.get('kind', ''), 'since': was.get('since', ''), 'n': was.get('n', 0), 'ok': ok if isinstance(ok, str) else NOW.isoformat()}
        if kind:
            if kind == was.get('kind'):
                me['n'] += 1
            else:
                me['n'], me['since'] = 1, NOW.isoformat()
        elif not me['ok'] or NOW - dt.datetime.fromisoformat(me['ok']) > dt.timedelta(days=5):
            skip.append(i)  # it blocks us every time, not just today
        state[i] = me
        age = (NOW - dt.datetime.fromisoformat(me['since'])).total_seconds() if me['since'] else 0
        sure = kind and me['n'] >= 2 and age >= GAP

        if i in now and dates[i]:
            now[i]['n'] = dates[i]
        if not sure:
            continue
        if kind == 'open' and i in now:
            was_ = now.pop(i)
            if was_['s'] == 'err':
                continue  # a short hiccup, and nobody was told it closed
            t = s.get('back', f"{label(s)} is open again. It had been down since {{d}}.").format(d=nice(was_['d']))
            log.insert(0, {'id': f'{i}-open-{TODAY}', 'k': s['k'], 'q': s['q'], 's': 'open', 'd': TODAY.isoformat(), 't': t, 'l': s['link']})
        elif kind == 'closed' and (i not in now or now[i]['s'] in ('moved', 'err')):
            d = dt.datetime.fromisoformat(me['since']).astimezone(ZoneInfo('America/New_York')).date().isoformat()
            long = age >= LONG
            now[i] = {'id': i, 'k': s['k'], 'q': s['q'], 's': ('part' if s.get('part') else 'closed') if long else 'err', 'd': d,
                      't': f"{label(s)} {f'has not worked since {nice(d)}' if long else 'was not working at our last two checks'}.".replace('has not', "hasn't").replace('was not', "wasn't"),
                      'w': f"If it can't wait, {call(s)} and ask how to sign up without the website.", 'l': s['link']}
        elif kind == 'moved' and i not in now:
            now[i] = {'id': i, 'k': s['k'], 'q': s['q'], 's': 'moved', 'd': TODAY.isoformat(),
                      't': f"The link to {label(s)} stopped working, so the state may have moved it.", 'w': f"Start from the state's home page, or {call(s)}. Alex will fix the link here.", 'l': s['link']}

    for i, e in now.items():  # our own wording wins while it is about the same closing
        n = notes.get(i)
        if n and n.get('d') == e['d']:
            e.update({x: n[x] for x in ('t', 'w', 'p', 'l', 'c') if n.get(x)})
            if e.get('c') and e['s'] == 'err':
                e['s'] = 'closed'
    names = {s['id']: s for s in sites}
    cut = (TODAY - dt.timedelta(days=120)).isoformat()
    out = {'v': 1, 'checked': NOW.isoformat().replace('+00:00', 'Z'),
           'now': sorted((e for e in now.values() if e['id'] in names), key=lambda e: names[e['id']]['n']),
           'log': [e for e in log if e['d'] >= cut][:40],
           'skip': sorted(skip)}
    write('state.json', state)
    write('updates.json', out)

    count = {}
    for v in found.values():
        count[v] = count.get(v, 0) + 1
    print('Results:', count)
    print('Not fine:', {i: v for i, v in found.items() if v != 'ok'})
    print('Closed now:', [f"{e['id']} since {e['d']}" for e in out['now']])
    print('Newest changes:', [e['t'] for e in out['log'][:3]])
    return 0


if __name__ == '__main__':
    sys.exit(main())
