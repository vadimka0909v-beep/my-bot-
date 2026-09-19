"""
@VadimQuantAssistantBot — Telegram Business-бот (исправленная версия v2).

Все настройки (токен, пароль, ID, телефон, Discord) прописаны прямо в коде.
На Render ничего добавлять не нужно. Из окружения читается только PORT.

requirements.txt:
    aiogram>=3.20,<4
    aiohttp

=========================================================
ЧТО ИЗМЕНЕНО В ЭТОЙ ВЕРСИИ (см. переписку):
1. Клиент удалил переписку «для обох» в business-чате -> ловим событие
   deleted_business_messages, сбрасываем состояние чата. Следующее
   сообщение клиента снова станет «первым» и вызовет привітання.
   Есть защита от того, что бот сам удаляет сообщения (не сбрасываем
   состояние сам себе).
2. Автоочистка «лишнього» тексту работает ТІЛЬКИ в business-чаті.
   В особистій ЛС самого бота нічого не видаляється.
3. «Головне меню» з режиму «Бот під замовлення», а також команди
   менеджера (*, stop, .off, /stop) тепер ПОВНІСТЮ стирають чат і
   показують свіжу картку (топіки / стартове привітання), а не просто
   редагують поточну карточку.
4. «Особисте» і «Бот під замовлення» розділені на окремі поля в БД
   (is_personal / is_order). Команда «1» скидає діалог ТІЛЬКИ в режимі
   «Особисте». В інших режимах «1» — звичайний текст:
     - звичайний режим (business) -> видаляється як сміття;
     - режим введення пароля -> рахується невірним паролем;
     - «Бот під замовлення» -> йде власнику як частина заявки;
     - при менеджері -> лишається в діалозі.
   У приватній ЛС бота «1» в «Особисте» просто повертає меню, нічого
   не стираючи.
Додатково: «страховка» по часу (10 хв) — якщо в звичайному режимі
(business-чат) остання картка «протухла», бот при видаленні сміттєвого
тексту клієнта надсилає свіжу копію тієї ж картки.

ВАЖЛИВО ПРО RENDER: якщо БД (bot_data.db) лежить не на постійному
диску (Persistent Disk), Render стирає її при кожному передеплої —
саме тому «на третій раз» бот "забував" клієнта. Підключіть постійний
диск і вкажіть DB_PATH на нього, інакше стан буде губитися незалежно
від цих виправлень.
=========================================================
"""
import os
import re
import time
import asyncio
import logging
import sqlite3
import hashlib
import hmac
from contextlib import contextmanager
from datetime import datetime, timedelta
from html import escape
from typing import Optional

from aiogram import Bot, Dispatcher, types, F
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiohttp import web

from bybit_service import get_all_usdt_tickers, get_coin_full_analysis

# =========================================================
# ЛОГИРОВАНИЕ
# =========================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
logger = logging.getLogger(__name__)

# =========================================================
# ДАННЫЕ И НАСТРОЙКИ
# =========================================================
# =========================================================
# ВСЕ ДАННЫЕ ПРОПИСАНЫ ПРЯМО В КОДЕ — переменные окружения Render не нужны.
# (Из окружения читается только PORT, его Render задаёт сам.)
# Позже для безопасности замени токен и пароль на новые.
# =========================================================
TOKEN = "8957978373:AAEv1Bpsfu2TyQVPuIFxUHXo7abVUBqSYB8"
MY_CHAT_ID = 8980459481
MY_PHONE_NUMBER = "+380632873008"
DISCORD_LINK = "https://discord.gg/your_link_here"   # заглушка — замени на свою ссылку
ACCESS_KEY = "qwerty17"                               # пароль FX-доступа
ACCESS_KEY_HASH = hashlib.sha256(ACCESS_KEY.encode()).hexdigest()
DB_PATH = "bot_data.db"

# Поведение, где я отошёл от буквы концепции (можно вернуть True/False):
# Удалять ли самое первое сообщение владельца при подключении менеджера.
# False — клиент увидит твоё «Здравствуйте!».
DELETE_OWNER_FIRST_MESSAGE = False
# Разрешать ли клиенту сброс командой «1», пока менеджер подключён.
# False — случайная «1» не снесёт живой диалог.
ALLOW_CLIENT_RESET_IN_MANAGER_MODE = False

AUTO_CLEANUP_HOURS = 47          # неактивность до полной очистки
CLEANUP_CHECK_SECONDS = 1800     # как часто проверять (30 мин)
OWNER_STOP_COMMANDS = {"*", "stop", "off", ".off", "/stop"}
CARD_REFRESH_MINUTES = 10        # «страховка»: через сколько минут обновлять протухшую карточку
SELF_DELETE_TTL_SECONDS = 300    # сколько помнить свои же удаления, чтобы не сбрасывать состояние самим себе

bot = Bot(token=TOKEN)
dp = Dispatcher()

# =========================================================
# ТЕКСТЫ
# =========================================================
WELCOME_TEXT = (
    "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
    "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
    "Оберіть формат нашого спілкування:\n"
    "вас цікавить співпраця щодо IT-розробки,\n"
    "чи ви бажаєте написати мені особисто?\n\n"
    "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
)

MAIN_MENU_TEXT = (
    "🎯 <b>ГОЛОВНЕ МЕНЮ ПОСЛУГ</b>\n\n"
    "Оберіть напрямок, який вас цікавить:"
)

