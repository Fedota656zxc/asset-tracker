"""Сбор данных: каталог монет (AgAuTa) с фото (nationalbank.kz), акции (kase.kz), золото и курс (nationalbank.kz).
Только стандартная библиотека Python."""
import re, html, json, hashlib, math, time, urllib.request, concurrent.futures as cf, difflib
from calendar import timegm
from datetime import date, datetime, timezone
from urllib.parse import quote, urlencode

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

def get(url, timeout=30, tries=3, headers=UA):
    """Страница как текст. Сайты иногда не отвечают — пробуем ещё раз с паузой."""
    req = urllib.request.Request(url, headers=headers)
    for i in range(tries):
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()).read().decode('utf-8', 'replace')
        except Exception:
            if i == tries - 1: raise
            time.sleep(3 * (i + 1))

def clean(s):
    return html.unescape(re.sub(r'<[^>]+>', ' ', s)).strip()

def num(s):
    s = s.replace('\xa0', '').replace(' ', '').replace(',', '.')
    try: return float(s)
    except ValueError: return None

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

STOCK_SYMBOL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,31}')
US_STOCK_SYMBOL = re.compile(r'[A-Z0-9][A-Z0-9 .^/_-]{0,31}')
US_EXCHANGES = {'nasdaq', 'nyse'}
KASE_CHART = 'https://kase.kz/tv-charts/securities/history'
NASDAQ_API = 'https://api.nasdaq.com/api'
NASDAQ_HEADERS = {
    **UA,
    'Accept': 'application/json',
    'Origin': 'https://www.nasdaq.com',
    'Referer': 'https://www.nasdaq.com/',
}

def nasdaq_data(path, params):
    payload = json.loads(get(NASDAQ_API + path + '?' + urlencode(params),
                             timeout=10, tries=1, headers=NASDAQ_HEADERS))
    if not isinstance(payload, dict) or not isinstance(payload.get('status'), dict):
        raise ValueError('Nasdaq вернула неизвестный формат')
    return payload

def nasdaq_number(value):
    if not isinstance(value, str):
        return None
    result = num(value.replace('$', '').replace('%', '').replace(',', ''))
    return result if result is not None and math.isfinite(result) else None

def us_stocks(exchange):
    """Снимок цен и дневных изменений из скринера Nasdaq."""
    if exchange not in US_EXCHANGES:
        raise ValueError('неизвестная биржа')
    payload = nasdaq_data('/screener/stocks', {
        'exchange': exchange, 'tableonly': 'true', 'download': 'true',
    })
    data = payload.get('data')
    rows = data.get('rows') if isinstance(data, dict) else None
    if payload['status'].get('rCode') != 200 or not isinstance(rows, list) or not rows:
        raise ValueError('Nasdaq не вернула список бумаг')
    listings = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ticker, name = row.get('symbol'), row.get('name')
        if not isinstance(ticker, str) or not US_STOCK_SYMBOL.fullmatch(ticker) or not isinstance(name, str):
            continue
        listings.append((nasdaq_number(row.get('marketCap')) or 0, {
            't': ticker, 'n': name, 'p': nasdaq_number(row.get('lastsale')),
            'change': nasdaq_number(row.get('pctchange')),
        }))
    if not listings:
        raise ValueError('В списке Nasdaq нет корректных бумаг')
    return [row for _, row in sorted(listings, key=lambda listing: -listing[0])]

def us_stock_history(symbol, until=None):
    """Дневные цены Nasdaq для бумаг NASDAQ и NYSE в том же формате, что и KASE."""
    if not US_STOCK_SYMBOL.fullmatch(symbol):
        raise ValueError('неверный тикер')
    # В списке класс акций записан как BRK/B, а история Nasdaq использует BRK.B.
    code = quote(symbol.replace('/', '.'), safe='')
    today = datetime.now(timezone.utc).date()
    end = until or today
    # Для старых дат Nasdaq отдаёт полный ряд при запросе до сегодняшнего дня.
    # После загрузки оставляем только торговые дни до выбранной даты включительно.
    payload = nasdaq_data('/quote/' + code + '/historical', {
        'assetclass': 'stocks', 'fromdate': date.fromordinal(max(1, end.toordinal() - 370)).isoformat(),
        'todate': today.isoformat(), 'limit': 5000 if until else 500,
    })
    status = payload['status']
    messages = status.get('bCodeMessage')
    if status.get('rCode') == 400 and isinstance(messages, list) and any(
        isinstance(message, dict) and message.get('code') == 1001 for message in messages
    ):
        return []
    data = payload.get('data')
    table = data.get('tradesTable') if isinstance(data, dict) else None
    if status.get('rCode') != 200 or not isinstance(data, dict):
        raise ValueError('Nasdaq не вернула историю торгов')
    rows = table.get('rows') if isinstance(table, dict) else None
    if rows is None and data.get('totalRecords', 0) in (0, '0', None):
        return []
    if not isinstance(rows, list):
        raise ValueError('Nasdaq вернула неверный формат истории')
    points = {}
    cutoff = timegm(end.timetuple()) + 86400 - 1
    for row in rows:
        try:
            day = timegm(datetime.strptime(row['date'], '%m/%d/%Y').utctimetuple())
            close = nasdaq_number(row.get('close'))
            if close is not None and close > 0:
                points[day] = [day, close, nasdaq_number(row.get('low')), nasdaq_number(row.get('high'))]
        except (KeyError, TypeError, ValueError):
            continue
    if rows and not points:
        raise ValueError('Nasdaq вернула историю без корректных цен')
    return [points[day] for day in sorted(points) if day <= cutoff]

