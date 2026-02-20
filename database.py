import aiosqlite
import logging


from config import LIMIT_FOR_STATS, DB_PATH
logger = logging.getLogger(__name__)


async def init_db():
    """Database initializing"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            # Search history
            await db.execute('''
                CREATE TABLE IF NOT EXISTS search_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    query TEXT NOT NULL,
                    film_title TEXT,
                    resource TEXT,
                    query_time DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # Movie statistics
            await db.execute('''
                CREATE TABLE IF NOT EXISTS film_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    film_title TEXT NOT NULL,
                    search_count INTEGER DEFAULT 1,
                    last_searched DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, film_title)
                )
            ''')

            await db.commit()
            logger.info("Database was initialized successfully")

    except Exception as e:
        logger.error(f"Error with initializing database: {e}")
        raise


async def save_search(user_id: int, query: str, film_title: str = None, resource: str = None):
    """Save searching in history"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            # Save searching in history
            await db.execute('''
                INSERT INTO search_history (user_id, query, film_title, resource)
                VALUES (?, ?, ?, ?)
            ''', (user_id, query, film_title, resource))

            # If the film title exist, update statistics
            if film_title:
                await db.execute('''
                    INSERT INTO film_stats (user_id, film_title, search_count, last_searched)
                    VALUES (?, ?, 1, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, film_title) 
                    DO UPDATE SET 
                        search_count = search_count + 1,
                        last_searched = CURRENT_TIMESTAMP
                ''', (user_id, film_title))

            await db.commit()

    except Exception as e:
        logger.error(f"Error with saving database: {e}")


async def get_search_history(user_id: int):
    """Receive the user's searching history under the limit"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute('''
                SELECT query, film_title, resource, query_time 
                FROM search_history 
                WHERE user_id = ? 
                ORDER BY query_time DESC 
                LIMIT ?
            ''', (user_id, LIMIT_FOR_STATS))

            rows = await cursor.fetchall()
            return rows

    except Exception as e:
        logger.error(f"Error with receiving database: {e}")
        return []


async def get_user_stats(user_id: int):
    """Receive the user's statistics"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            # Film statistics
            cursor = await db.execute('''
                SELECT film_title, search_count, last_searched
                FROM film_stats 
                WHERE user_id = ? 
                ORDER BY search_count DESC 
                LIMIT ?
            ''', (user_id, LIMIT_FOR_STATS))

            film_stats = await cursor.fetchall()

            # General statistics
            cursor = await db.execute('''
                SELECT COUNT(*) as total_searches, 
                       COUNT(DISTINCT query) as unique_searches
                FROM search_history 
                WHERE user_id = ?
            ''', (user_id,))

            total_stats = await cursor.fetchone()

            return {
                'film_stats': film_stats,
                'total_searches': total_stats[0] if total_stats else 0,
                'unique_searches': total_stats[1] if total_stats else 0
            }

    except Exception as e:
        logger.error(f"Error with receiving statistics: {e}")
        return None
