"""Собирает index.html: шаблон index.src.html + данные из папки data."""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
def rd(p): return open(os.path.join(D, p), encoding='utf-8').read().replace('</', '<' + chr(92) + '/')
s = open(os.path.join(D, 'index.src.html'), encoding='utf-8').read()
s = s.replace('/*REGISTRY*/', rd('data/registry.json')).replace('/*KASE*/', rd('data/kase.json')).replace('/*MARKET*/', rd('data/market.json'))
open(os.path.join(D, 'index.html'), 'w', encoding='utf-8').write(s)
print('index.html собран')
