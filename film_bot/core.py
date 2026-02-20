import logging
from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram import F

import config
from parsers import LordFilmParser, BackupSearcher
from database import init_db, save_search, get_search_history, get_user_stats


class FilmBot:
    """Main class for film bot"""

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.bot_running = False
        self.bot = None
        self.dp = None
        self.parsers = None

    def setup(self):
        """Bot's settings. Assigning specific data to attributes"""
        self.logger.info("Setting up the bot...")

        self.dp = Dispatcher()
        self._register_handlers()
        self.bot = Bot(
            token=config.BOT_TOKEN,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML)
        )
        self.parsers = {
            'lordfilm': LordFilmParser(),
            'backup': BackupSearcher()
        }

        self.logger.info("Done")

    def _register_handlers(self):
        """Registers command handlers"""

        @self.dp.message(Command("start"))
        async def cmd_start(message: Message):
            await self._handle_start(message)

        @self.dp.message(Command("stats"))
        async def cmd_stats(message: Message):
            await self._handle_stats(message)

        @self.dp.message(Command("help"))
        async def cmd_help(message: Message):
            await self._handle_help(message)

        @self.dp.message(Command("history"))
        async def cmd_history(message: Message):
            await self._handle_history(message)

        @self.dp.message(F.text & ~F.text.startswith('/'))
        async def handle_search(message: Message):
            await self._handle_search(message)

    async def _handle_start(self, message: Message):
        """Handler for command /start"""
        user_name = message.from_user.first_name or "Пользователь"

        welcome_text = f"""
<b>Привет, {user_name}!</b> Я <b>StasyanchesFilmBot</b>!

Я помогу найти сайт, на котором можно посмотреть фильм без регистрации и платной подписки.

<b>Как искать?</b>
Просто напиши название фильма, а я попробую поискать!

<b>Примеры:</b>
• Venom
• Остров собак
• Матрица
• Начало
• Мстители
        """

        await message.answer(welcome_text)

    async def _handle_stats(self, message: Message):
        """Handler for command /stats"""
        status_msg = await message.answer("📊 Считаю статистику...")

        stats = await get_user_stats(message.from_user.id)

        if not stats or stats['total_searches'] == 0:
            await status_msg.edit_text("📊 <b>Статистика пуста. Попробуйте найти свой первый фильм!</b>")
            return

        stats_text = f"""
<b>📊 Статистика поиска:</b>

📈 <b>Общая статистика:</b>
• Всего поисков: <code>{stats['total_searches']}</code>
• Уникальных запросов: <code>{stats['unique_searches']}</code>

<b>🎬 Топ фильмов:</b>
"""

        for i, (film_title, count, last_searched) in enumerate(stats['film_stats'][:10], 1):
            stats_text += f"{i}. <b>{film_title}</b> — {count} раз\n"

        await status_msg.edit_text(stats_text)

    async def _handle_help(self, message: Message):
        """Handler for command /help"""
        help_text = """
<b>📋 Доступные команды:</b>

/start - Начать работу с ботом
/help - Вывести доступные команды
/history - История поиска
/stats - Статистика поиска

<b>🎥 Как искать фильмы/сериалы?</b>
Просто напиши название фильма или сериала и я попробую его найти!

<b>📌 Например:</b>
• Venom
• остров собак
• магия лунного света
• Мстители: война бесконечности

<b>🔧 Возможности бота:</b>
• Поиск на LordFilm (постер, рейтинг, год, режиссер)
• Автоматический поиск на альтернативных сайтах, если фильм не найден на LordFilm
• Ссылки для просмотра без авторизации
• История поиска для каждого пользователя
• Статистика запросов
        """

        await message.answer(help_text)

    async def _handle_history(self, message: Message):
        """Handler for command /history"""
        status_msg = await message.answer("⏳ Загружаю историю поиска...")

        history = await get_search_history(message.from_user.id)

        if not history:
            await status_msg.edit_text("🔭 <b>История поиска пуста. Попробуйте найти свой первый фильм!</b>")
            return

        history_text = "<b>📜 История поиска:</b>\n\n"

        for i, (query, film_title, resource, query_time) in enumerate(history, 1):
            history_text += f"<b>{i}.</b> <code>{query}</code>\n"
            if film_title and film_title != "Неизвестно":
                history_text += f"   🎬 Найдено: <i>{film_title}</i>\n"
            if resource:
                if resource.startswith('http'):
                    history_text += f"   📍 <a href=\"{resource}\">Смотреть</a>\n"
                else:
                    history_text += f"   📍 Источник: {resource}\n"
            history_text += f"   🕒 <i>{query_time}</i>\n\n"

        await status_msg.edit_text(history_text)

    async def _handle_search(self, message: Message):
        """Handler for film searching with automatic fallback to backup search"""
        query = message.text.strip()

        if len(query) < 2:
            await message.answer("""
<b>Слишком короткий запрос.</b>
Введите минимум 2 символа.

Напишите мне название фильма/сериала, который хотите найти
или
напишите специальную команду.

Список доступных команд можете найти по команде /help
                """)
            return

        status_msg = await message.answer(f"🔍 <b>Ищу фильм:</b> <code>{query}</code>...")

        try:
            self.logger.info(f"Step 1: Searching on LordFilm for '{query}'")
            film_data = await self.parsers['lordfilm'].search_film(query)

            if film_data and film_data.get('success'):
                self.logger.info(f"Found on LordFilm: {film_data['title']}")

                await save_search(
                    user_id=message.from_user.id,
                    query=query,
                    film_title=film_data['title'],
                    resource=film_data['watch_link']
                )

                response = self._format_film_response(film_data)
                keyboard = self._create_film_keyboard(film_data)

                if film_data.get('poster'):
                    try:
                        await message.answer_photo(
                            photo=film_data['poster'],
                            caption=response,
                            reply_markup=keyboard
                        )
                        await status_msg.delete()
                        return
                    except Exception as e:
                        self.logger.warning(f"Couldn't send poster: {e}")

                await status_msg.edit_text(response, reply_markup=keyboard)
                return

            self.logger.info(f"Step 2: Film not found on LordFilm, trying backup search")
            await status_msg.edit_text(
                f"🔍 Фильм не найден на LordFilm\n"
                f"🔄 Ищу на альтернативных источниках..."
            )

            backup_results = await self.parsers['backup'].search_alternative(query)

            if backup_results and backup_results.get('success') and backup_results.get('alternatives'):
                self.logger.info(f"Found {len(backup_results['alternatives'])} alternatives")

                best_url = backup_results['alternatives'][0]['url'] if backup_results.get('alternatives') else ''
                await save_search(
                    user_id=message.from_user.id,
                    query=query,
                    film_title=backup_results.get('title', query),
                    resource=best_url
                )

                keyboard = self._create_backup_keyboard(backup_results['alternatives'])
                film_details = backup_results.get('film_details')

                # Если удалось получить детали фильма с HDRezka — показываем богатую карточку
                if film_details:
                    # Дополняем film_details ссылкой для watch_link (первый HDRezka результат)
                    hdrezka_url = next(
                        (a['url'] for a in backup_results['alternatives'] if a.get('source') == 'HDRezka'),
                        best_url
                    )
                    film_details['watch_link'] = hdrezka_url
                    film_details['resource'] = 'HDRezka'
                    film_details['success'] = True

                    response = self._format_film_response(film_details)
                    response += f"\n\n🔗 <b>Доступно источников:</b> {len(backup_results['alternatives'])}"

                    if film_details.get('poster'):
                        try:
                            await message.answer_photo(
                                photo=film_details['poster'],
                                caption=response,
                                reply_markup=keyboard
                            )
                            await status_msg.delete()
                            return
                        except Exception as e:
                            self.logger.warning(f"Couldn't send backup poster: {e}")

                    await status_msg.edit_text(response, reply_markup=keyboard)
                else:
                    # Детали не получены — показываем упрощённый список источников
                    response = self._format_backup_response(backup_results)
                    await status_msg.edit_text(response, reply_markup=keyboard)
                return

            self.logger.warning(f"No results found anywhere for '{query}'")
            await status_msg.edit_text(
                f"😔 <b>К сожалению, не удалось найти '{query}'</b>\n\n"
                f"Попробуйте:\n"
                f"• Изменить запрос\n"
                f"• Использовать английское название\n"
                f"• Использовать альтернативное название\n"
                f"• Проверить правильность написания"
            )

        except Exception as e:
            self.logger.error(f"Searching error: {e}", exc_info=True)
            await status_msg.edit_text(
                f"❌ <b>Ошибка при поиске фильма.</b>\n"
                f"Попробуйте позже или другой запрос."
            )

    def _format_film_response(self, film_data: dict) -> str:
        """Formats information about the movie for the response"""
        response = f"🎬 <b>{film_data['title']}</b>\n\n"

        info_parts = []

        if film_data['year'] != "Неизвестно":
            info_parts.append(f"📅 <b>Год:</b> {film_data['year']}")

        if film_data['rating'] != "Нет рейтинга":
            info_parts.append(f"⭐ <b>Рейтинг:</b> {film_data['rating']}/10")

        if film_data['duration'] != "Неизвестно":
            info_parts.append(f"⏱️ <b>Продолжительность:</b> {film_data['duration']}")

        if film_data['director'] != "Неизвестно":
            info_parts.append(f"🎥 <b>Режиссер:</b> {film_data['director']}")

        if info_parts:
            response += "\n".join(info_parts) + "\n\n"

        if film_data.get('description') and film_data['description'] != "Описание отсутствует":
            desc = film_data['description']
            if len(desc) > 900:
                desc = desc[:900] + "..."
            response += f"📝 <b>Описание:</b>\n{desc}\n\n"

        response += f"📍 <b>Источник:</b> {film_data['resource']}"

        return response

    def _format_backup_response(self, backup_data: dict) -> str:
        """Formats information about the movie for alternative searching"""
        shown = backup_data['alternatives'][:5]
        response = f"🎬 <b>{backup_data['title']}</b>\n\n"
        response += f"✅ <b>Найдено источников для просмотра:</b> {len(shown)}\n\n"

        for i, alt in enumerate(shown, 1):
            year = f" ({alt['year']})" if alt.get('year') else ''
            response += f"{i}. {alt['source']} — {alt['title']}{year}\n"

        response += "\n💡 <i>Выберите источник из кнопок ниже для просмотра</i>"

        return response

    def _create_film_keyboard(self, film_data: dict) -> InlineKeyboardMarkup:
        """Create keyboard for film from LordFilm"""
        buttons = []

        if film_data.get('watch_link'):
            buttons.append([
                InlineKeyboardButton(
                    text="🎬 Смотреть на LordFilm",
                    url=film_data['watch_link']
                )
            ])

        return InlineKeyboardMarkup(inline_keyboard=buttons)

    def _create_backup_keyboard(self, alternatives: list) -> InlineKeyboardMarkup:
        """Create keyboard for alternative sources"""
        buttons = []

        for alt in alternatives[:5]:
            title_short = alt['title'][:30] + '…' if len(alt['title']) > 30 else alt['title']
            buttons.append([
                InlineKeyboardButton(
                    text=f"🎬 {alt['source']}: {title_short}",
                    url=alt['url']
                )
            ])

        return InlineKeyboardMarkup(inline_keyboard=buttons)

    async def run(self):
        """The main function of starting bot"""
        self.logger.info("Bot starting...")

        try:
            await init_db()
            self.setup()
            self.bot_running = True

            await self.dp.start_polling(self.bot)

        except KeyboardInterrupt:
            self.logger.info("The bot was interrupted by user")
            self.bot_running = False
        except Exception as e:
            self.logger.error(f"Error with starting: {e}")
            self.bot_running = False
            raise
