"""Локальный сервер «Мои активы».
Запуск: python server/server.py  (или start.bat). Открывает http://127.0.0.1:8765
Отдаёт приложение и /api/prices со свежими ценами: монеты (yes-coin.kz и цены Нацбанка из каталога AgAuTa),
фото монет (nationalbank.kz), акции (KASE), золото и курс (Нацбанк)."""
import json, os, sys, threading, time, webbrowser, traceback
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
sys.path.insert(0, os.path.dirname(__file__))
import market
try: sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
except Exception: pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'data', 'live_cache.json')
PORT = int(os.environ.get('PORT', 8765))
TTL = {'kase': 15 * 60, 'gold': 60 * 60, 'usd': 60 * 60, 'coins': 6 * 3600, 'nbprice': 6 * 3600, 'nbimg': 24 * 3600}
REG = json.load(open(os.path.join(ROOT, 'data', 'registry.json'), encoding='utf-8'))
lock = threading.Lock()
try: cache = json.load(open(CACHE, encoding='utf-8'))
except Exception: cache = {}

def fetch(name):
    if name == 'kase': return market.kase()
    if name == 'gold':
        p, d = market.gold(); return {'p': p, 'd': d}
    if name == 'usd': return market.usd()
    if name == 'coins':
        return {k: {kk: v[kk] for kk in ('p', 'url', 'title')} for k, v in market.match(REG, market.yes_coin()).items()}
    if name == 'nbprice':
        return {k: v['p'] for k, v in market.match_attrs(REG, market.agauta(), ['p']).items()}
    if name == 'nbimg':
        return {k: [v['img'], v['back']] for k, v in market.match_attrs(REG, market.nb_catalog(), ['img', 'back']).items()}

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

class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw): super().__init__(*a, directory=ROOT, **kw)
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith('/api/prices'):
            try:
                body = json.dumps(refresh('force=1' in self.path), ensure_ascii=False).encode()
                self.send_response(200)
            except Exception:
                traceback.print_exc(); body = b'{}'; self.send_response(500)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body); return
        if self.path in ('/', ''): self.path = '/index.html'
        if not self.path.startswith('/index.html'): self.send_error(404); return
        super().do_GET()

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
