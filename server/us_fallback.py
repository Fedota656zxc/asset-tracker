"""Local US market data with independent fallback providers."""
import json
import math
import urllib.request

import market
from publish_market import yahoo_history


def number(value):
    return value if type(value) in (float, int) and math.isfinite(value) else None


def quotes(exchange):
    if exchange not in market.US_EXCHANGES:
        raise ValueError('Unknown market')
    try:
        return {'source': 'Nasdaq', 'rows': market.us_stocks(exchange)}
    except (OSError, ValueError):
        pass
    body = {'columns': ['name', 'description', 'close', 'change', 'market_cap_basic', 'exchange', 'type'],
            'filter': [{'left': 'exchange', 'operation': 'equal', 'right': exchange.upper()},
                       {'left': 'type', 'operation': 'equal', 'right': 'stock'}],
            'range': [0, 9999]}
    request = urllib.request.Request('https://scanner.tradingview.com/america/scan',
                                     data=json.dumps(body).encode(),
                                     headers={**market.UA, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=12, context=market._ssl_context()) as response:
        payload = json.load(response)
    rows = []
    for item in (payload.get('data') or []) if isinstance(payload, dict) else []:
        fields = item.get('d') if isinstance(item, dict) else None
        if not isinstance(fields, list) or len(fields) != 7:
            continue
        ticker, name, price, change, cap, venue, kind = fields
        if venue != exchange.upper() or kind != 'stock' or not isinstance(ticker, str) or not isinstance(name, str):
            continue
        ticker = ticker.replace('.', '/')
        if not market.US_STOCK_SYMBOL.fullmatch(ticker) or (number(price) or 0) <= 0:
            continue
        rows.append((number(cap) or 0, {'t': ticker, 'n': name, 'p': price, 'change': number(change)}))
    if not rows:
        raise ValueError('No valid US stock prices')
    return {'source': 'TradingView', 'rows': [r for _, r in sorted(rows, key=lambda x: -x[0])]}


def history(symbol, until=None):
    try:
        points = market.us_stock_history(symbol, until)
        if points:
            return {'source': 'Nasdaq', 'points': points}
    except (OSError, ValueError):
        pass
    try:
        points = yahoo_history(symbol, until)
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError('Invalid history response') from error
    return {'source': 'Yahoo Finance', 'points': points}
