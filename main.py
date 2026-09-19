import os
import asyncio
import logging
import sqlite3
import hashlib
import hmac
from datetime import datetime, timedelta
from html import escape
from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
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
TOKEN = "8957978373:AAGFXyyFRN1JZZK49BHzFNJO0qf3kHzHark"
MY_CHAT_ID = 8980459481
MY_PHONE_NUMBER = "+380632873008"
DISCORD_LINK = "https://discord.gg/your_link_here"

# Пароль для FX-доступа (хранится как sha256-хэш)
ACCESS_KEY_HASH = hashlib.sha256("qwerty17".encode()).hexdigest()

DB_PATH = "bot_data.db"

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())


class AuthState(StatesGroup):
    waiting_for_key = State()


# =========================================================
# ТЕКСТЫ (вынесены, чтобы не дублировать)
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
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    with get_conn() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS messages_history (
                chat_id INTEGER,
                message_id INTEGER,
                business_connection_id TEXT,
                PRIMARY KEY (chat_id, message_id)
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS user_states (
                chat_id INTEGER PRIMARY KEY,
                is_personal INTEGER DEFAULT 0,
                is_welcomed INTEGER DEFAULT 0,
                is_manager_active INTEGER DEFAULT 0,
                biz_connection_id TEXT,
                last_activity TEXT
            )
        """)
        conn.commit()


init_db()


def db_save_message(chat_id: int, msg_id: int, biz_id: str = None):
    """Сохраняет сообщение и обновляет активность. INSERT OR REPLACE убирает дубли."""
    try:
        with get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO messages_history (chat_id, message_id, business_connection_id) VALUES (?, ?, ?)",
                (chat_id, msg_id, biz_id)
            )
            now_str = datetime.now().isoformat()
            cursor.execute("""
                INSERT INTO user_states (chat_id, biz_connection_id, last_activity)
                VALUES (?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    biz_connection_id = COALESCE(excluded.biz_connection_id, biz_connection_id),
                    last_activity = excluded.last_activity
            """, (chat_id, biz_id, now_str))
            conn.commit()
    except Exception as e:
        logger.error(f"db_save_message: {e}")


def db_get_and_clear_history(chat_id: int):
    try:
        with get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT message_id, business_connection_id FROM messages_history WHERE chat_id = ?", (chat_id,))
            rows = cursor.fetchall()
            cursor.execute("DELETE FROM messages_history WHERE chat_id = ?", (chat_id,))
            conn.commit()
            return rows
    except Exception as e:
        logger.error(f"db_get_and_clear_history: {e}")
        return []


def db_set_user_state(chat_id: int, is_personal: int = None, is_welcomed: int = None,
                      is_manager: int = None, biz_id: str = None):
    try:
        with get_conn() as conn:
            cursor = conn.cursor()
            now_str = datetime.now().isoformat()
            cursor.execute(
                "INSERT OR IGNORE INTO user_states (chat_id, last_activity) VALUES (?, ?)",
                (chat_id, now_str)
            )

            updates = []
            params = []
            if is_personal is not None:
                updates.append("is_personal = ?")
                params.append(is_personal)
            if is_welcomed is not None:
                updates.append("is_welcomed = ?")
                params.append(is_welcomed)
            if is_manager is not None:
                updates.append("is_manager_active = ?")
                params.append(is_manager)
            if biz_id is not None:
                updates.append("biz_connection_id = ?")
                params.append(biz_id)

            updates.append("last_activity = ?")
            params.append(now_str)
            params.append(chat_id)

            query = f"UPDATE user_states SET {', '.join(updates)} WHERE chat_id = ?"
            cursor.execute(query, params)
            conn.commit()
    except Exception as e:
        logger.error(f"db_set_user_state: {e}")


def db_get_user_state(chat_id: int):
    try:
        with get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT is_personal, is_welcomed, is_manager_active, biz_connection_id FROM user_states WHERE chat_id = ?",
                (chat_id,)
            )
            row = cursor.fetchone()
            if row:
                return {
                    "is_personal": bool(row[0]),
                    "is_welcomed": bool(row[1]),
                    "is_manager": bool(row[2]),
                    "biz_id": row[3]
                }
    except Exception as e:
        logger.error(f"db_get_user_state: {e}")
    return {"is_personal": False, "is_welcomed": False, "is_manager": False, "biz_id": None}


def db_mark_welcomed_atomic(chat_id: int) -> bool:
    """
    Атомарно помечает пользователя как welcomed.
    Возвращает True, если пометка установлена ИМЕННО ЭТИМ вызовом
    (т.е. приветствие нужно отправить).
    False — если уже было welcomed=1 (приветствие отправлять НЕ нужно).
    """
    try:
        with get_conn() as conn:
            cursor = conn.cursor()
            now_str = datetime.now().isoformat()
            cursor.execute(
                "INSERT OR IGNORE INTO user_states (chat_id, last_activity) VALUES (?, ?)",
                (chat_id, now_str)
            )
            cursor.execute(
                "UPDATE user_states SET is_welcomed = 1, last_activity = ? WHERE chat_id = ? AND is_welcomed = 0",
                (now_str, chat_id)
            )
            changed = cursor.rowcount
            conn.commit()
            return changed > 0
    except Exception as e:
        logger.error(f"db_mark_welcomed_atomic: {e}")
        return False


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


# =========================================================
# ВСПОМОГАТЕЛЬНЫЕ
# =========================================================
async def clear_all_chat_history(chat_id: int, biz_id: str = None):
    """Удаляет все сохранённые сообщения чата."""
    state = db_get_user_state(chat_id)
    default_biz_id = biz_id or state["biz_id"]

    history = db_get_and_clear_history(chat_id)
    for m_id, b_id in history:
        target_biz = b_id or default_biz_id
        try:
            if target_biz:
                await bot.delete_message(chat_id=chat_id, message_id=m_id, business_connection_id=target_biz)
            else:
                await bot.delete_message(chat_id=chat_id, message_id=m_id)
        except Exception:
            pass


async def safe_send_and_save(chat_id: int, text: str, reply_markup=None, biz_id: str = None):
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
        return sent
    except Exception as e:
        logger.error(f"safe_send_and_save: {e}")
        return None


async def safe_delete_message(chat_id: int, message_id: int, biz_id: str = None):
    try:
        if biz_id:
            await bot.delete_message(chat_id=chat_id, message_id=message_id, business_connection_id=biz_id)
        else:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass


async def safe_cb_answer_and_edit(cb: types.CallbackQuery, text: str, reply_markup=None):
    try:
        await cb.answer()
    except Exception:
        pass

    if not cb.message:
        return

    chat_id = cb.message.chat.id
    state_info = db_get_user_state(chat_id)
    biz_id = (
        getattr(cb, 'business_connection_id', None)
        or getattr(cb.message, 'business_connection_id', None)
        or state_info["biz_id"]
    )

    try:
        if biz_id:
            await bot.edit_message_text(
                text=text,
                chat_id=chat_id,
                message_id=cb.message.message_id,
                business_connection_id=biz_id,
                reply_markup=reply_markup,
                parse_mode="HTML"
            )
        else:
            await cb.message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
    except Exception as e:
        logger.error(f"Ошибка редактирования: {e}")
        await safe_send_and_save(chat_id, text, reply_markup, biz_id)


def format_user_info(user: types.User) -> tuple[str, str]:
    safe_name = escape(user.full_name) if user and user.full_name else "Без імені"
    username = f"@{user.username}" if user and user.username else f"ID: {user.id}"
    return safe_name, username


# =========================================================
# ОБРАБОТЧИК ПРИВАТНОГО ЧАТА (личка бота)
# =========================================================
async def send_welcome(message: types.Message, state: FSMContext):
    """Обычный приватный чат с ботом."""
    try:
        chat_id = message.chat.id
        clean_text = message.text.strip() if message.text else ""

        # Команда "1" — полный сброс
        if clean_text == "1":
            await state.clear()
            db_set_user_state(chat_id, is_personal=0, is_welcomed=0, is_manager=0)
            db_save_message(chat_id, message.message_id)
            await clear_all_chat_history(chat_id)
            await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard)
            return

        # Первое приветствие — атомарно
        first_time = db_mark_welcomed_atomic(chat_id)
        if first_time:
            await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard)
            return

        # Всё остальное в личке бота — удаляем
        db_save_message(chat_id, message.message_id)
        await safe_delete_message(chat_id, message.message_id)
    except Exception as e:
        logger.error(f"send_welcome: {e}")


# =========================================================
# ОБРАБОТЧИК BUSINESS-ЧАТА
# =========================================================
async def handle_business_message(message: types.Message, state: FSMContext):
    """Чат Telegram Business."""
    biz_id = getattr(message, 'business_connection_id', None)
    chat_id = message.chat.id

    if biz_id:
        db_set_user_state(chat_id, biz_id=biz_id)

    user_state = db_get_user_state(chat_id)
    clean_text = message.text.strip() if message.text else ""
    clean_text_lower = clean_text.lower()

    # Владелец — строго по from_user.id
    is_owner = bool(message.from_user and message.from_user.id == MY_CHAT_ID)

    try:
        # -----------------------------------------------------
        # 1. КОМАНДА "1" — ПОЛНЫЙ СБРОС (только от клиента)
        # -----------------------------------------------------
        if not is_owner and clean_text == "1":
            await state.clear()
            db_set_user_state(chat_id, is_personal=0, is_welcomed=0, is_manager=0)
            db_save_message(chat_id, message.message_id, biz_id)
            await clear_all_chat_history(chat_id, biz_id)
            await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard, biz_id)
            return

        # -----------------------------------------------------
        # 2. ЛИЧНЫЙ ЧАТ (клиент) — пересылаем владельцу
        # -----------------------------------------------------
        if not is_owner and user_state["is_personal"]:
            db_save_message(chat_id, message.message_id, biz_id)

            safe_name, username = format_user_info(message.from_user)
            header_text = (
                f"📩 <b>НОВЕ ПОВІДОМЛЕННЯ В ОСОБИСТОМУ ДІАЛОЗІ</b>\n"
                f"👤 <b>Від:</b> {safe_name} ({username})"
            )
            try:
                await bot.send_message(chat_id=MY_CHAT_ID, text=header_text, parse_mode="HTML")
                await bot.copy_message(chat_id=MY_CHAT_ID, from_chat_id=chat_id, message_id=message.message_id)
            except Exception as e:
                logger.error(f"Пересылка владельцу: {e}")
            return

        # -----------------------------------------------------
        # 3. ВВОД ПАРОЛЯ (FSM)
        # -----------------------------------------------------
        current_state = await state.get_state()
        if not is_owner and current_state == AuthState.waiting_for_key.state:
            db_save_message(chat_id, message.message_id, biz_id)
            user_input = clean_text
            entered_hash = hashlib.sha256(user_input.encode()).hexdigest()

            if hmac.compare_digest(entered_hash, ACCESS_KEY_HASH):
                await state.clear()
                await safe_send_and_save(
                    chat_id,
                    "🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:",
                    discord_keyboard,
                    biz_id
                )
            else:
                # НЕ очищаем state — можно ввести пароль снова
                await safe_send_and_save(
                    chat_id,
                    "❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:",
                    fx_retry_keyboard,
                    biz_id
                )
            return

        # -----------------------------------------------------
        # 4. ВЛАДЕЛЕЦ: ВЫКЛЮЧЕНИЕ МЕНЕДЖЕРА
        # -----------------------------------------------------
        if is_owner and clean_text_lower in ["*", "stop", "off", ".off", "/stop"]:
            db_set_user_state(chat_id, is_welcomed=0, is_manager=0, is_personal=0)
            await safe_send_and_save(
                chat_id,
                "🔴 <b>Діалог з менеджером завершено.</b>",
                back_inline_keyboard,
                biz_id
            )
            return

        # -----------------------------------------------------
        # 5. ВЛАДЕЛЕЦ: ПОДКЛЮЧЕНИЕ МЕНЕДЖЕРА
        # -----------------------------------------------------
        if is_owner and not user_state["is_manager"]:
            if not user_state["is_personal"]:
                db_set_user_state(chat_id, is_manager=1)
                await safe_delete_message(chat_id, message.message_id, biz_id)
                await safe_send_and_save(
                    chat_id,
                    "🟢 <b>Менеджер підключився до діалогу та на зв'язку!</b>",
                    None,
                    biz_id
                )
            return

        # -----------------------------------------------------
        # 6. ВЛАДЕЛЕЦ (уже в менеджере) — пропускаем
        # -----------------------------------------------------
        if is_owner:
            return

        # -----------------------------------------------------
        # 7. КЛИЕНТ, НЕ В ЛИЧКЕ — приветствие и авто-удаление
        # -----------------------------------------------------
        if not user_state["is_personal"]:
            first_time = db_mark_welcomed_atomic(chat_id)
            if first_time:
                db_save_message(chat_id, message.message_id, biz_id)
                await safe_send_and_save(chat_id, WELCOME_TEXT, start_inline_keyboard, biz_id)
                return

            # МЕНЕДЖЕР ПОДКЛЮЧЁН — НЕ удаляем, даём диалогу идти
            if user_state["is_manager"]:
                db_save_message(chat_id, message.message_id, biz_id)
                return

            # Менеджер не подключён — удаляем "левое" сообщение
            db_save_message(chat_id, message.message_id, biz_id)
            await safe_delete_message(chat_id, message.message_id, biz_id)
            return

    except Exception as e:
        logger.error(f"handle_business_message: {e}")


# =========================================================
# ОБРАБОТЧИКИ КНОПОК
# =========================================================
async def process_start_work(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        db_set_user_state(cb.message.chat.id, is_personal=0)
    await safe_cb_answer_and_edit(cb, MAIN_MENU_TEXT, reply_markup=topics_inline_keyboard)


async def process_start_personal(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    chat_id = cb.message.chat.id if cb.message else cb.from_user.id
    user_state = db_get_user_state(chat_id)
    biz_id = (
        getattr(cb, 'business_connection_id', None)
        or (cb.message and getattr(cb.message, 'business_connection_id', None))
        or user_state["biz_id"]
    )

    # Сначала уведомляем владельца
    safe_name, username = format_user_info(cb.from_user)
    notify_text = (
        f"🔔 <b>КОРИСТУВАЧ ВІДКРИВ ОСОБИСТИЙ ЧАТ</b>\n\n"
        f"👤 <b>Від:</b> {safe_name} ({username})\n"
        f"ℹ️ <i>Користувач відкрив особисті повідомлення, але ще нічого не написав.</i>"
    )
    try:
        await bot.send_message(chat_id=MY_CHAT_ID, text=notify_text, parse_mode="HTML")
    except Exception as e:
        logger.error(f"Уведомление владельцу: {e}")

    # Активируем режим личного чата
    db_set_user_state(chat_id, is_personal=1, is_welcomed=1, is_manager=0, biz_id=biz_id)

    # Полная очистка
    await clear_all_chat_history(chat_id, biz_id)

    # Отправляем карточку
    await safe_send_and_save(chat_id, PERSONAL_CHAT_TEXT, None, biz_id)


async def process_back_to_welcome(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, WELCOME_TEXT, reply_markup=start_inline_keyboard)


async def process_continue(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        db_set_user_state(cb.message.chat.id, is_personal=0)
    await safe_cb_answer_and_edit(cb, MAIN_MENU_TEXT, reply_markup=topics_inline_keyboard)


async def process_bot(cb: types.CallbackQuery, state: FSMContext):
    """Кнопка «Бот під замовлення» — РАЗРЕШАЕМ ввод текста."""
    await state.clear()
    if cb.message:
        # Разрешаем писать — пользователь ожидает отправки ТЗ
        db_set_user_state(cb.message.chat.id, is_personal=1)
    await safe_cb_answer_and_edit(
        cb,
        "Супер! 🎯 Напишіть ваше запитання щодо розробки бота нижче:",
        reply_markup=back_inline_keyboard
    )


async def process_fx(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, "📊 Закрита інфраструктура FX Funded.\nОберіть дію:", reply_markup=fx_menu_keyboard)


async def process_fx_request(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    safe_name, username = format_user_info(cb.from_user)
    user_info = f"{username} ({safe_name})"
    try:
        await bot.send_message(MY_CHAT_ID, f"🚨 <b>Заявка на сервер FX!</b>\nВід: {user_info}", parse_mode="HTML")
    except Exception:
        pass
    await safe_cb_answer_and_edit(cb, "✅ Заявку подано! Очікуйте на відповідь менеджера.", reply_markup=back_inline_keyboard)


async def process_fx_direct_login(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(AuthState.waiting_for_key)
    await safe_cb_answer_and_edit(
        cb,
        "🔒 <b>АВТОРИЗАЦІЯ ДОСТУПУ</b>\nВведіть секретний пароль для доступу до системи:",
        reply_markup=fx_auth_keyboard
    )


async def process_direct_chat(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    safe_name, username = format_user_info(cb.from_user)
    user_info = f"{username} ({safe_name})"
    try:
        await bot.send_message(MY_CHAT_ID, f"🚨 <b>Виклик у чат!</b>\nКористувач: {user_info} кличе на зв'язок!", parse_mode="HTML")
    except Exception:
        pass
    await safe_cb_answer_and_edit(cb, "Чудово! Сигнал відправлено. Очікуйте на зв'язок! ✍️", reply_markup=back_inline_keyboard)


async def process_manager(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, f"Номер менеджера: {MY_PHONE_NUMBER}\nЧекаємо на дзвінок! 📞", reply_markup=back_inline_keyboard)


async def process_end_chat(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        db_set_user_state(cb.message.chat.id, is_welcomed=0, is_manager=0, is_personal=0)
    await safe_cb_answer_and_edit(cb, "Чат завершено. Якщо знадобиться допомога — просто напишіть! 👋", reply_markup=back_inline_keyboard)


# =========================================================
# РЕГИСТРАЦИЯ ХЭНДЛЕРОВ
# =========================================================
dp.business_message.register(handle_business_message)
dp.message.register(send_welcome, F.chat.type == "private", ~F.business_connection_id)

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
# АВТО-ОЧИСТКА
# =========================================================
async def auto_cleanup_task():
    while True:
        try:
            await asyncio.sleep(3600)
            with get_conn() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT chat_id, last_activity, biz_connection_id FROM user_states")
                rows = cursor.fetchall()

            now = datetime.now()
            for chat_id, last_activity_str, biz_id in rows:
                if last_activity_str:
                    try:
                        last_time = datetime.fromisoformat(last_activity_str)
                    except ValueError:
                        continue
                    if now - last_time >= timedelta(hours=47):
                        logger.info(f"Авто-очистка чата {chat_id}")
                        db_set_user_state(chat_id, is_personal=0, is_welcomed=0, is_manager=0)
                        await clear_all_chat_history(chat_id, biz_id)
        except Exception as e:
            logger.error(f"auto_cleanup_task: {e}")


# =========================================================
# ВЕБ-СЕРВЕР
# =========================================================
async def handle_index(request):
    try:
        with open("index.html", "r", encoding="utf-8") as f:
            return web.Response(text=f.read(), content_type="text/html")
    except Exception as e:
        return web.Response(text=f"Error loading Mini App: {e}", status=500)


async def handle_tickers(request):
    try:
        tickers = await get_all_usdt_tickers()
        return web.json_response(tickers if tickers else [])
    except Exception as e:
        logger.error(f"handle_tickers: {e}")
        return web.json_response([])


async def handle_analysis(request):
    try:
        symbol = request.query.get("symbol", "BTC")
        data = await get_coin_full_analysis(symbol)
        return web.json_response(data if data else {})
    except Exception as e:
        logger.error(f"handle_analysis: {e}")
        return web.json_response({})


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/tickers", handle_tickers)
    app.router.add_get("/api/analysis", handle_analysis)
    app.router.add_get("/health", lambda r: web.Response(text="OK"))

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
            logger.info("Запуск polling...")
            await dp.start_polling(
                bot,
                allowed_updates=[
                    "message", "callback_query",
                    "business_message", "edited_business_message", "business_connection"
                ],
                handle_signals=False
            )
        except Exception as e:
            logger.error(f"Ошибка polling: {e}. Перезапуск через 5 сек...")
            await asyncio.sleep(5)


# =========================================================
# MAIN
# =========================================================
async def main():
    cleanup_task = asyncio.create_task(auto_cleanup_task())
    try:
        await asyncio.gather(
            start_web_server(),
            start_bot_polling()
        )
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем")
