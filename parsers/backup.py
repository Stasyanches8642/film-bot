import asyncio
import aiohttp
import re
import logging
from abc import ABC, abstractmethod
from bs4 import BeautifulSoup
from urllib.parse import quote, urljoin
from fake_useragent import UserAgent

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Базовый класс для всех резервных парсеров
# ---------------------------------------------------------------------------

class BaseSiteParser(ABC):
    """Базовый класс парсера резервного сайта"""

    site_name: str = "Unknown"
    site_url: str = ""

    def __init__(self):
        self.ua = UserAgent()
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
        }
        self.timeout = aiohttp.ClientTimeout(total=12)

    @abstractmethod
    async def search(self, session: aiohttp.ClientSession, query: str) -> list[dict]:
        """
        Ищет фильм по запросу.
        Возвращает список dict: {'title', 'url', 'year', 'source'}
        """

    async def safe_search(self, session: aiohttp.ClientSession, query: str) -> list[dict]:
        """Обёртка с логированием и защитой от исключений"""
        try:
            results = await self.search(session, query)
            logger.info(f"[{self.site_name}] Found {len(results)} results for '{query}'")
            return results
        except asyncio.TimeoutError:
            logger.warning(f"[{self.site_name}] Timeout for '{query}'")
            return []
        except aiohttp.ClientError as e:
            logger.warning(f"[{self.site_name}] Network error: {e}")
            return []
        except Exception as e:
            logger.error(f"[{self.site_name}] Unexpected error: {e}", exc_info=True)
            return []


# ---------------------------------------------------------------------------
# HDRezka
# ---------------------------------------------------------------------------

class HDRezkaParser(BaseSiteParser):
    """Парсер HDRezka — крупнейший русскоязычный киносайт"""

    site_name = "HDRezka"
    site_url = "https://hdrezka.ag"

    async def search(self, session: aiohttp.ClientSession, query: str) -> list[dict]:
        encoded = quote(query)
        url = f"{self.site_url}/search/?do=search&subaction=search&q={encoded}"

        async with session.get(url, headers=self.headers, timeout=self.timeout) as resp:
            if resp.status != 200:
                logger.debug(f"[{self.site_name}] status {resp.status}")
                return []
            html = await resp.text(encoding='utf-8', errors='ignore')

        soup = BeautifulSoup(html, 'lxml')
        results = []

        # HDRezka: карточки фильмов в .b-content__inline_item
        for item in soup.select('.b-content__inline_item')[:10]:
            link = item.select_one('.b-content__inline_item-link a')
            cover = item.select_one('.b-content__inline_item-cover')

            if not link:
                continue

            title = link.get_text(strip=True)
            href = link.get('href', '')

            # Год из подзаголовка
            year = ''
            subtitle = item.select_one('.b-content__inline_item-link div')
            if subtitle:
                year_match = re.search(r'\b(19|20)\d{2}\b', subtitle.get_text())
                if year_match:
                    year = year_match.group(0)

            if title and href:
                results.append({
                    'title': title,
                    'url': href,
                    'year': year,
                    'source': self.site_name,
                })

        return results

    async def fetch_film_details(self, session: aiohttp.ClientSession, url: str) -> dict | None:
        """Парсит страницу фильма на HDRezka и возвращает подробную информацию"""
        try:
            async with session.get(url, headers=self.headers, timeout=self.timeout) as resp:
                if resp.status != 200:
                    return None
                html = await resp.text(encoding='utf-8', errors='ignore')
        except Exception as e:
            logger.warning(f"[{self.site_name}] fetch_film_details error: {e}")
            return None

        soup = BeautifulSoup(html, 'lxml')

        # Название
        title = None
        h1 = soup.select_one('h1[itemprop="name"], .b-post__title h1')
        if h1:
            title = h1.get_text(strip=True)

        # Постер
        poster = None
        poster_el = soup.select_one('.b-sidecover img, img[itemprop="image"]')
        if poster_el:
            src = poster_el.get('src', '')
            if src.startswith('//'):
                src = 'https:' + src
            poster = src or None

        # Описание — div.b-post__description_text, зачищаем обрамляющие кавычки
        description = None
        desc_el = soup.select_one('.b-post__description_text')
        if desc_el:
            description = desc_el.get_text(strip=True).strip('"').strip()
        if not description:
            meta_desc = soup.find('meta', {'name': 'description'})
            if meta_desc and meta_desc.get('content'):
                description = meta_desc['content'].strip()

        # Мета-поля из таблицы .b-post__info
        year = director = rating = duration = None

        # Год — ищем ссылку вида /year/2010/ (надёжнее чем текст лейбла)
        year_link = soup.select_one('a[href*="/year/"]')
        if year_link:
            m = re.search(r'/year/(\d{4})/', year_link.get('href', ''))
            if m:
                year = m.group(1)

        # Продолжительность — td с itemprop="duration"
        duration_el = soup.select_one('td[itemprop="duration"]')
        if duration_el:
            duration = duration_el.get_text(strip=True)

        # Режиссёр — из таблицы по тексту лейбла
        for row in soup.select('.b-post__info tr'):
            label_el = row.select_one('td.l')
            value_el = row.select_one('td:not(.l)')
            if not label_el or not value_el:
                continue
            label = label_el.get_text(strip=True).lower()
            if 'режиссёр' in label or 'режиссер' in label:
                director = value_el.get_text(strip=True)
                break

        # Рейтинг IMDb / KP
        rating_parts = []
        for span in soup.select('.b-post__info_rates span.bold'):
            val = span.get_text(strip=True)
            if re.match(r'\d[\.,]\d', val):
                parent_text = span.parent.get_text(strip=True)
                if 'imdb' in parent_text.lower():
                    rating_parts.append(f"{val} IMDb")
                elif 'кинопоиск' in parent_text.lower() or 'kp' in parent_text.lower():
                    rating_parts.append(f"{val} КП")
                else:
                    rating_parts.append(val)
        if rating_parts:
            rating = ' / '.join(rating_parts)

        if not title:
            return None

        return {
            'title': title,
            'year': year or 'Неизвестно',
            'rating': rating or 'Нет рейтинга',
            'duration': duration or 'Неизвестно',
            'director': director or 'Неизвестно',
            'poster': poster,
            'description': description or 'Описание отсутствует',
        }


