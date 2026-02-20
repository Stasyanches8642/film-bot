"""
Testing file
"""
import asyncio
import logging
from parsers import LordFilmParser, BackupSearcher

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

FILMS_TO_TEST = [
    "Начало",
    "Матрица",
    "Гладиатор",
    "Тренер",
    "Спасатель",
    "Убить Билла",
    "Билли Эллиот",
    "Белый плен",
]


async def test_film(lordfilm: LordFilmParser, backup: BackupSearcher, query: str):
    print(f"\n{'=' * 60}")
    print(f"ТЕСТ: '{query}'")
    print('=' * 60)

    result = await lordfilm.search_film(query)

    if result and result.get('success'):
        print(f"✅ LordFilm: {result['title']} ({result['year']})")
        print(f"   Ссылка: {result['watch_link']}")
        return {
            'query': query, 'found': True, 'source': 'LordFilm',
            'title': result['title'], 'year': result['year'],
        }

    print(f"⚠️  LordFilm: не найдено — запускаю резервный поиск...")
    backup_result = await backup.search_alternative(query)

    if backup_result and backup_result.get('success'):
        alts = backup_result.get('alternatives', [])
        print(f"✅ Резервный поиск: найдено {len(alts)} источников")
        for i, alt in enumerate(alts[:5], 1):
            year = f" ({alt['year']})" if alt.get('year') else ''
            print(f"   {i}. [{alt['source']}] {alt['title']}{year}")
            print(f"      {alt['url']}")
        return {
            'query': query, 'found': True, 'source': 'Backup',
            'title': alts[0]['title'] if alts else query, 'year': '',
        }

    print(f"❌ Нигде не найдено")
    return {'query': query, 'found': False, 'source': None, 'title': None, 'year': None}


async def main():
    lordfilm = LordFilmParser()
    backup = BackupSearcher()

    results = []
    for film in FILMS_TO_TEST:
        r = await test_film(lordfilm, backup, film)
        results.append(r)

    # Итоги
    print(f"\n{'=' * 60}")
    print("ИТОГИ")
    print('=' * 60)
    found = [r for r in results if r['found']]
    not_found = [r for r in results if not r['found']]
    print(f"Найдено: {len(found)}/{len(results)}\n")

    for r in results:
        if r['found']:
            year = f" ({r['year']})" if r.get('year') else ''
            print(f"✅ {r['query']:<20} [{r['source']}] {r['title']}{year}")
        else:
            print(f"❌ {r['query']:<20} не найдено нигде")


if __name__ == "__main__":
    asyncio.run(main())
