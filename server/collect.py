"""Собирает prices.json для версии на GitHub Pages (запускается в GitHub Actions по расписанию).

python server/collect.py <выходной файл> [адрес прошлого prices.json]

Формат тот же, что у /api/prices локального сервера. Прошлый prices.json (с опубликованного сайта)
служит кэшем: источник обновляется, только когда его данные устарели (TTL в server.py),
а если сайт не ответил — остаются прошлые данные с пометкой err."""
import json, os, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'data', 'live_cache.json')

def main():
    out = sys.argv[1]
    prev = sys.argv[2] if len(sys.argv) > 2 else ''
    if prev:
        try:
            data = urllib.request.urlopen(urllib.request.Request(prev, headers={'User-Agent': 'asset-tracker'}),
                                          timeout=30).read()
            old = json.loads(data)
            if isinstance(old, dict):
                with open(CACHE, 'w', encoding='utf-8') as f: json.dump(old, f, ensure_ascii=False)
                print(f'прошлые цены: {", ".join(old)}')
        except Exception as e:
            print(f'прошлых цен нет ({e}), собираю всё заново')
    sys.path.insert(0, os.path.join(ROOT, 'server'))
    import server                      # читает кэш при импорте; сам сервер не запускается
    res = server.refresh()
    with open(out, 'w', encoding='utf-8') as f: json.dump(res, f, ensure_ascii=False)
    errs = [k for k, v in res.items() if v.get('err')]
    print(f'{out}: {", ".join(res)}' + (f'; с ошибкой: {", ".join(errs)}' if errs else ''))
    if not res: sys.exit('не удалось получить ни одного источника')

if __name__ == '__main__':
    main()
