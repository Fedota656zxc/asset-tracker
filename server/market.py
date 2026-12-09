"""Сбор рыночных цен: монеты (yes-coin.kz), акции (kase.kz), золото (nationalbank.kz). Только стандартная библиотека Python."""
import re, html, json, urllib.request, concurrent.futures as cf, difflib

UA = {'User-Agent': 'Mozilla/5.0 (asset-tracker local)'}

_ctx = None
def _ssl_context():
    """Python с python.org на macOS не видит системные сертификаты, пока не запущен
    «Install Certificates.command». Тогда берём корневые сертификаты из связки ключей macOS."""
    global _ctx
    if _ctx is None:
        import ssl, sys, subprocess, tempfile, os
        _ctx = ssl.create_default_context()
        if sys.platform == 'darwin' and not _ctx.get_ca_certs():
            try:
                import certifi
                _ctx = ssl.create_default_context(cafile=certifi.where())
            except ImportError:
                pem = subprocess.run(['/usr/bin/security', 'find-certificate', '-a', '-p',
                                      '/System/Library/Keychains/SystemRootCertificates.keychain'],
                                     capture_output=True, text=True).stdout
                if pem:
                    f = os.path.join(tempfile.gettempdir(), 'moi-aktivy-roots.pem')
                    open(f, 'w').write(pem)
                    _ctx = ssl.create_default_context(cafile=f)
    return _ctx

def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()).read().decode('utf-8', 'replace')

def clean(s):
    return html.unescape(re.sub(r'<[^>]+>', ' ', s)).strip()

def num(s):
    s = s.replace('\xa0', '').replace(' ', '').replace(',', '.')
    try: return float(s)
    except ValueError: return None

# ---------- монеты ----------
YC = 'https://yes-coin.kz'
def yc_page(p):
    h = get(f'{YC}/catalog/monety-kazahstana/?p={p}')
    out = []
    for chunk in h.split('item-card__inner')[1:]:
        t = re.search(r'<a([^>]*item-card__title[^>]*)>(.*?)</a>', chunk, re.S)
        href = re.search(r'href="([^"]+)"', t.group(1)) if t else None
        pr = re.search(r'rs-price-new">\s*([\d\s\xa0]+)', chunk)
        if not t or not pr or not href: continue
        im = re.search(r'class="rs-image"[^>]*src="([^"]+)"', chunk)
        out.append({'title': clean(t.group(2)), 'url': YC + href.group(1), 'p': num(pr.group(1)), 'img': YC + im.group(1) if im else ''})
    return out, h

def yes_coin():
    first, h = yc_page(1)
    last = max([int(x) for x in re.findall(r'\?p=(\d+)', h)] or [1])
    items = first
    with cf.ThreadPoolExecutor(6) as ex:
        for res, _ in ex.map(yc_page, range(2, last + 1)): items += res
    return [i for i in items if i['p']]

STOP = set('серия тенге монета монеты из серебра золота серебро золото нейзильбер нейзильбера proof года лет г гр в и на с о к по для рк казахстана'.split())
def words(s):
    s = s.lower().replace('ё', 'е')
    return {w for w in re.findall(r'[a-zа-яәіңғүұқөһ0-9]+', s) if len(w) > 2 and w not in STOP and not w.isdigit()}

def nominal(title):
    m = re.search(r'(\d[\d\s]*)\s*тенге', title)
    return re.sub(r'\D', '', m.group(1)) if m else None

