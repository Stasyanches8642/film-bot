import aiohttp
import asyncio
import re
import logging
import base64
from bs4 import BeautifulSoup, Comment
from urllib.parse import urljoin
from fake_useragent import UserAgent
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)

# Минимальный порог релевантности: результат ниже этого значения считается
# нерелевантным и не возвращается (бот перейдёт к резервному поиску)
MIN_RELEVANCE_SCORE = 58


class LordFilmParser:
    def __init__(self):
        self.base_url = "https://lord-film.org"
        self.search_url = f"{self.base_url}/index.php?do=search"
        self.ua = UserAgent()
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
            'Referer': self.base_url,
        }

    def _decode_base64_text(self, text):
        """Декодирует base64 текст из HTML комментариев"""
        if not text:
            return ""

        text_str = str(text)

        # Ищем паттерн <!--base64:...-->
        match = re.search(r'<!--base64:([A-Za-z0-9+/=]+)-->', text_str)
        if match:
            decoded = self._try_base64_decode(match.group(1), source="comment")
            if decoded:
                return decoded
            return ""

        # Убираем префикс base64: если он есть и пробуем декодировать
        if text_str.startswith('base64:'):
            raw = text_str[len('base64:'):]
            decoded = self._try_base64_decode(raw, source="direct")
            if decoded:
                return decoded
            return text

        return text

    def _try_base64_decode(self, encoded: str, source: str = "") -> str:
        """
        Пробует декодировать base64 строку с автоматическим добавлением паддинга.
        Возвращает декодированную строку или пустую строку при неудаче.
        """
        if not encoded:
            return ""

        # Добавляем паддинг если нужно (base64 должен быть кратен 4)
        padded = encoded + '=' * (-len(encoded) % 4)

        try:
            decoded = base64.b64decode(padded).decode('utf-8')
            # Минимальная проверка: результат должен содержать хоть что-то читаемое
            if decoded and len(decoded.strip()) > 0:
                logger.debug(f"Decoded from base64: {source}: '{decoded}'")
                return decoded
        except Exception as e:
            logger.debug(f"Failed to decode base64 ({source}): '{encoded[:30]}...' -> {e}")

        return ""

    async def search_film(self, query: str, max_pages: int = 3):
        """
        General method of searching in LordFilm with pagination support
        Return dict with information or None
        """
        try:
            async with aiohttp.ClientSession(headers=self.headers) as session:
                logger.info(f"Searching: {query} (will check up to {max_pages} pages)")

                all_candidates = []
                results_per_page = 24  # LordFilm показывает по 24 результата на странице

                # Проходим по страницам результатов
                for page in range(max_pages):
                    # DLE (DataLife Engine) пагинация:
                    # search_start — номер страницы: 0, 1, 2, ...
                    # result_from  — 1-based порядковый номер первого результата: 1, 25, 49, ...
                    result_from = page * results_per_page + 1

                    # Используем POST для ВСЕХ страниц
                    data = {
                        'do': 'search',
                        'subaction': 'search',
                        'story': query,
                        'search_start': str(page),
                        'full_search': '0',
                        'result_from': str(result_from)
                    }

                    logger.info(f"Fetching page {page + 1}/{max_pages} (POST search_start={page}, result_from={result_from})")

                    try:
                        async with session.post(self.search_url, data=data, timeout=15) as response:
                            response_status = response.status
                            html = await response.text(encoding='utf-8', errors='ignore')

                        if response_status != 200:
                            logger.warning(f"The site returned status: {response_status}")
                            break

                        # DEBUG: Сохраняем HTML страницы для отладки
                        if page > 0:  # Только для страниц после первой
                            logger.debug(f"Page {page + 1} HTML length: {len(html)} chars")
                            # Проверяем, есть ли признаки страницы с результатами
                            if 'grid-items__item' in html:
                                logger.debug("HTML contains 'grid-items__item'")
                            if 'item__title' in html:
                                logger.debug("HTML contains 'item__title'")
                            if len(html) < 5000:
                                logger.warning(
                                    f"Page {page + 1} HTML is suspiciously short! Might be redirect or error page")

                            # Сохраняем HTML для отладки
                            try:
                                with open(f'debug_page_{page + 1}.html', 'w', encoding='utf-8') as f:
                                    f.write(html)
                                logger.debug(f"Saved page {page + 1} HTML to debug_page_{page + 1}.html")
                            except Exception as e:
                                logger.debug(f"Could not save HTML: {e}")

                        # Проверяем, есть ли результаты на этой странице
                        if 'По Вашему запросу ничего не найдено' in html or 'найдено 0 ответов' in html:
                            logger.debug(f"No more results on page {page + 1}")
                            break

                        # Извлекаем кандидатов с этой страницы
                        page_candidates, page_link_count = self._extract_all_film_urls(html, query)

                        if not page_candidates and page_link_count == 0:
                            logger.info(f"No candidates found on page {page + 1}, stopping")
                            break

                        all_candidates.extend(page_candidates)
                        logger.info(
                            f"Page {page + 1}: found {len(page_candidates)} candidates from {page_link_count} links (total: {len(all_candidates)})")

                        # Если ссылок на странице меньше 24 — это последняя страница
                        if page_link_count < results_per_page:
                            logger.info(f"Last page reached (found {page_link_count} links < {results_per_page})")
                            break

                        # Задержка между запросами (НЕ на последней итерации)
                        if page < max_pages - 1:
                            logger.debug(f"Waiting 1s before next page...")
                            await asyncio.sleep(1.0)  # Увеличена задержка

                    except asyncio.TimeoutError:
                        logger.warning(f"Timeout on page {page + 1}, retrying once...")
                        # Одна попытка повтора с увеличенным таймаутом
                        try:
                            await asyncio.sleep(2)  # Ждём перед повтором
                            async with session.post(self.search_url, data=data, timeout=20) as response:
                                if response.status != 200:
                                    logger.warning(f"Retry failed with status: {response.status}")
                                    break

                                html = await response.text(encoding='utf-8', errors='ignore')
                                page_candidates, page_link_count = self._extract_all_film_urls(html, query)

                                if page_candidates:
                                    all_candidates.extend(page_candidates)
                                    logger.info(f"Page {page + 1} (retry): found {len(page_candidates)} candidates from {page_link_count} links")
                                else:
                                    logger.info(f"No candidates on page {page + 1} after retry")
                                    break
                        except Exception as retry_error:
                            logger.error(f"Retry failed: {retry_error}")
                            break

                logger.info(
                    f"Finished pagination: collected {len(all_candidates)} total candidates from {min(page + 1, max_pages)} pages")

                if all_candidates:
                    # Выбираем самый релевантный результат из всех страниц
                    best_match = self._find_best_match(all_candidates, query)
                    score = best_match['score']
                    logger.info(
                        f"Best match from {len(all_candidates)} candidates: "
                        f"'{best_match['title_clean']}' (score: {score:.2f}, threshold: {MIN_RELEVANCE_SCORE})")

                    if score < MIN_RELEVANCE_SCORE:
                        logger.warning(
                            f"Best match '{best_match['title_clean']}' score {score:.2f} "
                            f"is below threshold {MIN_RELEVANCE_SCORE} — treating as not found")
                        return None

                    return await self._parse_film_page(best_match['url'], session)
                else:
                    logger.warning(f"The film '{query}' wasn't found in LordFilm")
                    return None

        except aiohttp.ClientError as e:
            logger.error(f"Ошибка сети: {e}")
            return None
        except Exception as e:
            logger.error(f"Ошибка парсинга: {e}", exc_info=True)
            return None

    def _extract_all_film_urls(self, html: str, query: str):
        """Извлекает ВСЕ URL фильмов из результатов поиска.
        Возвращает tuple (candidates, total_links_found), где total_links_found —
        сырое количество ссылок на странице до декодирования (для определения пагинации).
        """
        soup = BeautifulSoup(html, 'lxml')
        film_candidates = []

        # LordFilm использует структуру: <a class="item__title expand-link__trg" href="URL">
        film_links = soup.find_all('a', class_='item__title')
        total_links_on_page = len(film_links)  # Сырое число — используем для пагинации

        logger.debug(f"Found {total_links_on_page} links with class 'item__title'")

        for idx, link in enumerate(film_links, 1):
            href = link.get('href')
            if not href:
                logger.debug(f"  Link {idx}: no href, skipping")
                continue

            # Извлекаем название
            title_raw = link.get_text(strip=True)

            logger.debug(f"  Link {idx}: href={href}, raw_text='{title_raw}'")

            # Если текст пустой, ищем в HTML комментариях
            if not title_raw or len(title_raw) < 2:
                logger.debug(f"    Title empty, checking comments...")
                for content in link.contents:
                    if isinstance(content, Comment):
                        # Декодируем base64 из комментария
                        decoded = self._decode_base64_text(str(content))
                        if decoded and decoded != str(content):  # Проверяем, что декодирование сработало
                            logger.debug(f"    Found in comment: '{decoded}'")
                            title_raw = decoded
                            break
                        else:
                            logger.debug(f"    Comment не base64: '{str(content)[:50]}'")

            # Декодируем base64 если в тексте осталось
            if title_raw and ('base64:' in title_raw or title_raw.startswith('0J')):
                decoded = self._decode_base64_text(title_raw)
                if decoded != title_raw:
                    logger.debug(f"    Decoded title: '{decoded}'")
                    title_raw = decoded

            if title_raw and len(title_raw) > 1:
                # Убираем год из названия для сравнения
                title_clean = re.sub(r'\s*\(\d{4}\).*', '', title_raw).strip()

                # Избегаем дубликатов
                if not any(c['url'] == href for c in film_candidates):
                    film_candidates.append({
                        'url': href,
                        'title': title_raw,
                        'title_clean': title_clean,
                        'score': 0
                    })
                    logger.debug(f"    ✓ Added: '{title_clean}'")
                else:
                    logger.debug(f"    ✗ Duplicate URL, skipping")
            else:
                logger.debug(f"    ✗ Title too short or empty: '{title_raw}'")

        logger.debug(f"Total candidates extracted: {len(film_candidates)} from {total_links_on_page} links")
        return film_candidates, total_links_on_page

    def _find_best_match(self, candidates: list, query: str):
        """Находит наиболее релевантный результат из кандидатов"""
        query_lower = query.lower().strip()
        query_normalized = re.sub(r'[^\w\s]', '', query_lower)

        # Словарь транслитерации для сравнения
        translit_map = {
            'матрица': ['matrix', 'матрица'],
            'начало': ['inception', 'начало'],
            'venom': ['веном', 'venom'],
            'венам': ['venom', 'веном'],
        }

        # Проверяем, есть ли транслитерация для запроса
        query_variants = [query_normalized]
        for ru, variants in translit_map.items():
            if query_normalized in variants:
                query_variants.extend(variants)

        for candidate in candidates:
            title_lower = candidate['title_clean'].lower()
            title_normalized = re.sub(r'[^\w\s]', '', title_lower)

            scores = []

            # Проверяем все варианты запроса (включая транслитерацию)
            for q_var in query_variants:
                # 1. Точное совпадение
                if q_var == title_normalized:
                    scores.append(100)
                else:
                    # Пословное вхождение через word boundary (не субстрочный поиск)
                    # Бонус выше если запрос стоит в начале названия (оригинал > сиквел)
                    pattern = r'\b' + re.escape(q_var) + r'\b'
                    if re.search(pattern, title_normalized):
                        if title_normalized.startswith(q_var):
                            scores.append(85)  # "Матрица: Революция" для "Матрица"
                        else:
                            scores.append(72)  # запрос в середине/конце — слабее

                # 2. Сходство строк
                similarity = SequenceMatcher(None, q_var, title_normalized).ratio()
                scores.append(similarity * 60)

                # 3. Совпадающие слова
                query_words = set(q_var.split())
                title_words = set(title_normalized.split())
                if query_words and title_words:
                    word_match_ratio = len(query_words & title_words) / len(query_words)
                    scores.append(word_match_ratio * 40)

            # 4. Бонус за короткое название (вероятно оригинальный фильм)
            title_word_count = len(title_normalized.split())
            query_word_count = len(query_normalized.split())

            if title_word_count == query_word_count:
                scores.append(20)  # Бонус за одинаковую длину

            # 5. Штраф за длинное название (сиквелы, дополнения)
            length_penalty = 0
            if title_word_count > query_word_count:
                # Увеличенный штраф для сиквелов
                extra_words = title_word_count - query_word_count
                # Проверяем на наличие маркеров сиквела
                sequel_markers = ['2', '3', '4', 'революция', 'перезагрузка', 'последний', 'возвращение']
                if any(marker in title_normalized for marker in sequel_markers):
                    length_penalty = extra_words * 15  # Большой штраф для явных сиквелов
                else:
                    length_penalty = extra_words * 10

            candidate['score'] = max(scores) if scores else 0
            candidate['score'] -= length_penalty

            logger.debug(f"  '{candidate['title_clean']}' -> score: {candidate['score']:.2f}")

        # Сортируем по убыванию релевантности
        candidates.sort(key=lambda x: x['score'], reverse=True)

        return candidates[0]

    async def _parse_film_page(self, url: str, session):
        """Парсит страницу фильма"""
        try:
            async with session.get(url, timeout=10) as response:
                if response.status != 200:
                    return None

                html = await response.text(encoding='utf-8', errors='ignore')
                soup = BeautifulSoup(html, 'lxml')

                # Извлекаем информацию
                title = self._extract_title(soup)
                year = self._extract_year(soup)
                rating = self._extract_rating(soup)
                duration = self._extract_duration(soup)
                director = self._extract_director(soup)
                poster = self._extract_poster(soup)
                description = self._extract_description(soup)
                watch_link = url

                return {
                    'title': title or "Неизвестно",
                    'year': year or "Неизвестно",
                    'rating': rating or "Нет рейтинга",
                    'duration': duration or "Неизвестно",
                    'director': director or "Неизвестно",
                    'poster': poster,
                    'description': description or "Описание отсутствует",
                    'watch_link': watch_link,
                    'resource': 'LordFilm',
                    'success': True
                }

        except Exception as e:
            logger.error(f"Ошибка парсинга страницы: {e}")
            return None

    def _extract_title(self, soup):
        """Извлекает название фильма"""
        title_tag = soup.find('h1')
        if title_tag:
            return title_tag.get_text(strip=True)

        meta_title = soup.find('meta', property='og:title')
        if meta_title and meta_title.get('content'):
            return meta_title['content'].split('|')[0].strip()

        return None

    def _extract_year(self, soup):
        """Извлекает год выпуска"""
        for elem in soup.find_all(['li', 'div', 'span']):
            text = elem.get_text(strip=True)
            if 'Год выхода:' in text or 'Год:' in text:
                year_match = re.search(r'\b(19\d{2}|20\d{2})\b', text)
                if year_match:
                    return year_match.group(0)

        text = soup.get_text()
        year_match = re.search(r'\b(19\d{2}|20\d{2})\b', text)
        return year_match.group(0) if year_match else None

    def _extract_rating(self, soup):
        """Извлекает рейтинг"""
        ratings = []

        for li in soup.find_all('li'):
            text = li.get_text(strip=True)
            rating_matches = re.findall(r'\b([0-9][\.,][0-9])\b', text)
            for rating in rating_matches:
                rating_clean = rating.replace(',', '.')
                try:
                    rating_float = float(rating_clean)
                    if 0 < rating_float <= 10:
                        ratings.append(rating_clean)
                except:
                    pass

        text_content = soup.get_text()
        rating_pattern = r'(?:Возраст:\s*\d+\s*)([0-9]\.[0-9])\s+([0-9]\.[0-9])'
        match = re.search(rating_pattern, text_content)

        if match:
            imdb_rating = match.group(1)
            kp_rating = match.group(2)
            return f"{imdb_rating} IMDb / {kp_rating} КП"

        if ratings:
            return ratings[0]

        return None

    def _extract_duration(self, soup):
        """Извлекает продолжительность"""
        text = soup.get_text()

        patterns = [
            r'(\d+)\s*ч[а-я]*\s*(\d+)\s*м[а-я]*',
            r'(\d+)\s*мин[а-я]*',
            r'(\d+)\s*ч[а-я]*',
            r'(\d+)\s*сезон',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                if 'ч' in pattern and len(match.groups()) >= 2:
                    return f"{match.group(1)}ч {match.group(2)}м"
                elif 'ч' in pattern:
                    return f"{match.group(1)}ч"
                elif 'мин' in pattern:
                    return f"{match.group(1)} мин"
                elif 'сезон' in pattern:
                    return f"{match.group(1)} сезон"

        return None

    def _extract_director(self, soup):
        """Извлекает режиссера"""
        for elem in soup.find_all(['li', 'div', 'span']):
            text = elem.get_text(strip=True)
            if 'Режиссер:' in text:
                director_text = text.split('Режиссер:')[1].strip()
                director_text = director_text.split('Жанр')[0].strip()
                director_text = director_text.split('Год')[0].strip()
                return director_text

        text = soup.get_text()
        patterns = [
            r'Режисс[её]р[:\s]*([^\n\r\.]+)',
            r'Director[:\s]*([^\n\r\.]+)',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                director = match.group(1).strip()
                for word in ['сценарист', 'продюсер', 'актеры', 'в ролях', 'actors']:
                    if word in director.lower():
                        director = director.split(word)[0].strip()
                return director

        return None

    def _extract_poster(self, soup):
        """Извлекает постер"""
        meta_image = soup.find('meta', property='og:image')
        if meta_image and meta_image.get('content'):
            img_url = meta_image['content']
            if img_url.startswith('//'):
                return f"https:{img_url}"
            elif img_url.startswith('/'):
                return urljoin(self.base_url, img_url)
            elif img_url.startswith('http'):
                return img_url

        for img in soup.find_all('img', src=True):
            src = img['src']
            if src and any(keyword in src.lower() for keyword in ['poster', 'cover', 'film', 'uploads']):
                if src.startswith('//'):
                    return f"https:{src}"
                elif src.startswith('/'):
                    return urljoin(self.base_url, src)
                elif src.startswith('http'):
                    return src

        return None

    def _extract_description(self, soup):
        """Извлекает описание из блока .full-text p (LordFilm)"""
        # Приоритет — конкретный блок с описанием на LordFilm
        full_text_div = soup.find('div', class_='full-text')
        if full_text_div:
            p = full_text_div.find('p')
            if p:
                text = p.get_text(strip=True)
                if text:
                    return text

        # Запасной вариант — ищем первый содержательный <p> на странице
        for p in soup.find_all('p'):
            text = p.get_text(strip=True)
            if len(text) > 80:
                if not any(word in text.lower() for word in ['войти', 'регистрация', 'меню', 'главная', 'cookie']):
                    return text

        return None
