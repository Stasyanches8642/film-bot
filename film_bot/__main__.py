import asyncio, logging
from film_bot.core import FilmBot

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('film_bot.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)


async def main():
    bot = FilmBot()
    await bot.run()

if __name__ == "__main__":
    asyncio.run(main())