def match(registry, items):
    """registry: [{id,name,nom,ser,...}] -> {id: {p,url,title}}"""
    by_nom = {}
    for r in registry: by_nom.setdefault(str(r.get('nom') or '').replace(' ', ''), []).append(r)
    out = {}
    for it in items:
        nom = nominal(it['title'])
        cands = by_nom.get(nom, []) if nom else registry
        tw = words(it['title'])
        ns = 'нейзильбер' in it['title'].lower() or it['p'] < 5000
        best, score = [], 0.0
        for r in cands:
            rw = words(r['name'] + ' ' + (r.get('ser') or ''))
            nw = words(r['name'])
            if not nw or not (tw & nw): continue
            precious = bool(r.get('au') or r.get('ag'))
            if ns and precious: continue
            sc = len(tw & rw) / len(tw | rw) + 0.5 * len(tw & nw) / len(nw)
            if not ns and not precious and not nom: continue
            sc += 0.2 * difflib.SequenceMatcher(None, r['name'].lower(), it['title'].lower()).ratio()
            if sc > score + 1e-9: best, score = [r], sc
            elif abs(sc - score) < 1e-9: best.append(r)
        if score >= 0.7:
            for r in best:
                if r['id'] not in out or out[r['id']]['s'] < score:
                    out[r['id']] = {'p': it['p'], 'url': it['url'], 'title': it['title'], 's': round(score, 2)}
    return out