# ---------------------------------------------------------------------------
# Rutube
# ---------------------------------------------------------------------------

class RutubeParser(BaseSiteParser):
    """Парсер Rutube через официальный API"""

    site_name = "Rutube"
    site_url = "https://rutube.ru"

    async def search(self, session: aiohttp.ClientSession, query: str) -> list[dict]:
        # Rutube предоставляет публичный API поиска
        encoded = quote(f"{query} фильм")
        api_url = f"https://rutube.ru/api/search/video/?query={encoded}&format=json&page=1&pageSize=10"

        api_headers = {**self.headers, 'Accept': 'application/json'}

        async with session.get(api_url, headers=api_headers, timeout=self.timeout) as resp:
            if resp.status != 200:
                logger.debug(f"[{self.site_name}] API status {resp.status}")
                return []
            data = await resp.json(content_type=None)

        results = []
        for item in data.get('results', [])[:8]:
            title = item.get('title', '').strip()
            video_url = f"https://rutube.ru/video/{item.get('id', '')}/"

            # Фильтруем нерелевантные результаты (стримы, нарезки и т.п.)
            if not title:
                continue
            if any(skip in title.lower() for skip in ['трейлер', 'trailer', 'клип', 'реакция']):
                continue

            results.append({
                'title': title,
                'url': video_url,
                'year': '',
                'source': self.site_name,
            })

        return results


# ---------------------------------------------------------------------------
# Filmix
# ---------------------------------------------------------------------------

class FilmixParser(BaseSiteParser):
    """Парсер Filmix"""

    site_name = "Filmix"
    site_url = "https://filmix.ac"

    async def search(self, session: aiohttp.ClientSession, query: str) -> list[dict]:
        encoded = quote(query)
        url = f"{self.site_url}/search/{encoded}"

        async with session.get(url, headers=self.headers, timeout=self.timeout) as resp:
            if resp.status != 200:
                logger.debug(f"[{self.site_name}] status {resp.status}")
                return []
            html = await resp.text(encoding='utf-8', errors='ignore')

        soup = BeautifulSoup(html, 'lxml')
        results = []

        for item in soup.select('.short-film-item, .movie-item, article.item')[:10]:
            link = item.select_one('a[href]')
            title_el = item.select_one('.film-name, .title, h2, h3')

            if not link:
                continue

            href = link.get('href', '')
            title = title_el.get_text(strip=True) if title_el else link.get_text(strip=True)

            if not href.startswith('http'):
                href = urljoin(self.site_url, href)

            year = ''
            year_match = re.search(r'\b(19|20)\d{2}\b', item.get_text())
            if year_match:
                year = year_match.group(0)

            if title and href and href != self.site_url:
                results.append({
                    'title': title,
                    'url': href,
                    'year': year,
                    'source': self.site_name,
                })

        return results


# ---------------------------------------------------------------------------
# Seasonvar (для сериалов)
# ---------------------------------------------------------------------------

