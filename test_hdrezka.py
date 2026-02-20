"""
Тестирование парсера HDRezka: поиск и получение деталей фильма
"""
import asyncio
import logging
from parsers.backup import HDRezkaParser

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

FILMS_TO_TEST = [
    "Спасатель",
    "Гарри Поттер 1",
    "Начало",
    "Властелин колец",
]

FIELDS = [
    ('title',       'Название',         '🎬'),
    ('year',        'Год',              '📅'),
    ('rating',      'Рейтинг',          '⭐'),
    ('duration',    'Продолжительность', '⏱️'),
    ('director',    'Режиссёр',         '🎥'),
    ('description', 'Описание',         '📝'),
    ('poster',      'Постер',           '🖼️'),
]

MISSING_VALUES = {'Неизвестно', 'Нет рейтинга', 'Описание отсутствует', None, ''}


async def test_hdrezka(query: str):
    import aiohttp
    parser = HDRezkaParser()

    print(f"\n{'=' * 65}")
    print(f"  Запрос: «{query}»")
    print('=' * 65)

    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:

        # Шаг 1: поиск
        print("\n🔍 Шаг 1: поиск на HDRezka...")
        results = await parser.safe_search(session, query)

        if not results:
            print("  ❌ Поиск не дал результатов")
            return None

        print(f"  ✅ Найдено {len(results)} результатов:")
        for i, r in enumerate(results, 1):
            year = f" ({r['year']})" if r.get('year') else ''
            print(f"  {i}. {r['title']}{year}")
            print(f"     {r['url']}")

        # Шаг 2: парсим детали первого результата
        best = results[0]
        print(f"\n📄 Шаг 2: получаем детали «{best['title']}»...")
        details = await parser.fetch_film_details(session, best['url'])

        if not details:
            print("  ❌ Не удалось получить детали")
            return None

        print(f"  ✅ Детали получены:\n")
        missing = []
        for key, label, emoji in FIELDS:
            value = details.get(key)
            if key == 'poster':
                status = '✅' if value else '❌'
                display = value if value else 'отсутствует'
            elif key == 'description':
                status = '❌' if value in MISSING_VALUES else '✅'
                display = (value[:250] + '…') if value and len(value) > 250 else (value or 'отсутствует')
            else:
                status = '❌' if value in MISSING_VALUES else '✅'
                display = value or 'отсутствует'

            if status == '❌':
                missing.append(label)
            print(f"  {status} {emoji} {label}: {display}")

        if missing:
            print(f"\n  ⚠️  Не найдено: {', '.join(missing)}")
        else:
            print(f"\n  🎉 Все поля заполнены!")

        return details


async def main():
    results_summary = []
    for film in FILMS_TO_TEST:
        details = await test_hdrezka(film)
        results_summary.append((film, details is not None))

    print(f"\n{'=' * 65}")
    print("  ИТОГИ")
    print('=' * 65)
    for film, ok in results_summary:
        icon = '✅' if ok else '❌'
        print(f"  {icon} {film}")


if __name__ == "__main__":
    asyncio.run(main())
