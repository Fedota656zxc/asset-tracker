"""Локальный сервер «Мои активы».
Запуск: python server/server.py  (или start.bat). Открывает http://127.0.0.1:8765
Отдаёт приложение и /api/prices со свежими данными: каталог монет с ценами Нацбанка (AgAuTa),
фото монет (nationalbank.kz), акции (KASE), золото и курс (Нацбанк)."""
import json, os, sys, threading, time, webbrowser, traceback
from datetime import date
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, quote, urlsplit
sys.path.insert(0, os.path.dirname(__file__))
import market
import us_fallback
try: sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
except Exception: pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'data', 'live_cache.json')
HISTORY_DIR = Path(ROOT) / 'data' / 'stock_history'
HISTORY_TTL = 30 * 60
US_MARKET_DIR = Path(ROOT) / 'data' / 'us_market'
US_MARKET_TTL = 15 * 60
FX_DIR = Path(ROOT) / 'data' / 'usd_history'
PORT = int(os.environ.get('PORT', 8765))
TTL = {'kase': 15 * 60, 'gold': 60 * 60, 'usd': 60 * 60, 'catalog': 6 * 3600, 'nbimg': 24 * 3600}
REG = json.load(open(os.path.join(ROOT, 'data', 'registry.json'), encoding='utf-8'))
KASE = {row['t'] for row in json.load(open(os.path.join(ROOT, 'data', 'kase.json'), encoding='utf-8'))}
lock = threading.Lock()
stock_locks = {}
stock_lock = threading.Lock()
try: cache = json.load(open(CACHE, encoding='utf-8'))
except Exception: cache = {}

def fetch(name):
    if name == 'kase': return market.kase()
    if name == 'gold':
        p, d = market.gold(); return {'p': p, 'd': d}
    if name == 'usd': return market.usd()
    if name == 'catalog': return market.catalog()
    if name == 'nbimg':
        cat = (cache.get('catalog') or {}).get('data') or REG
        return market.catalog_images(cat)

def refresh(force=False):
    with lock:
        changed = False
        for name, ttl in TTL.items():
            c = cache.get(name)
            if force or not c or time.time() - c['ts'] > ttl:
                try:
                    data = fetch(name)
                    if data: cache[name] = {'ts': time.time(), 'data': data}; changed = True
                    print(f'[{time.strftime("%H:%M:%S")}] обновлено: {name}')
                except Exception as e:
                    print(f'[{time.strftime("%H:%M:%S")}] не удалось обновить {name}: {e}')
                    if cache.get(name): cache[name]['err'] = str(e)
        if changed:
            json.dump(cache, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False)
        return {k: {'ts': v['ts'], 'data': v['data'], 'err': v.get('err')} for k, v in cache.items()}

def has_stock(symbol):
    return symbol in KASE or any(row['t'] == symbol for row in cache.get('kase', {}).get('data', []))