# ---------- акции ----------
def kase():
    h = get('https://kase.kz/ru/markets/shares-and-adr-gdr')
    out = []
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', h, re.S):
        td = [re.sub(r'\s+', ' ', clean(x)) for x in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
        if len(td) >= 8 and ('акция' in td[3] or 'расписки' in td[3]):
            out.append({'t': td[0], 'n': td[1], 'kind': 'прив.' if 'привил' in td[3] else 'GDR' if 'расписки' in td[3] else '',
                        'cur': td[4], 'p': num(td[5]), 'd': '' if td[7] in ('–', '-') else td[7]})
    return out

# ---------- золото и курс ----------
def gold():
    h = get('https://nationalbank.kz/ru/gold/zoloto')
    t = re.sub(r'\s+', ' ', clean(h))
    m = re.search(r'Стоимость 1 (\d{4}-\d\d-\d\d) (\d{1,3}(?: \d{3})*\.\d\d)', t)
    return (num(m.group(2)), m.group(1)) if m else (None, None)

def usd():
    h = get('https://nationalbank.kz/rss/get_rates.cfm?fdate=' + __import__('datetime').date.today().strftime('%d.%m.%Y'))
    m = re.search(r'<title>USD</title>\s*<description>([\d.]+)', h)
    return float(m.group(1)) if m else None

# ---------- каталог монет: фото с nationalbank.kz, цены Нацбанка из каталога AgAuTa ----------
NB = 'https://nationalbank.kz'
NB_LISTS = ['kollekcionnye-monety-iz-serebra-new', 'kollekcionnye-monety-iz-zolota-new',
            'kollekcionnye-monety-iz-nedragocennyh-metallov-new',
            'kollekcionnye-monety-posvyashchennye-yubileynym-datam', 'investicionnye-monety-']
AGAUTA = 'https://arma64n.github.io/allkzcoins/data.json'

def _all_pages(url):
    """Страница и все её ?page=N."""
    first = get(url)
    last = max([int(x) for x in re.findall(r'[?&]page=(\d+)', first)] or [1])
    sep = '&' if '?' in url else '?'
    rest = [get(f'{url}{sep}page={p}') for p in range(2, last + 1)]
    return [first] + rest

def _nb_cards(html_):
    out = []
    for chunk in html_.split('class="card-coin card-coin')[1:]:
        t = re.search(r'card-coin__title">\s*(.*?)\s*</div>', chunk, re.S)
        if not t: continue
        rows = {clean(a).rstrip(':'): clean(b) for a, b in
                re.findall(r'<td class="text-gray">(.*?)</td>\s*<td class="text-right">(.*?)</td>', chunk, re.S)}
        front = re.search(r'card-coin__image--front" src="([^"]+)"', chunk)
        back = re.search(r'card-coin__image--back" src="([^"]+)"', chunk)
        date = rows.get('Дата выпуска в обращение', '')
        out.append({'name': clean(t.group(1)), 'year': date[-4:], 'nom': re.sub(r'\D', '', rows.get('Номинал', '')),
                    'metal': rows.get('Содержание металла', ''), 'w': num(re.sub(r'[^\d.,]', '', rows.get('Вес', ''))),
                    'img': NB + front.group(1) if front else '', 'back': NB + back.group(1) if back else ''})
    return out

def nb_catalog():
    """Все монеты из каталога nationalbank.kz с фото."""
    cats = set()
    for slug in NB_LISTS:
        for h in _all_pages(f'{NB}/ru/news/{slug}'):
            cats |= set(re.findall(r'/ru/catalog/categories/detail/(\d+)', h))
    cards = []
    with cf.ThreadPoolExecutor(6) as ex:
        for pages in ex.map(lambda c: _all_pages(f'{NB}/ru/catalog/categories/detail/{c}'), sorted(cats, key=int)):
            for h in pages: cards += _nb_cards(h)
    return [c for c in cards if c['img']]

def agauta():
    """Цены реализации Нацбанка из каталога AgAuTa (classy-dango-d9c21e.netlify.app)."""
    out = []
    for c in json.loads(get(AGAUTA)):
        if not c.get('price'): continue
        out.append({'name': c.get('title_ru') or c.get('title') or '', 'year': str(c.get('prod_date') or '')[:4],
                    'nom': re.sub(r'\D', '', str(c.get('nominal') or '')), 'metal': c.get('metal') or '',
                    'w': c.get('weight'), 'p': c['price']})
    return out

def _norm(s):
    s = re.sub(r'\([^)]*\)', ' ', (s or '').lower().replace('ё', 'е'))
    return ' '.join(re.findall(r'[a-zа-яәіңғүұқөһǵńúý0-9]+', s))

def _metal(s):
    s = (s or '').lower()
    return 'au' if 'au' in s else 'ag' if 'ag' in s else 'pd' if 'pd' in s else 'base'

def match_attrs(registry, items, keep):
    """Сопоставляет монеты по номиналу, году (±1), весу, металлу и названию. -> {id: {поля из keep}}"""
    idx = {}
    for r in registry:
        idx.setdefault(str(r.get('nom') or '').replace(' ', ''), []).append(r)
    gkey = lambda x: (str(x.get('nom') or '').replace(' ', ''), str(x.get('year') or ''),
                      round(float(x.get('w') or 0), 1), _metal(x.get('metal')))
    icount, rcount = {}, {}
    for it in items: icount[gkey(it)] = icount.get(gkey(it), 0) + 1
    for r in registry: rcount[gkey(r)] = rcount.get(gkey(r), 0) + 1
    out = {}
    for it in items:
        n, y = _norm(it['name']), int(it['year'] or 0)
        scored = []
        for r in idx.get(it['nom'], []):
            dy = abs(int(r['year']) - y) if r.get('year') else 0  # у инвестиционных монет года нет
            if dy > 1: continue
            wm = bool(r.get('w') and it.get('w') and abs(float(r['w']) - float(it['w'])) < 0.06
                      and _metal(r.get('metal')) == _metal(it.get('metal')))
            s = difflib.SequenceMatcher(None, _norm(r['name']), n).ratio() + 0.8 * wm - 0.2 * dy
            scored.append((s, wm, dy, r))
        if not scored: continue
        scored.sort(key=lambda x: -x[0])
        bs, _, _, best = scored[0]
        if bs < 0.95:
            # названия на разных языках: берём, только если и там, и там это единственная монета
            # с таким номиналом, годом, весом и металлом
            same = [x for x in scored if x[1] and x[2] == 0]
            if len(same) != 1 or icount[gkey(it)] != 1 or rcount[gkey(same[0][3])] != 1: continue
            bs, _, _, best = same[0]
        if best['id'] not in out or out[best['id']]['s'] < bs:
            out[best['id']] = {**{k: it[k] for k in keep}, 's': round(bs, 2)}
    return out
