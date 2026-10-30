"""
@VadimQuantAssistantBot — Telegram Business-бот (итоговая версия v3).

Все настройки (токен, пароль, ID, телефон, Discord) прописаны ПРЯМО В КОДЕ.
На Render ничего добавлять не нужно. Из окружения читается только PORT.

requirements.txt:
    aiogram>=3.20,<4
    aiohttp

Что учтено в этой версии (весь список из переписки):
 1. Клиент удалил/очистил переписку -> бот встречает его заново:
    - событие deleted_business_messages (сброс только если пропала карточка бота);
    - проверка карточки: при лишнем тексте бот проверяет, что его карточка ещё есть;
    - «протухшая» карточка (10 мин) заменяется свежей (одна карточка в чате).
 2. Автоудаление лишнего текста — ТОЛЬКО в business-чате. В личке самого бота
    ничего не удаляется и не стирается (кроме введённого пароля).
    Личка бота и business-чат имеют РАЗДЕЛЬНОЕ состояние.
 3. «Головне меню» из «Бот під замовлення» и команды менеджера (*, stop, off,
    .off, /stop) стирают чат и показывают свежую карточку.
 4. Команда «1» работает ТОЛЬКО в режиме «Написати особисте повідомлення».
    Режимы «Особисте» и «Бот під замовлення» разделены.
 5. Порядок «сначала новое — потом стереть старое»: чат не бывает пустым,
    поэтому Telegram не выкидывает клиента в список чатов.
 6. Нажатая карточка удаляется всегда, даже если база потеряна (перезапуск Render).
 7. Самопинг /health каждые 10 минут — бесплатный Render не засыпает.
 8. База лежит в /data (если там подключён Persistent Disk), иначе рядом с кодом.
 9. Метка «я сам удалил» ставится ДО удаления — бот не сбрасывает состояние себе.
10. Блокировка по чату — быстрые сообщения не создают двойных карточек.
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
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
from typing import Optional

from aiogram import Bot, Dispatcher, types, F
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiohttp import web, ClientSession, ClientTimeout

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
# ВСЕ ДАННЫЕ ПРОПИСАНЫ ПРЯМО В КОДЕ
# (Позже для безопасности замени токен и пароль на новые.)
# =========================================================
TOKEN = "8957978373:AAEv1Bpsfu2TyQVPuIFxUHXo7abVUBqSYB8"
MY_CHAT_ID = 8980459481
MY_PHONE_NUMBER = "+380632873008"
DISCORD_LINK = "https://discord.gg/your_link_here"   # заглушка — замени на свою ссылку
ACCESS_KEY = "qwerty17"                               # пароль FX-доступа
ACCESS_KEY_HASH = hashlib.sha256(ACCESS_KEY.encode()).hexdigest()

# Публичный адрес сервиса на Render (самопинг + мини-апп)
SELF_URL = "https://holost-v.onrender.com"

# Адрес мини-аппа "Беседа" — тот же Render (там отдаётся index.html из репозитория)
MINIAPP_URL = SELF_URL

# База: если на Render подключён Persistent Disk на /data — используем его
DB_PATH = "/data/bot_data.db" if os.path.isdir("/data") else "bot_data.db"

# Поведение (можно менять):
DELETE_OWNER_FIRST_MESSAGE = False   # False — клиент увидит твоё первое сообщение при подключении менеджера
AUTO_CLEANUP_HOURS = 47              # неактивность до полной очистки
CLEANUP_CHECK_SECONDS = 1800         # как часто проверять авто-очистку
KEEP_ALIVE_SECONDS = 600             # самопинг
CARD_REFRESH_MINUTES = 10            # через сколько минут «протухшая» карточка заменяется свежей
PROBE_MIN_INTERVAL_SECONDS = 15      # как часто максимум проверять существование карточки
OWNER_STOP_COMMANDS = {"*", "stop", "off", ".off", "/stop"}

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Режимы клиента
MODE_MENU = "menu"          # обычный режим: карточки, лишний текст удаляется
MODE_PERSONAL = "personal"  # «Написати особисте повідомлення» («1» работает ТОЛЬКО здесь)
MODE_ORDER = "order"        # «Бот під замовлення» (приём ТЗ)
MODE_PASSWORD = "password"  # ожидание пароля FX
MODE_MANAGER = "manager"    # владелец подключился к диалогу
INPUT_MODES = {MODE_PERSONAL, MODE_ORDER, MODE_PASSWORD}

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
        # Сообщения, которые бот может стереть (ТОЛЬКО business-чаты)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages_history (
                chat_id INTEGER,
                message_id INTEGER,
                business_connection_id TEXT,
                created_at TEXT,
                PRIMARY KEY (chat_id, message_id)
            )
        """)
        _ensure_column(conn, "messages_history", "created_at", "created_at TEXT")
        # Состояние чата. Ключ: chat_id для business-чата, -chat_id для личной переписки с ботом
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_state (
                state_key INTEGER PRIMARY KEY,
                mode TEXT DEFAULT 'menu',
                is_welcomed INTEGER DEFAULT 0,
                biz_id TEXT,
                card_id INTEGER DEFAULT 0,
                card_kb TEXT,
                card_text TEXT,
                card_at TEXT,
                anchor_id INTEGER DEFAULT 0,
                last_activity TEXT
            )
        """)


def db_save_message(chat_id: int, msg_id: int, biz_id: Optional[str]):
    """Запоминает сообщение business-чата, чтобы потом его можно было стереть."""
    try:
        now = datetime.now().isoformat()
        with db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO messages_history "
                "(chat_id, message_id, business_connection_id, created_at) VALUES (?, ?, ?, ?)",
                (chat_id, msg_id, biz_id, now)
            )
            conn.execute("""
                INSERT INTO chat_state (state_key, biz_id, last_activity)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    biz_id = COALESCE(excluded.biz_id, chat_state.biz_id),
                    last_activity = excluded.last_activity
            """, (chat_id, biz_id, now))
    except Exception as e:
        logger.error(f"db_save_message: {e}")


def db_take_history(chat_id: int) -> list:
    """Забирает (и удаляет из БД) список запомненных сообщений чата."""
    try:
        with db() as conn:
            rows = conn.execute(
                "SELECT message_id, business_connection_id FROM messages_history WHERE chat_id = ?",
                (chat_id,)
            ).fetchall()
            conn.execute("DELETE FROM messages_history WHERE chat_id = ?", (chat_id,))
            return rows
    except Exception as e:
        logger.error(f"db_take_history: {e}")
        return []


def db_delete_history_ids(chat_id: int, ids: list):
    if not ids:
        return
    try:
        with db() as conn:
            conn.executemany(
                "DELETE FROM messages_history WHERE chat_id = ? AND message_id = ?",
                [(chat_id, i) for i in ids]
            )
    except Exception as e:
        logger.error(f"db_delete_history_ids: {e}")


def db_set_state(key: int, mode: Optional[str] = None, welcomed: Optional[int] = None,
                 biz_id: Optional[str] = None, anchor_id: Optional[int] = None, touch: bool = True):
    try:
        with db() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO chat_state (state_key, last_activity) VALUES (?, ?)",
                (key, now)
            )
            updates, params = [], []
            if mode is not None:
                updates.append("mode = ?")
                params.append(mode)
            if welcomed is not None:
                updates.append("is_welcomed = ?")
                params.append(welcomed)
            if biz_id is not None:
                updates.append("biz_id = ?")
                params.append(biz_id)
            if anchor_id is not None:
                updates.append("anchor_id = ?")
                params.append(anchor_id)
            if touch:
                updates.append("last_activity = ?")
                params.append(now)
            if updates:
                params.append(key)
                conn.execute(f"UPDATE chat_state SET {', '.join(updates)} WHERE state_key = ?", params)
    except Exception as e:
        logger.error(f"db_set_state: {e}")


def db_set_card(key: int, card_id: int, kind: Optional[str], text: Optional[str]):
    """Запоминает текущую карточку (то, что клиент видит с кнопками)."""
    try:
        with db() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO chat_state (state_key, last_activity) VALUES (?, ?)",
                (key, now)
            )
            conn.execute(
                "UPDATE chat_state SET card_id = ?, card_kb = ?, card_text = ?, card_at = ?, "
                "last_activity = ? WHERE state_key = ?",
                (card_id, kind, text, now, now, key)
            )
    except Exception as e:
        logger.error(f"db_set_card: {e}")


def db_clear_card(key: int):
    try:
        with db() as conn:
            conn.execute(
                "UPDATE chat_state SET card_id = 0, card_kb = NULL, card_text = NULL, card_at = NULL "
                "WHERE state_key = ?", (key,)
            )
    except Exception as e:
        logger.error(f"db_clear_card: {e}")


def _default_state() -> dict:
    return {"mode": MODE_MENU, "welcomed": False, "biz_id": None, "card_id": 0,
            "card_kb": None, "card_text": None, "card_at": None, "anchor_id": 0}


def db_get_state(key: int) -> dict:
    try:
        with db() as conn:
            row = conn.execute(
                "SELECT mode, is_welcomed, biz_id, card_id, card_kb, card_text, card_at, anchor_id "
                "FROM chat_state WHERE state_key = ?", (key,)
            ).fetchone()
        if not row:
            return _default_state()
        card_at = None
        if row[6]:
            try:
                card_at = datetime.fromisoformat(row[6])
            except ValueError:
                card_at = None
        return {
            "mode": row[0] or MODE_MENU,
            "welcomed": bool(row[1]),
            "biz_id": row[2],
            "card_id": row[3] or 0,
            "card_kb": row[4],
            "card_text": row[5],
            "card_at": card_at,
            "anchor_id": row[7] or 0,
        }
    except Exception as e:
        logger.error(f"db_get_state: {e}")
        return _default_state()


def db_mark_welcomed_atomic(key: int) -> bool:
    """True, если именно этот вызов пометил чат как welcomed (защита от двойного приветствия)."""
    try:
        with db() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "INSERT OR IGNORE INTO chat_state (state_key, last_activity) VALUES (?, ?)",
                (key, now)
            )
            cur = conn.execute(
                "UPDATE chat_state SET is_welcomed = 1, last_activity = ? "
                "WHERE state_key = ? AND is_welcomed = 0",
                (now, key)
            )
            return cur.rowcount > 0
    except Exception as e:
        logger.error(f"db_mark_welcomed_atomic: {e}")
        return False


def db_get_stale(cutoff_iso: str) -> list:
    """Чаты, неактивные с cutoff, в которых есть что очищать."""
    try:
        with db() as conn:
            return conn.execute("""
                SELECT state_key, biz_id FROM chat_state
                WHERE last_activity IS NOT NULL AND last_activity < ?
                  AND (mode != 'menu' OR is_welcomed = 1
                       OR (state_key > 0 AND EXISTS
                           (SELECT 1 FROM messages_history h WHERE h.chat_id = chat_state.state_key)))
            """, (cutoff_iso,)).fetchall()
    except Exception as e:
        logger.error(f"db_get_stale: {e}")
        return []


def db_purge_old_states(cutoff_iso: str):
    """Удаляет давно неактивные пустые записи, чтобы БД не разрастается."""
    try:
        with db() as conn:
            conn.execute("""
                DELETE FROM chat_state
                WHERE last_activity IS NOT NULL AND last_activity < ?
                  AND mode = 'menu' AND is_welcomed = 0
                  AND NOT EXISTS (SELECT 1 FROM messages_history h WHERE h.chat_id = chat_state.state_key)
            """, (cutoff_iso,))
    except Exception as e:
        logger.error(f"db_purge_old_states: {e}")


init_db()

# =========================================================
# КОНТЕКСТ ЧАТА И БЛОКИРОВКИ
# =========================================================
@dataclass
class Ctx:
    chat_id: int
    is_business: bool
    biz_id: Optional[str] = None

    @property
    def key(self) -> int:
        # business-чат и личная переписка с ботом — РАЗНЫЕ состояния
        return self.chat_id if self.is_business else -self.chat_id

    @property
    def ch(self) -> str:
        return "b" if self.is_business else "d"


_chat_locks: dict = {}


def chat_lock(key: int) -> asyncio.Lock:
    lock = _chat_locks.get(key)
    if lock is None:
        lock = _chat_locks[key] = asyncio.Lock()
    return lock


# =========================================================
# КЛАВИАТУРЫ (callback_data = "b:действие" для business, "d:действие" для лички бота)
# =========================================================
def kb(kind: Optional[str], ch: str) -> Optional[InlineKeyboardMarkup]:
    if kind is None:
        return None

    def b(text: str, action: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=text, callback_data=f"{ch}:{action}")

    home = [b("🏠 Головне меню", "continue_flow")]
    if kind == "start":
        rows = [
            [b("💼    Стосовно співпраці та розробки    💼", "start_work")],
            [b("💬    Написати особисте повідомлення    💬", "start_personal")],
        ]
    elif kind == "topics":
        rows = [
            [b("🤖   Бот під замовлення [🔥 Популярне]   🤖", "topic_bot")],
            [b("📊   Сервер FX Funded [🟢 Онлайн]   📊", "topic_fx")],
            [b("💬   Прямий зв'язок [⚡️ Швидка відповідь]   💬", "topic_direct")],
            [b("📞   Зв'язок з менеджером [⏳ Очікування]   📞", "topic_manager")],
            [b("⬅️   Назад   ⬅️", "back_to_welcome")],
            [b("❌   Завершити діалог   ❌", "end_chat")],
        ]
    elif kind == "fx_menu":
        rows = [
            [b("⚡️ Цікавить доступ до сервера", "fx_request")],
            [b("🗝 Прямий вхід", "fx_direct_login")],
            home,
        ]
    elif kind == "fx_auth":
        rows = [[b("⬅️ Назад", "topic_fx")], home]
    elif kind == "fx_retry":
        rows = [
            [b("🔄 Спробувати знову", "fx_direct_login")],
            [b("📞 Зв'язок з менеджером", "topic_manager")],
            home,
        ]
    elif kind == "discord":
        # Telegram не дозволяє кнопки типу web_app у business-повідомленнях —
        # там використовуємо звичайну url-кнопку; у приватному чаті з ботом (не бізнес) — повноцінний web_app.
        # ВАЖНО: обе кнопки ведут на GitHub Pages (MINIAPP_URL), а не на Render.
        if ch == "b":
            miniapp_btn = InlineKeyboardButton(text="📖 Беседа", url=MINIAPP_URL)
        else:
            miniapp_btn = InlineKeyboardButton(text="📖 Беседа", web_app=WebAppInfo(url=MINIAPP_URL))
        rows = [
            [InlineKeyboardButton(text="👾 Увійти в Discord", url=DISCORD_LINK)],
            [miniapp_btn],
            home
        ]
    else:  # "back"
        rows = [home]
    return InlineKeyboardMarkup(inline_keyboard=rows)


# =========================================================
# ЗАЩИТА ОТ СОБСТВЕННЫХ УДАЛЕНИЙ (для deleted_business_messages)
# =========================================================
# chat_id -> {message_id: время}. Метка ставится ДО удаления. Если потом прилетает
# событие deleted_business_messages с этими ID — это мы сами чистили, а не клиент.
_self_deleted: dict = {}
SELF_DELETE_TTL_SECONDS = 600


def _mark_self_deleted(chat_id: int, ids: list):
    now = time.monotonic()
    bucket = _self_deleted.setdefault(chat_id, {})
    for mid in ids:
        bucket[mid] = now


def _unmark_self_deleted(chat_id: int, ids: list):
    bucket = _self_deleted.get(chat_id)
    if not bucket:
        return
    for mid in ids:
        bucket.pop(mid, None)
    if not bucket:
        _self_deleted.pop(chat_id, None)


def _pop_self_deleted(chat_id: int, ids: set) -> set:
    bucket = _self_deleted.get(chat_id)
    if not bucket:
        return set()
    matched = {mid for mid in ids if mid in bucket}
    for mid in matched:
        bucket.pop(mid, None)
    if not bucket:
        _self_deleted.pop(chat_id, None)
    return matched


def _prune_self_deleted():
    now = time.monotonic()
    for chat_id in list(_self_deleted.keys()):
        bucket = _self_deleted[chat_id]
        for mid in list(bucket.keys()):
            if now - bucket[mid] > SELF_DELETE_TTL_SECONDS:
                bucket.pop(mid, None)
        if not bucket:
            _self_deleted.pop(chat_id, None)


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


def track(ctx: Ctx, message_id: int):
    """Запоминаем сообщение ТОЛЬКО в business-чате. В личке бота ничего не запоминаем
    (там бот никогда ничего не стирает) — просто отмечаем активность."""
    if ctx.is_business:
        db_save_message(ctx.chat_id, message_id, ctx.biz_id)
    else:
        db_set_state(ctx.key)


async def safe_send_and_save(ctx: Ctx, text: str, reply_markup=None):
    try:
        sent = await bot.send_message(
            chat_id=ctx.chat_id,
            text=text,
            reply_markup=reply_markup,
            business_connection_id=ctx.biz_id,
            parse_mode="HTML"
        )
        if sent:
            if ctx.is_business:
                db_save_message(ctx.chat_id, sent.message_id, ctx.biz_id)
                db_set_state(ctx.key, anchor_id=sent.message_id, touch=False)
            else:
                db_set_state(ctx.key)
        return sent
    except Exception as e:
        logger.error(f"safe_send_and_save chat={ctx.chat_id}: {type(e).__name__}: {e}")
        return None


async def send_card(ctx: Ctx, text: str, kind: str):
    """Отправляет карточку с кнопками и запоминает её как текущую."""
    sent = await safe_send_and_save(ctx, text, kb(kind, ctx.ch))
    if sent:
        db_set_card(ctx.key, sent.message_id, kind, text)
    return sent


async def _delete_ids(chat_id: int, ids: list, biz_id: Optional[str]) -> int:
    """
    Удаляет сообщения пачками по 100.
    Business-чат -> deleteBusinessMessages (у deleteMessage НЕТ business_connection_id!)
    Обычный чат  -> deleteMessages.
    Метка «удалил сам» ставится ДО удаления. Если пачка не прошла — пробуем по одному.
    """
    ids = list(dict.fromkeys(ids))
    if not ids:
        return 0
    if biz_id:
        _mark_self_deleted(chat_id, ids)

    deleted = 0
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        try:
            if biz_id:
                await bot.delete_business_messages(business_connection_id=biz_id, message_ids=batch)
            else:
                await bot.delete_messages(chat_id=chat_id, message_ids=batch)
            deleted += len(batch)
            continue
        except Exception as e:
            logger.warning(f"Пачка не удалилась (chat={chat_id}, biz={biz_id}): "
                           f"{type(e).__name__}: {e}. Пробую по одному.")

        for mid in batch:
            try:
                if biz_id:
                    await bot.delete_business_messages(business_connection_id=biz_id, message_ids=[mid])
                else:
                    await bot.delete_message(chat_id=chat_id, message_id=mid)
                deleted += 1
            except Exception as e:
                logger.error(f"❌ НЕ удалено chat={chat_id}, msg={mid}, biz={biz_id}: {type(e).__name__}: {e}")
                if biz_id:
                    _unmark_self_deleted(chat_id, [mid])
            await asyncio.sleep(0.05)
    return deleted


async def delete_or_track(ctx: Ctx, message_id: int):
    """Удаляем сразу; если не вышло — запоминаем (business), чтобы стереть при очистке."""
    if await _delete_ids(ctx.chat_id, [message_id], ctx.biz_id):
        logger.info(f"✅ Удалено: chat={ctx.chat_id}, msg={message_id}, biz={ctx.biz_id}")
    elif ctx.is_business:
        db_save_message(ctx.chat_id, message_id, ctx.biz_id)


def take_history(ctx: Ctx, extra_ids=()) -> list:
    """
    Забирает список сообщений для стирания (ДО отправки нового — чтобы новое не попало в список).
    Только business-чат: в личке бота ничего не стираем.
    extra_ids — сообщения, которые надо стереть в любом случае (например, нажатая карточка),
    даже если база их не помнит (после перезапуска Render).
    """
    if not ctx.is_business:
        return []
    rows = list(db_take_history(ctx.chat_id))
    known = {m for m, _ in rows}
    for mid in extra_ids:
        if mid and mid not in known:
            rows.append((mid, None))
    return rows


async def delete_rows(ctx: Ctx, rows: list):
    if not rows:
        return
    default_biz = ctx.biz_id or db_get_state(ctx.key)["biz_id"]
    groups: dict = {}
    for m_id, b_id in rows:
        groups.setdefault(b_id or default_biz, []).append(m_id)
    total = 0
    for target_biz, ids in groups.items():
        if not target_biz:
            logger.error(f"Нет business_connection_id для очистки чата {ctx.chat_id}")
            continue
        total += await _delete_ids(ctx.chat_id, sorted(ids), target_biz)
    logger.info(f"🧹 Очистка чата {ctx.chat_id}: удалено {total} из {len(rows)}")


async def send_welcome_card(ctx: Ctx, delete_old_card: bool = True):
    """Стартовая карточка. Ставит welcomed=1 (чтобы не было второй карточки).
    Старая карточка (если была) удаляется ПОСЛЕ отправки новой."""
    old_card = db_get_state(ctx.key)["card_id"] if delete_old_card else 0
    db_set_state(ctx.key, welcomed=1)
    sent = await send_card(ctx, WELCOME_TEXT, "start")
    if sent and old_card and ctx.is_business:
        await _delete_ids(ctx.chat_id, [old_card], ctx.biz_id)
        db_delete_history_ids(ctx.chat_id, [old_card])
    return sent


async def full_reset(ctx: Ctx, trigger_message_id: Optional[int] = None, extra_ids=()):
    """Полный сброс: свежее приветствие СНАЧАЛА, потом стирание старого (чат не бывает пустым).
    В личке бота ничего не стирается — просто новая карточка."""
    db_set_state(ctx.key, mode=MODE_MENU, welcomed=0, anchor_id=0)
    db_clear_card(ctx.key)
    if trigger_message_id and ctx.is_business:
        db_save_message(ctx.chat_id, trigger_message_id, ctx.biz_id)
    rows = take_history(ctx, extra_ids)
    await send_welcome_card(ctx, delete_old_card=False)
    await delete_rows(ctx, rows)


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
# ПРОВЕРКА КАРТОЧКИ (страховка, если Telegram не прислал событие удаления)
# =========================================================
_last_probe: dict = {}
_GONE_MARKERS = ("message to edit not found", "message_id_invalid", "message not found")


async def card_exists(ctx: Ctx, st: dict) -> Optional[bool]:
    """True — карточка на месте, False — её нет, None — не удалось проверить."""
    now = time.monotonic()
    if now - _last_probe.get(ctx.key, 0) < PROBE_MIN_INTERVAL_SECONDS:
        return None
    _last_probe[ctx.key] = now
    try:
        await bot.edit_message_reply_markup(
            chat_id=ctx.chat_id,
            message_id=st["card_id"],
            business_connection_id=ctx.biz_id,
            reply_markup=kb(st["card_kb"] or "start", ctx.ch),
        )
        return True
    except Exception as e:
        err = str(e).lower()
        if "not modified" in err:
            return True
        if any(marker in err for marker in _GONE_MARKERS):
            return False
        logger.warning(f"Проверка карточки chat={ctx.chat_id}: {type(e).__name__}: {e}")
        return None


def card_is_stale(st: dict) -> bool:
    if not st["card_at"]:
        return True
    return datetime.now() - st["card_at"] > timedelta(minutes=CARD_REFRESH_MINUTES)


async def handle_stray(ctx: Ctx, message: types.Message, st: dict):
    """Лишнее сообщение клиента в обычном режиме (business): удаляем.
    Если карточки нет или она «протухла» — СНАЧАЛА показываем свежую, потом стираем."""
    old_card = st["card_id"]
    action = None
    if not old_card:
        action = "new"
    else:
        exists = await card_exists(ctx, st)
        if exists is False:
            action = "new"
            logger.info(f"Карточка пропала (chat={ctx.chat_id}) — показываю приветствие заново")
        elif card_is_stale(st):
            action = "refresh"

    to_delete = [message.message_id]
    if action == "new":
        db_clear_card(ctx.key)
        db_set_state(ctx.key, welcomed=1)
        await send_card(ctx, WELCOME_TEXT, "start")
    elif action == "refresh":
        sent = await send_card(ctx, st["card_text"] or WELCOME_TEXT, st["card_kb"] or "start")
        if sent:
            to_delete.append(old_card)
            db_delete_history_ids(ctx.chat_id, [old_card])

    if await _delete_ids(ctx.chat_id, to_delete, ctx.biz_id):
        logger.info(f"✅ Удалено лишнее: chat={ctx.chat_id}, ids={to_delete}")
    else:
        db_save_message(ctx.chat_id, message.message_id, ctx.biz_id)


# =========================================================
# ОБРАБОТКА СООБЩЕНИЙ (business-чат и личка бота)
# =========================================================
async def handle_owner_message(message: types.Message, ctx: Ctx, st: dict, lower: str):
    # Выключение менеджера: свежее приветствие, затем стираем чат
    if lower in OWNER_STOP_COMMANDS:
        await full_reset(ctx, trigger_message_id=message.message_id)
        return

    # Подключение менеджера (первое сообщение владельца в обычном режиме)
    if st["mode"] in (MODE_MENU, MODE_PASSWORD):
        db_set_state(ctx.key, mode=MODE_MANAGER)
        if DELETE_OWNER_FIRST_MESSAGE:
            await delete_or_track(ctx, message.message_id)
        else:
            track(ctx, message.message_id)
        await safe_send_and_save(ctx, "🟢 <b>Менеджер підключився до діалогу та на зв'язку!</b>", None)
        return

    # Менеджер уже в диалоге / ответ клиенту в «Особисте» или «Бот під замовлення» —
    # не трогаем, но запоминаем, чтобы очистка стёрла и сообщения владельца
    track(ctx, message.message_id)


async def handle_password(message: types.Message, ctx: Ctx, text: str):
    # Пароль стираем сразу (и в business, и в личке бота)
    await delete_or_track(ctx, message.message_id)
    # Запоминаем текущую карточку (запрос пароля / предыдущая ошибка), чтобы убрать её после ответа
    old_card = db_get_state(ctx.key)["card_id"]
    entered_hash = hashlib.sha256(text.encode()).hexdigest()
    if hmac.compare_digest(entered_hash, ACCESS_KEY_HASH):
        db_set_state(ctx.key, mode=MODE_MENU)
        sent = await send_card(ctx, "🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:", "discord")
    else:
        # режим остаётся — попытки бесконечные
        sent = await send_card(ctx, "❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:", "fx_retry")
    # Новая карточка уже отправлена — теперь убираем старую (запрос пароля / прошлую ошибку)
    if sent and old_card and ctx.is_business:
        await _delete_ids(ctx.chat_id, [old_card], ctx.biz_id)
        db_delete_history_ids(ctx.chat_id, [old_card])


async def leave_personal(ctx: Ctx, trigger_message_id: int):
    """Команда «1» в режиме «Особисте»."""
    if ctx.is_business:
        await full_reset(ctx, trigger_message_id=trigger_message_id)
    else:
        # В личке бота ничего не стираем — просто возвращаем меню
        db_set_state(ctx.key, mode=MODE_MENU)
        await send_welcome_card(ctx, delete_old_card=False)


async def handle_client_message(message: types.Message, ctx: Ctx, st: dict, text: str, lower: str):
    mode = st["mode"]

    # /start в личке бота — свежая карточка (ничего не удаляем)
    if not ctx.is_business and lower.startswith("/start"):
        db_set_state(ctx.key, mode=MODE_MENU)
        await send_welcome_card(ctx, delete_old_card=False)
        return

    # Ввод пароля FX — приоритетнее всего
    if mode == MODE_PASSWORD:
        await handle_password(message, ctx, text)
        return

    # «Написати особисте повідомлення»: «1» работает ТОЛЬКО здесь
    if mode == MODE_PERSONAL:
        if text == "1":
            await leave_personal(ctx, message.message_id)
        else:
            track(ctx, message.message_id)
            await forward_to_owner(message)
        return

    # «Бот під замовлення»: «1» — обычный текст заявки
    if mode == MODE_ORDER:
        track(ctx, message.message_id)
        await forward_to_owner(message)
        return

    # Менеджер подключён — диалог свободный, ничего не удаляем
    if mode == MODE_MANAGER and ctx.is_business:
        track(ctx, message.message_id)
        return

    # Обычный режим: первое сообщение -> приветствие (атомарно)
    if db_mark_welcomed_atomic(ctx.key):
        track(ctx, message.message_id)
        await send_welcome_card(ctx)
        return

    # В личке бота лишний текст НЕ удаляем
    if not ctx.is_business:
        return

    await handle_stray(ctx, message, st)


async def handle_message(message: types.Message, is_business: bool):
    # Сообщения, которые бот сам отправил от имени бизнес-аккаунта, обрабатывать нельзя
    if getattr(message, "sender_business_bot", None):
        return

    chat_id = message.chat.id
    biz_id = getattr(message, "business_connection_id", None) if is_business else None
    ctx = Ctx(chat_id, is_business, biz_id)
    text = (message.text or "").strip()
    lower = text.lower()
    is_owner = bool(is_business and message.from_user and message.from_user.id == MY_CHAT_ID)

    async with chat_lock(ctx.key):
        try:
            if biz_id:
                db_set_state(ctx.key, biz_id=biz_id, touch=False)
            st = db_get_state(ctx.key)
            logger.info(
                f"📥 {'BUSINESS' if is_business else 'PRIVATE'}: chat={chat_id}, biz={biz_id}, "
                f"from={message.from_user.id if message.from_user else None}, owner={is_owner}, "
                f"mode={st['mode']}, welcomed={st['welcomed']}, text={text[:60]!r}"
            )
            if is_owner:
                await handle_owner_message(message, ctx, st, lower)
            else:
                await handle_client_message(message, ctx, st, text, lower)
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
    """Клиент (или ты) удалил сообщения в business-чате. Если пропала карточка/последнее
    сообщение бота — чат считаем «новым»: сбрасываем состояние, и следующее сообщение
    клиента снова вызовет приветствие. Свои же удаления игнорируем."""
    chat_id = deletion.chat.id
    ids = set(deletion.message_ids or [])
    if not ids:
        return
    async with chat_lock(chat_id):
        try:
            ids -= _pop_self_deleted(chat_id, ids)
            if not ids:
                return
            st = db_get_state(chat_id)
            anchors = {st["card_id"], st["anchor_id"]} - {0}
            if anchors & ids:
                logger.info(f"🗑️ Переписка удалена (chat={chat_id}) — сбрасываю состояние, ids={sorted(ids)[:10]}")
                db_set_state(chat_id, mode=MODE_MENU, welcomed=0, anchor_id=0, touch=False)
                db_clear_card(chat_id)
                db_take_history(chat_id)   # забываем список — всё уже стёрто
            else:
                db_delete_history_ids(chat_id, list(ids))
        except Exception:
            logger.exception("on_deleted_business_messages")


# =========================================================
# ОБРАБОТЧИКИ КНОПОК
# =========================================================
async def answer_cb(cb: types.CallbackQuery, text: Optional[str] = None):
    try:
        await cb.answer(text) if text else await cb.answer()
    except Exception:
        pass


def leave_input_modes(ctx: Ctx):
    st = db_get_state(ctx.key)
    db_set_state(ctx.key, mode=MODE_MENU if st["mode"] in INPUT_MODES else None)


async def edit_card(ctx: Ctx, cb: types.CallbackQuery, text: str, kind: Optional[str]):
    """Редактирует нажатую карточку; при неудаче — СНАЧАЛА новая, потом убираем старую."""
    msg = cb.message
    if not msg:
        return
    try:
        await bot.edit_message_text(
            text=text,
            chat_id=ctx.chat_id,
            message_id=msg.message_id,
            business_connection_id=ctx.biz_id,
            reply_markup=kb(kind, ctx.ch),
            parse_mode="HTML"
        )
    except Exception as e:
        if "not modified" not in str(e).lower():
            logger.error(f"Ошибка редактирования chat={ctx.chat_id}: {type(e).__name__}: {e}")
            sent = await (send_card(ctx, text, kind) if kind else safe_send_and_save(ctx, text, None))
            if sent:
                await _delete_ids(ctx.chat_id, [msg.message_id], ctx.biz_id)
            return
    if kind:
        db_set_card(ctx.key, msg.message_id, kind, text)
    if ctx.is_business:
        db_save_message(ctx.chat_id, msg.message_id, ctx.biz_id)


async def act_start_work(cb, ctx):
    leave_input_modes(ctx)
    await edit_card(ctx, cb, MAIN_MENU_TEXT, "topics")


async def act_start_personal(cb, ctx):
    safe_name, username = format_user_info(cb.from_user)
    await notify_owner(
        f"🔔 <b>КОРИСТУВАЧ ВІДКРИВ ОСОБИСТИЙ ЧАТ</b>\n\n"
        f"👤 <b>Від:</b> {safe_name} ({escape(username)})\n"
        f"ℹ️ <i>Користувач відкрив особисті повідомлення, але ще нічого не написав.</i>"
    )
    db_set_state(ctx.key, mode=MODE_PERSONAL, welcomed=1)
    db_clear_card(ctx.key)
    if ctx.is_business:
        # СНАЧАЛА новое сообщение, ПОТОМ стираем всё старое (чат не бывает пустым)
        rows = take_history(ctx, extra_ids=[cb.message.message_id])
        await safe_send_and_save(ctx, PERSONAL_CHAT_TEXT, None)
        await delete_rows(ctx, rows)
    else:
        # В личке бота ничего не стираем — карточка превращается в «особистий чат»
        await edit_card(ctx, cb, PERSONAL_CHAT_TEXT, None)


async def act_back_to_welcome(cb, ctx):
    leave_input_modes(ctx)      # is_welcomed НЕ сбрасываем
    await edit_card(ctx, cb, WELCOME_TEXT, "start")


async def act_continue(cb, ctx):
    st = db_get_state(ctx.key)
    if st["mode"] == MODE_ORDER and ctx.is_business:
        # Выход из «Бот під замовлення»: свежее главное меню СНАЧАЛА, потом стираем чат
        db_set_state(ctx.key, mode=MODE_MENU)
        db_clear_card(ctx.key)
        rows = take_history(ctx, extra_ids=[cb.message.message_id])
        await send_card(ctx, MAIN_MENU_TEXT, "topics")
        await delete_rows(ctx, rows)
        return
    leave_input_modes(ctx)
    await edit_card(ctx, cb, MAIN_MENU_TEXT, "topics")


async def act_bot(cb, ctx):
    db_set_state(ctx.key, mode=MODE_ORDER)
    await edit_card(ctx, cb, "Супер! 🎯 Напишіть ваше запитання щодо розробки бота нижче:", "back")


async def act_fx(cb, ctx):
    leave_input_modes(ctx)
    await edit_card(ctx, cb, "📊 Закрита інфраструктура FX Funded.\nОберіть дію:", "fx_menu")


async def act_fx_request(cb, ctx):
    leave_input_modes(ctx)
    safe_name, username = format_user_info(cb.from_user)
    await notify_owner(f"🚨 <b>Заявка на сервер FX!</b>\nВід: {escape(username)} ({safe_name})")
    await edit_card(ctx, cb, "✅ Заявку подано! Очікуйте на відповідь менеджера.", "back")


async def act_fx_direct_login(cb, ctx):
    db_set_state(ctx.key, mode=MODE_PASSWORD)
    await edit_card(
        ctx, cb,
        "🔒 <b>АВТОРИЗАЦІЯ ДОСТУПУ</b>\nВведіть секретний пароль для доступу до системи:",
        "fx_auth"
    )


async def act_direct_chat(cb, ctx):
    leave_input_modes(ctx)
    safe_name, username = format_user_info(cb.from_user)
    await notify_owner(
        f"🚨 <b>Виклик у чат!</b>\nКористувач: {escape(username)} ({safe_name}) кличе на зв'язок!"
    )
    await edit_card(ctx, cb, "Чудово! Сигнал відправлено. Очікуйте на зв'язок! ✍️", "back")


async def act_manager(cb, ctx):
    leave_input_modes(ctx)
    await edit_card(ctx, cb, f"Номер менеджера: {MY_PHONE_NUMBER}\nЧекаємо на дзвінок! 📞", "back")


async def act_end_chat(cb, ctx):
    db_set_state(ctx.key, mode=MODE_MENU, welcomed=0)
    await edit_card(ctx, cb, "Чат завершено. Якщо знадобиться допомога — просто напишіть! 👋", "back")


CALLBACK_ACTIONS = {
    "start_work": act_start_work,
    "start_personal": act_start_personal,
    "back_to_welcome": act_back_to_welcome,
    "continue_flow": act_continue,
    "topic_bot": act_bot,
    "topic_fx": act_fx,
    "fx_request": act_fx_request,
    "fx_direct_login": act_fx_direct_login,
    "topic_direct": act_direct_chat,
    "topic_manager": act_manager,
    "end_chat": act_end_chat,
}


@dp.callback_query()
async def on_callback(cb: types.CallbackQuery):
    data = cb.data or ""
    channel = None
    if len(data) > 2 and data[1] == ":" and data[0] in "bd":
        channel, action = data[0], data[2:]
    else:
        action = data   # карточка от старой версии без префикса

    handler = CALLBACK_ACTIONS.get(action)
    msg = cb.message
    if handler is None or msg is None:
        await answer_cb(cb)
        return

    chat_id = msg.chat.id
    msg_biz = getattr(msg, "business_connection_id", None)
    if channel == "b" or (channel is None and msg_biz):
        is_business = True
        biz_id = msg_biz or db_get_state(chat_id)["biz_id"]
        if not biz_id:
            await answer_cb(cb, "Напишіть, будь ласка, будь-яке повідомлення ще раз.")
            return
    else:
        is_business = False
        biz_id = None

    ctx = Ctx(chat_id, is_business, biz_id)
    await answer_cb(cb)
    async with chat_lock(ctx.key):
        try:
            logger.info(f"🔘 CALLBACK: chat={chat_id}, channel={ctx.ch}, action={action}")
            await handler(cb, ctx)
        except Exception:
            logger.exception(f"callback {action}")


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
# ФОНОВЫЕ ЗАДАЧИ
# =========================================================
async def run_cleanup_once():
    """Авто-очистка: чаты без активности AUTO_CLEANUP_HOURS+ часов сбрасываются.
    Стираются сообщения ТОЛЬКО в business-чатах; личка бота никогда не чистится."""
    cutoff = (datetime.now() - timedelta(hours=AUTO_CLEANUP_HOURS)).isoformat()
    for key, biz_id in db_get_stale(cutoff):
        logger.info(f"Авто-очистка (key={key})")
        db_set_state(key, mode=MODE_MENU, welcomed=0, anchor_id=0, touch=False)
        db_clear_card(key)
        if key > 0:
            ctx = Ctx(key, True, biz_id)
            async with chat_lock(key):
                await delete_rows(ctx, take_history(ctx))
    db_purge_old_states((datetime.now() - timedelta(days=30)).isoformat())
    _prune_self_deleted()


async def auto_cleanup_task():
    while True:
        try:
            await asyncio.sleep(CLEANUP_CHECK_SECONDS)
            await run_cleanup_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("auto_cleanup_task")


async def keep_alive_task():
    """Самопинг публичного адреса — бесплатный Render не засыпает (и не стирает базу)."""
    url = SELF_URL.rstrip("/") + "/health"
    while True:
        try:
            await asyncio.sleep(KEEP_ALIVE_SECONDS)
            async with ClientSession(timeout=ClientTimeout(total=20)) as session:
                async with session.get(url) as resp:
                    logger.debug(f"keep-alive {url} -> {resp.status}")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"keep-alive: {type(e).__name__}: {e}")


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
    data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    if os.path.isdir(data_dir):
        app.router.add_static("/data", data_dir)
    assets_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    if os.path.isdir(assets_dir):
        app.router.add_static("/assets", assets_dir)
    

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
            logger.info(f"Запуск polling для @{me.username}... (БД: {DB_PATH})")
            await dp.start_polling(
                bot,
                allowed_updates=dp.resolve_used_update_types(),
                handle_signals=False
            )
            break
        except TelegramUnauthorizedError:
            logger.critical("Неверный токен — Telegram отклонил авторизацию. Останавливаюсь.")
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
    tasks = [
        asyncio.create_task(auto_cleanup_task()),
        asyncio.create_task(keep_alive_task()),
    ]
    try:
        await start_bot_polling()
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем")
