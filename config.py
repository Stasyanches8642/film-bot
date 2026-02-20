import os
from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.getenv('DB_PATH', 'film_bot.db')
LIMIT_FOR_STATS = int(os.getenv("LIMIT_FOR_STATS", '10'))
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO')
REQUEST_TIMEOUT = int(os.getenv('REQUEST_TIMEOUT', '10'))
USER_AGENT = os.getenv('USER_AGENT', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
MAX_RETRIES = int(os.getenv('MAX_RETRIES', '3'))
MIN_RELEVANCE_SCORE = int(os.getenv('MIN_RELEVANCE_SCORE', '58'))
MAX_PER_SOURCE = int(os.getenv('MAX_PER_SOURCE', '2'))
LORDFILM_URL = os.getenv('LORDFILM_URL', 'https://lord-film.org')
RUTUBE_URL = os.getenv('RUTUBE_URL', 'https://rutube.ru')
HDREZKA_URL = os.getenv('HDREZKA_URL', 'https://hdrezka.ag')
FILMIX_URL = os.getenv('FILMIX_URL', 'https://filmix.ac')
SEASONVAR_URL = os.getenv('SEASONVAR_URL', 'http://seasonvar.ru')

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN wasn't found in .env file!")