class SeasonvarParser(BaseSiteParser):
    """Парсер Seasonvar — специализируется на сериалах"""

    site_name = "Seasonvar"
    site_url = "http://seasonvar.ru"

    async def search(self, session: aiohttp.ClientSession, query: str) -> list[dict]:
        url = f"{self.site_url}/index.php"
        params = {'mod': 'search', 'str': query, 'type': 'serial'}

        async with session.get(url, params=params, headers=self.headers, timeout=self.timeout) as resp:
            if resp.status != 200:
                logger.debug(f"[{self.site_name}] status {resp.status}")
                return []
            html = await resp.text(encoding='utf-8', errors='ignore')

        soup = BeautifulSoup(html, 'lxml')
        results = []

        for item in soup.select('.pgs-serials-list h2 a, .serial-title a')[:8]:
            title = item.get_text(strip=True)
            href = item.get('href', '')
            if not href.startswith('http'):
                href = urljoin(self.site_url, href)

            if title and href:
                results.append({
                    'title': title,
                    'url': href,
                    'year': '',
                    'source': self.site_name,
                })

        return results


# ---------------------------------------------------------------------------
# Главный класс BackupSearcher
# ---------------------------------------------------------------------------

class BackupSearcher:
    """
    Резервный поиск: запускает все парсеры параллельно,
    агрегирует и ранжирует результаты.
    """

    def __init__(self):
        self.parsers: list[BaseSiteParser] = [
            HDRezkaParser(),
            RutubeParser(),
            FilmixParser(),
            SeasonvarParser(),
        ]

    async def search_alternative(self, query: str) -> dict | None:
        """
        Параллельно ищет фильм на всех резервных сайтах.
        Возвращает dict с агрегированными результатами или None.
        """
        logger.info(f"Backup search started for: '{query}' "
                    f"(sites: {[p.site_name for p in self.parsers]})")

        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            # Запускаем все парсеры параллельно
            tasks = [parser.safe_search(session, query) for parser in self.parsers]
            all_results_nested = await asyncio.gather(*tasks)

        # Объединяем результаты со всех сайтов
        all_results: list[dict] = []
        for results in all_results_nested:
            all_results.extend(results)

        if not all_results:
            logger.warning(f"No backup results found for '{query}'")
            return None

        # Ранжируем по релевантности к запросу
        ranked = self._rank_results(all_results, query)

        logger.info(f"Backup search: {len(ranked)} total results for '{query}'")

        # Пробуем получить подробную информацию о фильме с HDRezka
        film_details = None
        hdrezka_parser = next((p for p in self.parsers if isinstance(p, HDRezkaParser)), None)

        if hdrezka_parser:
            hdrezka_results = [r for r in ranked if r.get('source') == 'HDRezka']
            if hdrezka_results:
                connector2 = aiohttp.TCPConnector(ssl=False)
                async with aiohttp.ClientSession(connector=connector2) as detail_session:
                    film_details = await hdrezka_parser.fetch_film_details(
                        detail_session, hdrezka_results[0]['url']
                    )
                if film_details:
                    logger.info(f"Fetched film details from HDRezka: {film_details['title']}")

        return {
            'title': ranked[0]['title'] if ranked else query,
            'alternatives': ranked[:8],
            'film_details': film_details,  # None если не удалось получить
            'success': True,
        }

    def _rank_results(self, results: list[dict], query: str) -> list[dict]:
        """
        Ранжирует результаты по схожести с запросом.
        Более точные совпадения — выше.
        """
        from difflib import SequenceMatcher

        query_lower = query.lower().strip()
        query_words = set(query_lower.split())

        def score(item: dict) -> float:
            title = item.get('title', '').lower()
            # 1. Точное совпадение
            if title == query_lower:
                return 100.0
            # 2. Запрос входит в название целиком
            if query_lower in title:
                return 80.0
            # 3. Все слова запроса есть в названии
            title_words = set(title.split())
            if query_words and query_words.issubset(title_words):
                return 70.0
            # 4. Схожесть строк (SequenceMatcher)
            similarity = SequenceMatcher(None, query_lower, title).ratio()
            # 5. Бонус за совпадающие слова
            word_overlap = len(query_words & title_words) / max(len(query_words), 1)
            return similarity * 60 + word_overlap * 30

        # Сортируем по убыванию, дедуплицируем по URL
        seen_urls = set()
        unique_results = []
        for item in results:
            url = item.get('url', '')
            if url not in seen_urls:
                seen_urls.add(url)
                unique_results.append(item)

        unique_results.sort(key=score, reverse=True)

        # Не более 2 результатов с одного источника — чтобы один сайт не занял все слоты
        source_counts: dict[str, int] = {}
        balanced: list[dict] = []
        MAX_PER_SOURCE = 2
        for item in unique_results:
            src = item.get('source', '')
            if source_counts.get(src, 0) < MAX_PER_SOURCE:
                source_counts[src] = source_counts.get(src, 0) + 1
                balanced.append(item)

        return balanced
