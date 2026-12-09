"""Собирает index.html: шаблон index.src.html + данные из папки data.

python build.py           — собрать из того, что лежит в data/
python build.py --update  — сначала скачать свежий каталог монет (AgAuTa + фото nationalbank.kz) и акции KASE
"""
import json, os, sys
D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(D, 'server'))

def path(p): return os.path.join(D, p)
def save(p, data): json.dump(data, open(path(p), 'w', encoding='utf-8'), ensure_ascii=False)
def rd(p, default='[]'):
    s = open(path(p), encoding='utf-8').read() if os.path.exists(path(p)) else default
    return s.replace('</', '<' + chr(92) + '/')

if '--update' in sys.argv:
    import market
    cat = market.catalog()
    imgs = market.catalog_images(cat)
    for r in cat:
        if r['id'] in imgs: r['img'], r['back'] = imgs[r['id']]
    print(f'монет: {len(cat)}, с ценой НБ: {sum(1 for r in cat if r["sell"])}, с фото: {len(imgs)}')
    old = 'data/registry_old.json'
    if os.path.exists(path(old)):   # переносим сохранённые монеты со старого каталога на новый
        idmap = {k: v['id'] for k, v in market.match_attrs(cat, [
            {**r, 'id': r['id']} for r in json.load(open(path(old), encoding='utf-8'))], ['id']).items()}
        save('data/idmap.json', {v: k for k, v in idmap.items()})
        print(f'перенос со старого каталога: {len(idmap)} монет')
    save('data/registry.json', cat)
    save('data/kase.json', market.kase())

s = open(path('index.src.html'), encoding='utf-8').read()
s = (s.replace('/*REGISTRY*/', rd('data/registry.json')).replace('/*KASE*/', rd('data/kase.json'))
      .replace('/*IDMAP*/', rd('data/idmap.json', '{}')))
open(path('index.html'), 'w', encoding='utf-8').write(s)
print('index.html собран')
