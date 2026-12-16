"""Build static market data for Pages. No portfolio data or credentials are published."""
import argparse
import concurrent.futures
import csv
import io
import json
import math
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import market

DAY = 86400


def read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    temporary.replace(path)


def symbol_file(symbol):
    # Hex avoids slashes, dots, case-insensitive collisions and URL decoding differences.
    return symbol.encode('utf-8').hex() + '.json'


def directory(exchange):
    filename = 'nasdaqlisted' if exchange == 'nasdaq' else 'otherlisted'
    body = market.get('https://www.nasdaqtrader.com/dynamic/SymDir/' + filename + '.txt', timeout=20, tries=1)
    rows = []
    for row in csv.DictReader(io.StringIO(body), delimiter='|'):
        if row.get('Test Issue') != 'N' or row.get('ETF') != 'N':
            continue
        if exchange == 'nyse' and row.get('Exchange') != 'N':
            continue
        ticker = row.get('Symbol') if exchange == 'nasdaq' else row.get('ACT Symbol')
        if not ticker or not market.US_STOCK_SYMBOL.fullmatch(ticker):
            continue
        rows.append({'t': ticker, 'n': row['Security Name'], 'p': None, 'change': None})
    if not rows:
        raise ValueError('Empty exchange directory: ' + exchange)
    return rows


def yahoo_history(symbol, until=None):
    symbol = symbol.replace('/', '-').replace('.', '-')
    query = '?range=2y&interval=1d'
    if until:
        from calendar import timegm
        end = timegm(until.timetuple()) + DAY
        query = f'?period1={end - 371 * DAY}&period2={end}&interval=1d'
    data = json.loads(market.get('https://query1.finance.yahoo.com/v8/finance/chart/' + quote(symbol, safe='')
                                + query, timeout=12, tries=1))
    result = (data.get('chart', {}).get('result') or [None])[0]
    if not result:
        raise ValueError('Yahoo did not return history')
    values = result['indicators']['quote'][0]
    points = {}
    for index, timestamp in enumerate(result.get('timestamp') or []):
        def number(field):
            rows = values.get(field) or []
            value = rows[index] if index < len(rows) else None
            return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else None
        close = number('close')
        if close:
            day = timestamp // DAY * DAY
            points[day] = [day, close, number('low'), number('high')]
    if not points:
        raise ValueError('Yahoo returned no prices')
    return [points[key] for key in sorted(points)]


def history(exchange, symbol, previous):
    now = time.time()
    if previous and now - previous.get('checkedAt', previous.get('ts', 0)) < DAY:
        return previous
    # Yahoo is used for daily US charts; the Nasdaq screener still supplies live snapshots.
    try:
        points = market.stock_history(symbol) if exchange == 'kase' else yahoo_history(symbol)
        if not points and previous and previous.get('points'):
            raise ValueError('Empty history after previous successful fetch')
        return {'ts': now, 'checkedAt': now, 'points': points, 'stale': False,
                'source': 'KASE' if exchange == 'kase' else 'Yahoo Finance'}
    except Exception:
        if previous and previous.get('points'):
            return {**previous, 'stale': True, 'checkedAt': now - DAY + 3600}
        return {'ts': 0, 'checkedAt': now - DAY + 3600, 'points': [], 'unavailable': True,
                'source': 'KASE' if exchange == 'kase' else 'Yahoo Finance'}


def snapshot(exchange, previous):
    try:
        return {'ts': time.time(), 'rows': market.us_stocks(exchange), 'source': 'Nasdaq', 'stale': False}
    except Exception:
        try:
            return {'ts': time.time(), 'rows': directory(exchange), 'source': 'Yahoo Finance', 'daily': True}
        except Exception:
            if previous and previous.get('rows'):
                return {**previous, 'stale': True}
            raise


def build(root, workers=8):
    root = Path(root)
    prices = read(root / 'prices.json') or {}
    kase = prices.get('kase', {}).get('data') or json.loads(
        (Path(__file__).resolve().parents[1] / 'data/kase.json').read_text(encoding='utf-8'))
    markets = {exchange: snapshot(exchange, read(root / 'market' / (exchange + '.json')))
               for exchange in ('nasdaq', 'nyse')}
    listings = {'kase': kase, **{exchange: item['rows'] for exchange, item in markets.items()}}
    jobs = [(exchange, row['t']) for exchange, rows in listings.items() for row in rows]

    def collect(job):
        exchange, symbol = job
        path = root / 'history' / exchange / symbol_file(symbol)
        result = history(exchange, symbol, read(path))
        write(path, result)
        return exchange, symbol, result

    counts = {key: {'total': len(rows), 'available': 0, 'stale': 0, 'unavailable': 0} for key, rows in listings.items()}
    quotes = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for index, (exchange, symbol, result) in enumerate(pool.map(collect, jobs), 1):
            points = result['points']
            counts[exchange]['available' if points else 'unavailable'] += 1
            counts[exchange]['stale'] += bool(result.get('stale'))
            if points:
                last = points[-1][1]
                quotes[(exchange, symbol)] = {'p': last, 'change': (last / points[-2][1] - 1) * 100 if len(points) > 1 else None,
                                              'quoteDate': date.fromtimestamp(points[-1][0]).isoformat(),
                                              'ts': result['ts'], 'stale': result.get('stale', False)}
            if index % 100 == 0:
                print(f'History: {index}/{len(jobs)}', flush=True)
    # Fail instead of publishing a completely broken market as a successful update.
    for exchange, count in counts.items():
        if not count['available']:
            raise RuntimeError('No usable history for ' + exchange)
    for exchange, item in markets.items():
        if item.get('daily'):
            for row in item['rows']:
                row.update(quotes.get((exchange, row['t']), {}))
            item['ts'] = min((row['ts'] for row in item['rows'] if row.get('ts')), default=item['ts'])
            item['stale'] = any(row.get('stale') for row in item['rows'])
        write(root / 'market' / (exchange + '.json'), item)

    # Exact official rates: never silently substitute today's FX rate for a purchase date.
    fx_path = root / 'market/usd-history.json'
    rates = (read(fx_path) or {}).get('rates', {})
    today = date.today()
    missing = [today - timedelta(days=i) for i in range(740) if (today - timedelta(days=i)).isoformat() not in rates]
    def fx(day):
        try:
            return day.isoformat(), market.usd(day)
        except Exception:
            return day.isoformat(), None
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for day, rate in pool.map(fx, missing):
            if rate:
                rates[day] = rate
    write(fx_path, {'ts': time.time(), 'rates': rates})
    write(root / 'market/status.json', {'ts': time.time(), 'exchanges': counts})
    print(json.dumps(counts), flush=True)


def refresh_quotes(root):
    for exchange in ('nasdaq', 'nyse'):
        path = root / 'market' / (exchange + '.json')
        previous = read(path)
        if not previous or not previous.get('rows'):
            raise RuntimeError('Missing published market artifact: ' + exchange)
        try:
            item = {'ts': time.time(), 'rows': market.us_stocks(exchange), 'source': 'Nasdaq', 'stale': False}
        except Exception:
            item = {**previous, 'stale': True}
        write(path, item)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--quotes-only', action='store_true')
    args = parser.parse_args()
    refresh_quotes(args.output) if args.quotes_only else build(args.output, args.workers)