def cached_stock_data(path, ttl, field, fetcher, force=False):
    with stock_lock:
        entry_lock = stock_locks.setdefault(path, threading.Lock())
    with entry_lock:
        try:
            previous = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(previous.get(field), list) or not isinstance(previous.get('ts'), (int, float)):
                previous = None
        except (OSError, ValueError, AttributeError):
            previous = None
        if not force and previous is not None and time.time() - previous['ts'] < ttl:
            return previous
        try:
            data = fetcher()
        except (OSError, ValueError) as error:
            print(f'Данные рынка {path.stem}: {error}')
            if previous and previous[field]:
                return {**previous, 'stale': True}
            raise
        result = {'ts': time.time(), **(data if isinstance(data, dict) else {field: data})}
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
                temporary = Path(file.name)
                json.dump(result, file, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            temporary.replace(path)
        except OSError as error:
            print(f'Не удалось сохранить данные рынка {path.stem}: {error}')
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        return result

def get_us_market(exchange, force=False):
    path = US_MARKET_DIR / (exchange + '.json')
    return cached_stock_data(path, US_MARKET_TTL, 'rows', lambda: us_fallback.quotes(exchange), force)

def get_stock_history(symbol, exchange='kase', until=None):
    if until is not None:
        fetcher = market.stock_history if exchange == 'kase' else us_fallback.history
        path = HISTORY_DIR / exchange / 'entry' / quote(symbol, safe='') / (until.isoformat() + '.json')
        return cached_stock_data(path, 24 * 3600, 'points', lambda: fetcher(symbol, until))
    if exchange == 'kase':
        path = HISTORY_DIR / (symbol + '.json')
        return cached_stock_data(path, HISTORY_TTL, 'points', lambda: market.stock_history(symbol))
    path = HISTORY_DIR / exchange / (quote(symbol, safe='') + '.json')
    return cached_stock_data(path, HISTORY_TTL, 'points', lambda: us_fallback.history(symbol))

def parse_market_date(text):
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text or parsed > date.today():
        raise ValueError('укажите дату в прошлом или сегодня')
    return parsed

def get_usd_rate(day):
    def fetch_rate():
        value = market.usd(day)
        if value is None:
            raise ValueError('Нацбанк не вернул курс доллара')
        return [value]
    cached = cached_stock_data(FX_DIR / (day.isoformat() + '.json'), 24 * 3600, 'rate', fetch_rate)
    return cached['rate'][0]

class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw): super().__init__(*a, directory=ROOT, **kw)
    def log_message(self, *a): pass
    def do_GET(self):
        target = urlsplit(self.path)
        if target.path == '/api/usd-rate':
            try:
                day = parse_market_date(parse_qs(target.query).get('date', [''])[0])
            except ValueError:
                self.send_json(400, {'error': 'Укажите дату в прошлом или сегодня'})
                return
            try:
                rate = get_usd_rate(day)
            except (OSError, ValueError):
                self.send_json(502, {'error': 'Курс Нацбанка за эту дату недоступен'})
                return
            self.send_json(200, {'date': day.isoformat(), 'rate': rate})
            return
        if target.path == '/api/us-market':
            fields = parse_qs(target.query)
            exchange = fields.get('exchange', [''])[0]
            if exchange not in market.US_EXCHANGES:
                self.send_json(404, {'error': 'Биржа отсутствует в каталоге'})
                return
            try:
                snapshot = get_us_market(exchange, fields.get('force') == ['1'])
            except (OSError, ValueError):
                self.send_json(502, {'error': 'Nasdaq не вернула список бумаг'})
                return
            self.send_json(200, snapshot)
            return
        if target.path == '/api/stock-history':
            fields = parse_qs(target.query)
            symbol = fields.get('symbol', [''])[0]
            exchange = fields.get('exchange', ['kase'])[0]
            if exchange not in market.US_EXCHANGES | {'kase'}:
                self.send_json(404, {'error': 'Биржа отсутствует в каталоге'})
                return
            try:
                until = parse_market_date(fields['until'][0]) if 'until' in fields else None
            except ValueError:
                self.send_json(400, {'error': 'Укажите дату в прошлом или сегодня'})
                return
            try:
                if exchange == 'kase':
                    known = market.STOCK_SYMBOL.fullmatch(symbol) and has_stock(symbol)
                else:
                    known = market.US_STOCK_SYMBOL.fullmatch(symbol) and any(
                        row['t'] == symbol for row in get_us_market(exchange)['rows']
                    )
                if not known:
                    self.send_json(404, {'error': 'Тикер отсутствует в каталоге биржи'})
                    return
                history = get_stock_history(symbol, exchange, until)
            except (OSError, ValueError):
                self.send_json(502, {'error': 'Источник не вернул историю торгов'})
                return
            self.send_json(200, history)
            return
        if self.path.startswith('/api/prices'):
            try:
                body = json.dumps(refresh('force=1' in self.path), ensure_ascii=False).encode()
                self.send_response(200)
            except Exception:
                traceback.print_exc(); body = b'{}'; self.send_response(500)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body); return
        if self.path in ('/', ''): self.path = '/index.html'
        p = self.path.split('?')[0]
        if not (p == '/index.html' or p == '/manifest.webmanifest'
                or (p.startswith('/icons/') and p.endswith('.png') and '..' not in p)):
            self.send_error(404); return
        super().do_GET()

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def loop():
    while True:
        time.sleep(15 * 60)
        try: refresh()
        except Exception: pass

if __name__ == '__main__':
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), H)
    url = f'http://127.0.0.1:{PORT}/'
    print(f'«Мои активы» работает: {url}')
    print('Первая загрузка цен занимает 15–20 секунд. Цены обновляются автоматически. Закройте это окно, чтобы остановить.')
    threading.Thread(target=loop, daemon=True).start()
    if '--no-browser' not in sys.argv: threading.Timer(1, lambda: webbrowser.open(url)).start()
    srv.serve_forever()