def stock_history(symbol, until=None):
    """Дневные цены из графика KASE. Каждая строка — дата UTC, закрытие, минимум, максимум."""
    if not STOCK_SYMBOL.fullmatch(symbol):
        raise ValueError('неверный тикер')
    end = timegm(until.timetuple()) + 86400 - 1 if until else int(time.time())
    query = urlencode({'symbol': 'ALL:' + symbol, 'resolution': 'D',
                       'from': end - 370 * 86400, 'to': end, 'countback': 300})
    data = json.loads(get(KASE_CHART + '?' + query, timeout=7, tries=1))
    if not isinstance(data, dict):
        raise ValueError('KASE вернула неверный формат истории')
    if data.get('s') == 'no_data':
        return []
    columns = [data.get(key) for key in ('t', 'c', 'l', 'h')]
    if data.get('s') != 'ok' or not all(isinstance(col, list) for col in columns):
        raise ValueError('KASE вернула неверный формат истории')
    if len({len(col) for col in columns}) != 1:
        raise ValueError('даты и цены в истории KASE не совпадают')

    def price(value):
        if type(value) in (int, float) and math.isfinite(value) and value > 0:
            return value
        return None

    rows = {}
    for day, close, low, high in zip(*columns):
        close = price(close)
        if type(day) is int and 0 < day <= end and close is not None:
            rows[day] = [day, close, price(low), price(high)]
    if not rows:
        raise ValueError('KASE вернула историю без корректных цен')
    return [rows[day] for day in sorted(rows)]

# ---------- золото и курс ----------
def gold():
    h = get('https://nationalbank.kz/ru/gold/zoloto')
    t = re.sub(r'\s+', ' ', clean(h))
    m = re.search(r'Стоимость 1 (\d{4}-\d\d-\d\d) (\d{1,3}(?: \d{3})*\.\d\d)', t)
    return (num(m.group(2)), m.group(1)) if m else (None, None)

def usd(day=None):
    day = day or date.today()
    h = get('https://nationalbank.kz/rss/get_rates.cfm?fdate=' + day.strftime('%d.%m.%Y'),
            timeout=10, tries=1)
    m = re.search(r'<title>USD</title>\s*<description>([\d.,]+)', h)
    price = num(m.group(1)) if m else None
    return price if price and price > 0 else None

# ---------- фото монет с nationalbank.kz ----------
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

_LAT = [('sh', 'ш'), ('ch', 'ч'), ('a', 'а'), ('á', 'а'), ('b', 'б'), ('c', 'ц'), ('d', 'д'), ('e', 'е'), ('f', 'ф'),
        ('g', 'г'), ('ǵ', 'г'), ('h', 'х'), ('i', 'и'), ('ı', 'ы'), ('j', 'ж'), ('k', 'к'), ('l', 'л'), ('m', 'м'),
        ('n', 'н'), ('ń', 'н'), ('o', 'о'), ('ó', 'о'), ('p', 'п'), ('q', 'к'), ('r', 'р'), ('s', 'с'), ('t', 'т'),
        ('u', 'у'), ('ú', 'у'), ('v', 'в'), ('w', 'в'), ('x', 'кс'), ('y', 'ы'), ('ý', 'у'), ('z', 'з')]
_KZ = str.maketrans('әғқңөұүһіё', 'агкноуухие')

def _norm(s):
    """Нижний регистр, без скобок; казахская латиница и кириллица -> упрощённая русская кириллица."""
    s = re.sub(r'\([^)]*\)', ' ', (s or '').lower())
    for a, b in _LAT: s = s.replace(a, b)
    s = s.translate(_KZ)
    return ' '.join(re.findall(r'[а-я0-9]+', s))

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

# ---------- новый каталог: монеты из AgAuTa, фото с nationalbank.kz ----------

def _fine(metal, el):
    m = re.search(el + r'\s*(\d{3})(?:[.,](\d))?', metal or '')
    return float(m.group(1) + '.' + (m.group(2) or '0')) / 1000 if m else 0

def catalog():
    """Каталог монет РК из AgAuTa (classy-dango-d9c21e.netlify.app). Цена — цена реализации Нацбанка."""
    out = []
    for c in json.loads(get(AGAUTA)):
        name = c.get('title_ru') or c.get('title') or ''
        nom = re.sub(r'\D', '', str(c.get('nominal') or ''))
        date = str(c.get('prod_date') or '')
        metal, w = c.get('metal') or '', float(c.get('weight') or 0)
        key = f"{name}|{nom}|{date}|{metal}|{w}"
        only = len(re.findall(r'\b(Au|Ag)\b', metal)) <= 1   # у биметаллических вес металла неизвестен
        out.append({'id': 'k' + hashlib.sha1(key.encode('utf-8')).hexdigest()[:10], 'name': name, 'year': date[:4],
                    'date': date, 'nom': nom, 'metal': metal, 'w': w,
                    'au': round(w * _fine(metal, 'Au'), 3) if only else 0, 'ag': round(w * _fine(metal, 'Ag'), 3) if only else 0,
                    'q': c.get('quality') or '', 'tir': str(c.get('circulation') or ''), 'ser': c.get('series') or '',
                    'sell': c.get('price') or None})
    seen = set()
    for r in out:                                   # одинаковые записи — разводим id
        while r['id'] in seen: r['id'] += 'x'
        seen.add(r['id'])
    return out

def catalog_images(cat):
    """{id: [аверс, реверс]} — фото с nationalbank.kz для монет каталога."""
    return {k: [v['img'], v['back']] for k, v in match_attrs(cat, nb_catalog(), ['img', 'back']).items()}