PERSONAL_CHAT_TEXT = (
    "✍️ <b>ОСОБИСТИЙ ЧАТ ВІДКРИТО</b>\n\n"
    "Опишіть ваше запитання або тему нижче.\n"
    "Я прочитаю повідомлення та відповім за першої можливості!\n\n"
    "<b>💡 НАДІШЛІТЬ «1» У ЧАТ, ЯКЩО БАЖАЄТЕ ПОВЕРНУТИСЯ ДО ГОЛОВНОГО МЕНЮ.</b>"
)

# =========================================================
# БАЗА ДАННЫХ
# =========================================================
@contextmanager
def db():
    """Соединение с БД: commit при успехе, rollback при ошибке, ВСЕГДА close."""
    conn = sqlite3.connect(DB_PATH, timeout=15)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn, table: str, column: str, ddl: str):
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_db():
    folder = os.path.dirname(DB_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with db() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages_history (
                chat_id INTEGER,
                message_id INTEGER,
                business_connection_id TEXT,
                created_at TEXT,
                PRIMARY KEY (chat_id, message_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_states (
                chat_id INTEGER PRIMARY KEY,
                is_personal INTEGER DEFAULT 0,
                is_welcomed INTEGER DEFAULT 0,
                is_manager_active INTEGER DEFAULT 0,
                is_awaiting_key INTEGER DEFAULT 0,
                biz_connection_id TEXT,
                last_activity TEXT
            )
        """)
        # миграция старой БД
        _ensure_column(conn, "messages_history", "created_at", "created_at TEXT")
        _ensure_column(conn, "user_states", "is_awaiting_key", "is_awaiting_key INTEGER DEFAULT 0")
        # --- новые поля (правки 3 и 4) ---
        _ensure_column(conn, "user_states", "is_order", "is_order INTEGER DEFAULT 0")
        _ensure_column(conn, "user_states", "last_card_key", "last_card_key TEXT")
        _ensure_column(conn, "user_states", "last_card_text", "last_card_text TEXT")
        _ensure_column(conn, "user_states", "last_card_msg_id", "last_card_msg_id INTEGER")
        _ensure_column(conn, "user_states", "last_card_at", "last_card_at TEXT")


def db_save_message(chat_id: int, msg_id: int, biz_id: Optional[str] = None):
    try:
        now = datetime.now().isoformat()
        with db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO messages_history "
                "(chat_id, message_id, business_connection_id, created_at) VALUES (?, ?, ?, ?)",
                (chat_id, msg_id, biz_id, now)
            )
            conn.execute("""
                INSERT INTO user_states (chat_id, biz_connection_id, last_activity)
                VALUES (?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    biz_connection_id = COALESCE(excluded.biz_connection_id, user_states.biz_connection_id),
                    last_activity = excluded.last_activity
            """, (chat_id, biz_id, now))
    except Exception as e:
        logger.error(f"db_save_message: {e}")


def db_get_and_clear_history(chat_id: int):
    try:
        with db() as conn:
            rows = conn.execute(
                "SELECT message_id, business_connection_id FROM messages_history WHERE chat_id = ?",
                (chat_id,)
            ).fetchall()
            conn.execute("DELETE FROM messages_history WHERE chat_id = ?", (chat_id,))
            return rows
    except Exception as e:
        logger.error(f"db_get_and_clear_history: {e}")
        return []


def db_purge_message_rows(chat_id: int):
    """Просто очищает трекинг сообщений в БД без попытки удалить их в Telegram
    (используется, когда сообщения уже удалены самим клиентом)."""
    try:
        with db() as conn:
            conn.execute("DELETE FROM messages_history WHERE chat_id = ?", (chat_id,))
    except Exception as e:
        logger.error(f"db_purge_message_rows: {e}")


def db_set_user_state(chat_id: int, is_personal: Optional[int] = None, is_welcomed: Optional[int] = None,
                      is_manager: Optional[int] = None, is_awaiting_key: Optional[int] = None,
                      is_order: Optional[int] = None, biz_id: Optional[str] = None, touch: bool = True):
    try:
        with db() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO user_states (chat_id, last_activity) VALUES (?, ?)",
                (chat_id, now)
            )
            updates, params = [], []
            if is_personal is not None:
                updates.append("is_personal = ?")
                params.append(is_personal)
            if is_welcomed is not None:
                updates.append("is_welcomed = ?")
                params.append(is_welcomed)
            if is_manager is not None:
                updates.append("is_manager_active = ?")
                params.append(is_manager)
            if is_awaiting_key is not None:
                updates.append("is_awaiting_key = ?")
                params.append(is_awaiting_key)
            if is_order is not None:
                updates.append("is_order = ?")
                params.append(is_order)
            if biz_id is not None:
                updates.append("biz_connection_id = ?")
                params.append(biz_id)
            if touch:
                updates.append("last_activity = ?")
                params.append(now)
            if updates:
                params.append(chat_id)
                conn.execute(f"UPDATE user_states SET {', '.join(updates)} WHERE chat_id = ?", params)
    except Exception as e:
        logger.error(f"db_set_user_state: {e}")


def db_set_last_card(chat_id: int, key: Optional[str], text: Optional[str], msg_id: Optional[int]):
    """Запоминает последнюю показанную клиенту карточку — нужно для
    «страховки» по времени (правило про протухшую карточку)."""
    try:
        with db() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO user_states (chat_id, last_activity) VALUES (?, ?)",
                (chat_id, now)
            )
            conn.execute(
                "UPDATE user_states SET last_card_key = ?, last_card_text = ?, "
                "last_card_msg_id = ?, last_card_at = ? WHERE chat_id = ?",
                (key, text, msg_id, now, chat_id)
            )
    except Exception as e:
        logger.error(f"db_set_last_card: {e}")


def db_get_user_state(chat_id: int) -> dict:
    try:
        with db() as conn:
            row = conn.execute(
                "SELECT is_personal, is_welcomed, is_manager_active, is_awaiting_key, biz_connection_id, "
                "is_order, last_card_key, last_card_text, last_card_at "
                "FROM user_states WHERE chat_id = ?",
                (chat_id,)
            ).fetchone()
            if row:
                return {
                    "is_personal": bool(row[0]),
                    "is_welcomed": bool(row[1]),
                    "is_manager": bool(row[2]),
                    "is_awaiting_key": bool(row[3]),
                    "biz_id": row[4],
                    "is_order": bool(row[5]),
                    "last_card_key": row[6],
                    "last_card_text": row[7],
                    "last_card_at": row[8],
                }
    except Exception as e:
        logger.error(f"db_get_user_state: {e}")
    return {"is_personal": False, "is_welcomed": False, "is_manager": False,
            "is_awaiting_key": False, "biz_id": None, "is_order": False,
            "last_card_key": None, "last_card_text": None, "last_card_at": None}


def db_mark_welcomed_atomic(chat_id: int) -> bool:
    """True, если именно этот вызов пометил чат как welcomed (защита от двойного приветствия)."""
    try:
        with db() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO user_states (chat_id, last_activity) VALUES (?, ?)",
                (chat_id, now)
            )
            cur = conn.execute(
                "UPDATE user_states SET is_welcomed = 1, last_activity = ? "
                "WHERE chat_id = ? AND is_welcomed = 0",
                (now, chat_id)
            )
            return cur.rowcount > 0
    except Exception as e:
        logger.error(f"db_mark_welcomed_atomic: {e}")
        return False


def db_get_stale_chats(cutoff_iso: str):
    """Чаты, неактивные с cutoff и содержащие что-то, что нужно очистить."""
    try:
        with db() as conn:
            return conn.execute("""
                SELECT chat_id, biz_connection_id FROM user_states
                WHERE last_activity IS NOT NULL AND last_activity < ?
                  AND (is_personal = 1 OR is_welcomed = 1 OR is_manager_active = 1 OR is_awaiting_key = 1
                       OR is_order = 1
                       OR EXISTS (SELECT 1 FROM messages_history h WHERE h.chat_id = user_states.chat_id))
            """, (cutoff_iso,)).fetchall()
    except Exception as e:
        logger.error(f"db_get_stale_chats: {e}")
        return []


def db_purge_old_states(cutoff_iso: str):
    """Удаляет давно неактивные пустые записи, чтобы БД не разрасталась."""
    try:
        with db() as conn:
            conn.execute("""
                DELETE FROM user_states
                WHERE last_activity IS NOT NULL AND last_activity < ?
                  AND is_personal = 0 AND is_welcomed = 0 AND is_manager_active = 0 AND is_awaiting_key = 0
                  AND is_order = 0
                  AND NOT EXISTS (SELECT 1 FROM messages_history h WHERE h.chat_id = user_states.chat_id)
            """, (cutoff_iso,))
    except Exception as e:
        logger.error(f"db_purge_old_states: {e}")


init_db()

# =========================================================
# КЛАВИАТУРЫ
# =========================================================
start_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="💼    Стосовно співпраці та розробки    💼", callback_data="start_work")],
        [InlineKeyboardButton(text="💬    Написати особисте повідомлення    💬", callback_data="start_personal")]
    ]
)

topics_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🤖   Бот під замовлення [🔥 Популярне]   🤖", callback_data="topic_bot")],
        [InlineKeyboardButton(text="📊   Сервер FX Funded [🟢 Онлайн]   📊", callback_data="topic_fx")],
        [InlineKeyboardButton(text="💬   Прямий зв'язок [⚡️ Швидка відповідь]   💬", callback_data="topic_direct")],
        [InlineKeyboardButton(text="📞   Зв'язок з менеджером [⏳ Очікування]   📞", callback_data="topic_manager")],
        [InlineKeyboardButton(text="⬅️   Назад   ⬅️", callback_data="back_to_welcome")],
        [InlineKeyboardButton(text="❌   Завершити діалог   ❌", callback_data="end_chat")]
    ]
)

fx_menu_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⚡️ Цікавить доступ до сервера", callback_data="fx_request")],
        [InlineKeyboardButton(text="🗝 Прямий вхід", callback_data="fx_direct_login")],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="continue_flow")]
    ]
)

fx_auth_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="topic_fx")],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="continue_flow")]
    ]
)

fx_retry_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Спробувати знову", callback_data="fx_direct_login")],
        [InlineKeyboardButton(text="📞 Зв'язок з менеджером", callback_data="topic_manager")],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="continue_flow")]
    ]
)

discord_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="👾 Увійти в Discord", url=DISCORD_LINK)],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="continue_flow")]
    ]
)

back_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="continue_flow")]
    ]
)

# Реестр клавиатур по ключу — используется «страховкой» по времени,
# чтобы можно было переслать актуальную клавиатуру вместе с последней картой.
KEYBOARDS = {
    "start": start_inline_keyboard,
    "topics": topics_inline_keyboard,
    "fx_menu": fx_menu_keyboard,
    "fx_auth": fx_auth_keyboard,
    "fx_retry": fx_retry_keyboard,
    "discord": discord_keyboard,
    "back": back_inline_keyboard,
}

# =========================================================
# ЗАЩИТА ОТ СОБСТВЕННЫХ УДАЛЕНИЙ (для deleted_business_messages)
# =========================================================
# chat_id -> {message_id: timestamp}. Когда бот сам удаляет сообщения в
# business-чате, они попадают сюда. Если потом прилетает событие
# deleted_business_messages с теми же ID — значит, это не клиент стёр
# переписку, а мы сами её почистили, и сбрасывать состояние не нужно.
_recent_self_deletes: dict[int, dict[int, float]] = {}


def _mark_self_deleted(chat_id: int, ids: list):
    now = time.monotonic()
    bucket = _recent_self_deletes.setdefault(chat_id, {})
    for mid in ids:
        bucket[mid] = now


def _pop_self_deleted(chat_id: int, ids: set) -> set:
    bucket = _recent_self_deletes.get(chat_id)
    if not bucket:
        return set()
    matched = {mid for mid in ids if mid in bucket}
    for mid in matched:
        bucket.pop(mid, None)
    if not bucket:
        _recent_self_deletes.pop(chat_id, None)
    return matched


def _prune_self_deletes():
    now = time.monotonic()
    for chat_id in list(_recent_self_deletes.keys()):
        bucket = _recent_self_deletes[chat_id]
        for mid in list(bucket.keys()):
            if now - bucket[mid] > SELF_DELETE_TTL_SECONDS:
                bucket.pop(mid, None)
        if not bucket:
            _recent_self_deletes.pop(chat_id, None)


# =========================================================
# ВСПОМОГАТЕЛЬНЫЕ (отправка / удаление)
# =========================================================
def format_user_info(user: Optional[types.User]) -> tuple[str, str]:
    if not user:
        return "Без імені", "ID: невідомо"
    safe_name = escape(user.full_name) if user.full_name else "Без імені"
    username = f"@{user.username}" if user.username else f"ID: {user.id}"
    return safe_name, username


async def notify_owner(text: str):
    try:
        await bot.send_message(MY_CHAT_ID, text, parse_mode="HTML")
    except Exception as e:
        logger.error(f"notify_owner: {e}")


async def safe_send_and_save(chat_id: int, text: str, reply_markup=None, biz_id: Optional[str] = None,
                             card_key: Optional[str] = None):
    try:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
            business_connection_id=biz_id,
            parse_mode="HTML"
        )
        if sent:
            db_save_message(chat_id, sent.message_id, biz_id)
            if card_key is not None:
                db_set_last_card(chat_id, card_key, text, sent.message_id)
        return sent
    except Exception as e:
        logger.error(f"safe_send_and_save chat={chat_id}: {type(e).__name__}: {e}")
        return None


async def _delete_ids(chat_id: int, ids: list, biz_id: Optional[str]) -> int:
    """
    Удаляет сообщения пачками по 100.
    Business-чат  -> deleteBusinessMessages (у deleteMessage НЕТ business_connection_id!)
    Обычный чат   -> deleteMessages.
    Если пачка не прошла — пробуем по одному.
    Все реально удалённые ID помечаются как "свои", чтобы событие
    deleted_business_messages по ним не сбрасывало состояние чата.
    """
    deleted_ids = []
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        try:
            if biz_id:
                await bot.delete_business_messages(business_connection_id=biz_id, message_ids=batch)
            else:
                await bot.delete_messages(chat_id=chat_id, message_ids=batch)
            deleted_ids.extend(batch)
            continue
        except Exception as e:
            logger.warning(f"Пачка не удалилась (chat={chat_id}, biz={biz_id}): {type(e).__name__}: {e}. Пробую по одному.")

        for mid in batch:
            try:
                if biz_id:
                    await bot.delete_business_messages(business_connection_id=biz_id, message_ids=[mid])
                else:
                    await bot.delete_message(chat_id=chat_id, message_id=mid)
                deleted_ids.append(mid)
            except Exception as e:
                logger.error(f"❌ НЕ удалено chat={chat_id}, msg={mid}, biz={biz_id}: {type(e).__name__}: {e}")
            await asyncio.sleep(0.05)

    if deleted_ids and biz_id:
        # Только для business-чатов — только там прилетает deleted_business_messages
        _mark_self_deleted(chat_id, deleted_ids)

    return len(deleted_ids)


async def safe_delete_message(chat_id: int, message_id: int, biz_id: Optional[str] = None) -> bool:
    ok = await _delete_ids(chat_id, [message_id], biz_id)
    if ok:
        logger.info(f"✅ Удалено: chat={chat_id}, msg={message_id}, biz={biz_id}")
    return bool(ok)


async def delete_or_track(chat_id: int, message_id: int, biz_id: Optional[str] = None):
    """Удаляем сразу; если не вышло — запоминаем, чтобы стереть при очистке чата."""
    if not await safe_delete_message(chat_id, message_id, biz_id):
        db_save_message(chat_id, message_id, biz_id)


async def clear_all_chat_history(chat_id: int, biz_id: Optional[str] = None):
    state = db_get_user_state(chat_id)
    default_biz = biz_id or state["biz_id"]

    rows = db_get_and_clear_history(chat_id)
    groups: dict = {}
    for m_id, b_id in rows:
        groups.setdefault(b_id or default_biz, []).append(m_id)

    total = 0
    for target_biz, ids in groups.items():
        total += await _delete_ids(chat_id, sorted(ids), target_biz)
    logger.info(f"🧹 Очистка чата {chat_id}: удалено {total} из {len(rows)}, biz={default_biz}")


async def send_welcome_card(chat_id: int, biz_id: Optional[str] = None):
    """Стартовая карточка. Помечает чат как welcomed, чтобы не было второй карточки."""
    db_set_user_state(chat_id, is_welcomed=1)
    await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard, biz_id, card_key="start")


async def full_reset(chat_id: int, biz_id: Optional[str], trigger_message_id: Optional[int] = None):
    """Правило 2 (старой концепции) + правки 3/4: полный сброс + очистка + новое приветствие."""
    db_set_user_state(chat_id, is_personal=0, is_welcomed=0, is_manager=0, is_awaiting_key=0, is_order=0)
    if trigger_message_id:
        db_save_message(chat_id, trigger_message_id, biz_id)
    await clear_all_chat_history(chat_id, biz_id)
    await send_welcome_card(chat_id, biz_id)


async def forward_to_owner(message: types.Message):
    """
    Пересылка владельцу: заголовок + содержимое.
    copy_message из бизнес-чата ненадёжен, поэтому отправляем содержимое сами (по file_id).
    """
    name, username = format_user_info(message.from_user)
    header = (
        f"📩 <b>НОВЕ ПОВІДОМЛЕННЯ В ОСОБИСТОМУ ДІАЛОЗІ</b>\n"
        f"👤 <b>Від:</b> {name} ({escape(username)})"
    )
    try:
        await bot.send_message(MY_CHAT_ID, header, parse_mode="HTML")
        caption = message.caption
        if message.text:
            await bot.send_message(MY_CHAT_ID, message.text, parse_mode=None)
        elif message.photo:
            await bot.send_photo(MY_CHAT_ID, message.photo[-1].file_id, caption=caption)
        elif message.video:
            await bot.send_video(MY_CHAT_ID, message.video.file_id, caption=caption)
        elif message.animation:
            await bot.send_animation(MY_CHAT_ID, message.animation.file_id, caption=caption)
        elif message.document:
            await bot.send_document(MY_CHAT_ID, message.document.file_id, caption=caption)
        elif message.voice:
            await bot.send_voice(MY_CHAT_ID, message.voice.file_id, caption=caption)
        elif message.audio:
            await bot.send_audio(MY_CHAT_ID, message.audio.file_id, caption=caption)
        elif message.video_note:
            await bot.send_video_note(MY_CHAT_ID, message.video_note.file_id)
        elif message.sticker:
            await bot.send_sticker(MY_CHAT_ID, message.sticker.file_id)
        elif message.location:
            await bot.send_location(MY_CHAT_ID, message.location.latitude, message.location.longitude)
        elif message.contact:
            await bot.send_contact(
                MY_CHAT_ID, message.contact.phone_number, message.contact.first_name,
                last_name=message.contact.last_name
            )
        else:
            await bot.send_message(MY_CHAT_ID, "📎 [Непідтримуваний тип повідомлення]", parse_mode=None)
    except Exception as e:
        logger.error(f"Пересылка владельцу: {type(e).__name__}: {e}")


# =========================================================
# ОБРАБОТКА СООБЩЕНИЙ (business-чат и личка бота — общая логика)
# =========================================================
async def handle_owner_message(message: types.Message, chat_id: int, biz_id: Optional[str],
                               st: dict, lower: str):
    # 4. Выключение менеджера -> (правка 3) теперь полный сброс + свежее привітання,
    # а не просто карточка "Діалог завершено"
    if lower in OWNER_STOP_COMMANDS:
        await full_reset(chat_id, biz_id, message.message_id)
        return

    # 5. Подключение менеджера (первое сообщение владельца)
    if not st["is_manager"] and not st["is_personal"]:
        db_set_user_state(chat_id, is_manager=1, is_awaiting_key=0, is_order=0)
        if DELETE_OWNER_FIRST_MESSAGE:
            await delete_or_track(chat_id, message.message_id, biz_id)
        else:
            db_save_message(chat_id, message.message_id, biz_id)
        await safe_send_and_save(
            chat_id, "🟢 <b>Менеджер підключився до діалогу та на зв'язку!</b>", None, biz_id
        )
        return

    # 6. Менеджер уже в диалоге / ответ клиенту в личном режиме — не трогаем,
    # но запоминаем, чтобы очистка при завершении стёрла и сообщения владельца
    db_save_message(chat_id, message.message_id, biz_id)


async def handle_client_message(message: types.Message, chat_id: int, biz_id: Optional[str],
                                st: dict, text: str, lower: str, is_business: bool):
    # 1а. Команда «1» — повний скид, ТІЛЬКИ в режимі «Особисте» (Правило 4)
    if text == "1" and st["is_personal"]:
        if is_business:
            await full_reset(chat_id, biz_id, message.message_id)
        else:
            # У приватній ЛС бота нічого не стираємо (Правило 2) — просто знову показуємо меню
            db_set_user_state(chat_id, is_personal=0, is_order=0, is_awaiting_key=0)
            db_save_message(chat_id, message.message_id, biz_id)
            await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard, biz_id, card_key="start")
        return

    # 1б. /start у приватній ЛС бота — як і раніше, повний скид (крім режиму менеджера)
    if not is_business and lower.startswith("/start") and not st["is_manager"]:
        await full_reset(chat_id, biz_id, message.message_id)
        return

    # 2. Ввод пароля FX (приоритет над остальным). Пароль стираем сразу.
    if st["is_awaiting_key"]:
        await delete_or_track(chat_id, message.message_id, biz_id)
        entered_hash = hashlib.sha256(text.encode()).hexdigest()
        if ACCESS_KEY_HASH and hmac.compare_digest(entered_hash, ACCESS_KEY_HASH):
            db_set_user_state(chat_id, is_awaiting_key=0)
            await safe_send_and_save(
                chat_id,
                "🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:",
                discord_keyboard, biz_id, card_key="discord"
            )
        else:
            # флаг остаётся — попытки бесконечные (Правило 9)
            await safe_send_and_save(
                chat_id,
                "❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:",
                fx_retry_keyboard, biz_id, card_key="fx_retry"
            )
        return

    # 3. Особистий чат / приём ТЗ («Бот під замовлення») — пересилаємо власнику (Правило 4)
    if st["is_personal"] or st["is_order"]:
        db_save_message(chat_id, message.message_id, biz_id)
        await forward_to_owner(message)
        return

    # 4. Менеджер подключён — диалог свободный, ничего не удаляем
    if st["is_manager"]:
        db_save_message(chat_id, message.message_id, biz_id)
        return

    # 5. Первое сообщение — приветствие (атомарно)
    if db_mark_welcomed_atomic(chat_id):
        db_save_message(chat_id, message.message_id, biz_id)
        await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard, biz_id, card_key="start")
        return

    # 6. Всё остальное — чистим ТІЛЬКИ в business-чаті (Правило 2)
    if not is_business:
        db_save_message(chat_id, message.message_id, biz_id)
        return

    await delete_or_track(chat_id, message.message_id, biz_id)

    # «Страховка» по времени: протухшую (>10 мин) карточку обновляем свежей копией.
    # В личном режиме и при менеджере сюда мы вообще не попадаем, так что
    # ограничение выполняется само собой.
    if st["last_card_at"]:
        try:
            last_dt = datetime.fromisoformat(st["last_card_at"])
        except ValueError:
            last_dt = None
        if last_dt and (datetime.now() - last_dt) > timedelta(minutes=CARD_REFRESH_MINUTES):
            key_to_use = st["last_card_key"] or "start"
            kb = KEYBOARDS.get(key_to_use)
            text_to_send = st["last_card_text"] or WELCOME_TEXT
            await safe_send_and_save(chat_id, text_to_send, kb, biz_id, card_key=key_to_use)


async def handle_message(message: types.Message, is_business: bool):
    # Сообщения, отправленные самим ботом от имени бизнес-аккаунта, обрабатывать нельзя
    if getattr(message, "sender_business_bot", None):
        return

    chat_id = message.chat.id
    biz_id = getattr(message, "business_connection_id", None) if is_business else None
    if biz_id:
        db_set_user_state(chat_id, biz_id=biz_id, touch=False)

    st = db_get_user_state(chat_id)
    text = (message.text or "").strip()
    lower = text.lower()
    is_owner = bool(is_business and message.from_user and message.from_user.id == MY_CHAT_ID)

    logger.info(
        f"📥 {'BUSINESS' if is_business else 'PRIVATE'}: chat={chat_id}, biz={biz_id}, "
        f"from={message.from_user.id if message.from_user else None}, owner={is_owner}, text={text[:60]!r}"
    )

    try:
        if is_owner:
            await handle_owner_message(message, chat_id, biz_id, st, lower)
        else:
            await handle_client_message(message, chat_id, biz_id, st, text, lower, is_business)
    except Exception:
        logger.exception("handle_message")


@dp.business_message()
async def on_business_message(message: types.Message):
    await handle_message(message, is_business=True)


@dp.message(F.chat.type == "private")
async def on_private_message(message: types.Message):
    await handle_message(message, is_business=False)


@dp.deleted_business_messages()
async def on_deleted_business_messages(deletion: types.BusinessMessagesDeleted):
    """Правило 1: клиент удалил переписку «для обох» в business-чате.
    Сбрасываем состояние чата, чтобы следующее сообщение снова стало «первым»
    и вызвало привітання. Если это удаление — наше собственное (бот сам
    чистил сообщения), состояние НЕ сбрасываем."""
    chat_id = deletion.chat.id
    biz_id = deletion.business_connection_id
    ids = set(deletion.message_ids or [])
    if not ids:
        return

    self_deleted = _pop_self_deleted(chat_id, ids)
    if ids <= self_deleted:
        # Это мы сами удалили эти сообщения — ничего не сбрасываем
        return

    logger.info(f"🗑️ Клієнт видалив листування (для обох): chat={chat_id}, ids={ids - self_deleted}")
    db_set_user_state(chat_id, is_personal=0, is_order=0, is_welcomed=0, is_manager=0,
                      is_awaiting_key=0, touch=False)
    db_purge_message_rows(chat_id)


# =========================================================
# ОБРАБОТЧИКИ КНОПОК
# =========================================================
def cb_ctx(cb: types.CallbackQuery) -> tuple[int, Optional[str]]:
    msg = cb.message
    chat_id = msg.chat.id if msg else cb.from_user.id
    biz_id = getattr(msg, "business_connection_id", None) if msg else None
    if not biz_id:
        biz_id = db_get_user_state(chat_id)["biz_id"]
    return chat_id, biz_id


async def answer_cb(cb: types.CallbackQuery):
    try:
        await cb.answer()
    except Exception:
        pass


async def edit_card(cb: types.CallbackQuery, text: str, reply_markup=None, card_key: Optional[str] = None):
    """Редактирует карточку, при неудаче отправляет новую."""
    await answer_cb(cb)
    msg = cb.message
    if not msg:
        return
    chat_id, biz_id = cb_ctx(cb)
    try:
        await bot.edit_message_text(
            text=text,
            chat_id=chat_id,
            message_id=msg.message_id,
            business_connection_id=biz_id,
            reply_markup=reply_markup,
            parse_mode="HTML"
        )
        db_save_message(chat_id, msg.message_id, biz_id)
        if card_key is not None:
            db_set_last_card(chat_id, card_key, text, msg.message_id)
    except Exception as e:
        if "message is not modified" in str(e).lower():
            return
        logger.error(f"Ошибка редактирования chat={chat_id}: {type(e).__name__}: {e}")
        await safe_send_and_save(chat_id, text, reply_markup, biz_id, card_key=card_key)


async def process_start_work(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_personal=0, is_order=0, is_awaiting_key=0)
    await edit_card(cb, MAIN_MENU_TEXT, topics_inline_keyboard, card_key="topics")


async def process_start_personal(cb: types.CallbackQuery):
    await answer_cb(cb)
    chat_id, biz_id = cb_ctx(cb)

    safe_name, username = format_user_info(cb.from_user)
    await notify_owner(
        f"🔔 <b>КОРИСТУВАЧ ВІДКРИВ ОСОБИСТИЙ ЧАТ</b>\n\n"
        f"👤 <b>Від:</b> {safe_name} ({escape(username)})\n"
        f"ℹ️ <i>Користувач відкрив особисті повідомлення, але ще нічого не написав.</i>"
    )

    db_set_user_state(chat_id, is_personal=1, is_welcomed=1, is_manager=0, is_awaiting_key=0,
                      is_order=0, biz_id=biz_id)
    await clear_all_chat_history(chat_id, biz_id)
    await safe_send_and_save(chat_id, PERSONAL_CHAT_TEXT, None, biz_id)


async def process_back_to_welcome(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_personal=0, is_order=0, is_awaiting_key=0)   # is_welcomed НЕ сбрасываем
    await edit_card(cb, WELCOME_TEXT, start_inline_keyboard, card_key="start")


async def process_continue(cb: types.CallbackQuery):
    chat_id, biz_id = cb_ctx(cb)
    st = db_get_user_state(chat_id)

    if st["is_order"]:
        # Правило 3: выход из «Бот під замовлення» через «Головне меню» —
        # полная очистка и свежая карточка главного меню
        await answer_cb(cb)
        db_set_user_state(chat_id, is_personal=0, is_order=0, is_awaiting_key=0)
        await clear_all_chat_history(chat_id, biz_id)
        await safe_send_and_save(chat_id, MAIN_MENU_TEXT, topics_inline_keyboard, biz_id, card_key="topics")
        return

    db_set_user_state(chat_id, is_personal=0, is_order=0, is_awaiting_key=0)
    await edit_card(cb, MAIN_MENU_TEXT, topics_inline_keyboard, card_key="topics")


async def process_bot(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    # Правка 4: «Бот під замовлення» — отдельный режим is_order (не is_personal)
    db_set_user_state(chat_id, is_personal=0, is_order=1, is_awaiting_key=0)
    await edit_card(
        cb,
        "Супер! 🎯 Напишіть ваше запитання щодо розробки бота нижче:",
        back_inline_keyboard, card_key="back"
    )


async def process_fx(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_awaiting_key=0, is_order=0)
    await edit_card(cb, "📊 Закрита інфраструктура FX Funded.\nОберіть дію:", fx_menu_keyboard, card_key="fx_menu")


async def process_fx_request(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_awaiting_key=0, is_order=0)
    safe_name, username = format_user_info(cb.from_user)
    await notify_owner(f"🚨 <b>Заявка на сервер FX!</b>\nВід: {escape(username)} ({safe_name})")
    await edit_card(cb, "✅ Заявку подано! Очікуйте на відповідь менеджера.", back_inline_keyboard, card_key="back")


async def process_fx_direct_login(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_awaiting_key=1, is_order=0)
    await edit_card(
        cb,
        "🔒 <b>АВТОРИЗАЦІЯ ДОСТУПУ</b>\nВведіть секретний пароль для доступу до системи:",
        fx_auth_keyboard, card_key="fx_auth"
    )


async def process_direct_chat(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_awaiting_key=0, is_order=0)
    safe_name, username = format_user_info(cb.from_user)
    await notify_owner(
        f"🚨 <b>Виклик у чат!</b>\nКористувач: {escape(username)} ({safe_name}) кличе на зв'язок!"
    )
    await edit_card(cb, "Чудово! Сигнал відправлено. Очікуйте на зв'язок! ✍️", back_inline_keyboard, card_key="back")


async def process_manager(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_awaiting_key=0, is_order=0)
    await edit_card(
        cb, f"Номер менеджера: {MY_PHONE_NUMBER}\nЧекаємо на дзвінок! 📞", back_inline_keyboard, card_key="back"
    )


async def process_end_chat(cb: types.CallbackQuery):
    chat_id, _ = cb_ctx(cb)
    db_set_user_state(chat_id, is_welcomed=0, is_manager=0, is_personal=0, is_awaiting_key=0, is_order=0)
    await edit_card(
        cb, "Чат завершено. Якщо знадобиться допомога — просто напишіть! 👋", back_inline_keyboard, card_key="back"
    )


dp.callback_query.register(process_start_work, F.data == "start_work")
dp.callback_query.register(process_start_personal, F.data == "start_personal")
dp.callback_query.register(process_back_to_welcome, F.data == "back_to_welcome")
dp.callback_query.register(process_continue, F.data == "continue_flow")
dp.callback_query.register(process_bot, F.data == "topic_bot")
dp.callback_query.register(process_fx, F.data == "topic_fx")
dp.callback_query.register(process_fx_request, F.data == "fx_request")
dp.callback_query.register(process_fx_direct_login, F.data == "fx_direct_login")
dp.callback_query.register(process_direct_chat, F.data == "topic_direct")
dp.callback_query.register(process_manager, F.data == "topic_manager")
dp.callback_query.register(process_end_chat, F.data == "end_chat")


# =========================================================
# ЛОГИРОВАНИЕ БИЗНЕС-ПОДКЛЮЧЕНИЯ
# =========================================================
@dp.business_connection()
async def on_business_connection(connection: types.BusinessConnection):
    """Логируем права бота при подключении к бизнес-аккаунту."""
    logger.info(
        f"🔗 BUSINESS CONNECTION: id={connection.id}, "
        f"user_chat_id={getattr(connection, 'user_chat_id', None)}, "
        f"is_enabled={getattr(connection, 'is_enabled', None)}, "
        f"can_reply={getattr(connection, 'can_reply', None)}, "
        f"rights={getattr(connection, 'rights', None)}"
    )


# =========================================================
# АВТО-ОЧИСТКА
# =========================================================
async def auto_cleanup_task():
    while True:
        try:
            await asyncio.sleep(CLEANUP_CHECK_SECONDS)
            cutoff = (datetime.now() - timedelta(hours=AUTO_CLEANUP_HOURS)).isoformat()
            for chat_id, biz_id in db_get_stale_chats(cutoff):
                logger.info(f"Авто-очистка чата {chat_id}")
                db_set_user_state(chat_id, is_personal=0, is_welcomed=0, is_manager=0,
                                  is_awaiting_key=0, is_order=0, touch=False)
                await clear_all_chat_history(chat_id, biz_id)
            db_purge_old_states((datetime.now() - timedelta(days=30)).isoformat())
            _prune_self_deletes()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("auto_cleanup_task")


# =========================================================
# ВЕБ-СЕРВЕР (Mini App + health)
# =========================================================
async def handle_index(request):
    try:
        with open("index.html", "r", encoding="utf-8") as f:
            return web.Response(text=f.read(), content_type="text/html")
    except Exception as e:
        logger.error(f"handle_index: {e}")
        return web.Response(text="Mini App is unavailable", status=500)


async def handle_tickers(request):
    try:
        tickers = await get_all_usdt_tickers()
        return web.json_response(tickers if tickers else [])
    except Exception as e:
        logger.error(f"handle_tickers: {e}")
        return web.json_response([])


async def handle_analysis(request):
    try:
        symbol = re.sub(r"[^A-Za-z0-9]", "", request.query.get("symbol", "BTC"))[:15].upper() or "BTC"
        data = await get_coin_full_analysis(symbol)
        return web.json_response(data if data else {})
    except Exception as e:
        logger.error(f"handle_analysis: {e}")
        return web.json_response({})


async def handle_health(request):
    return web.Response(text="OK")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/tickers", handle_tickers)
    app.router.add_get("/api/analysis", handle_analysis)
    app.router.add_get("/health", handle_health)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"Веб-сервер запущен на порту {port}")


# =========================================================
# ПОЛЛИНГ
# =========================================================
async def start_bot_polling():
    while True:
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            me = await bot.get_me()
            logger.info(f"Запуск polling для @{me.username}...")
            await dp.start_polling(
                bot,
                allowed_updates=dp.resolve_used_update_types(),
                handle_signals=False
            )
            break
        except TelegramUnauthorizedError:
            logger.critical("Неверный BOT_TOKEN — Telegram отклонил авторизацию. Останавливаюсь.")
            raise
        except Exception as e:
            logger.error(f"Ошибка polling: {e}. Перезапуск через 5 сек...")
            await asyncio.sleep(5)


# =========================================================
# MAIN
# =========================================================
async def main():
    # Веб-сервер поднимаем первым, чтобы Render сразу видел открытый порт
    await start_web_server()
    cleanup_task = asyncio.create_task(auto_cleanup_task())
    try:
        await start_bot_polling()
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем")
