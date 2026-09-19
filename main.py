import os
import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta
from html import escape
from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web
from bybit_service import get_all_usdt_tickers, get_coin_full_analysis

logging.basicConfig(level=logging.INFO)

# =========================================================
# ДАННЫЕ И НАСТРОЙКИ
# =========================================================
TOKEN = os.getenv("BOT_TOKEN", "8957978373:AAFLVegJcAi8Cuq3SOSJ8TgzsY")
MY_CHAT_ID = 8980459481
MY_PHONE_NUMBER = "+380632873008"
DISCORD_LINK = "https://discord.gg/your_link_here"

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

class AuthState(StatesGroup):
    waiting_for_key = State()

# =========================================================
# РАБОТА С БАЗОЙ ДАННЫХ (SQLite)
# =========================================================

def init_db():
    conn = sqlite3.connect("bot_data.db")
    cursor = conn.cursor()
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS messages_history (
            chat_id INTEGER,
            message_id INTEGER,
            business_connection_id TEXT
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
    conn.close()

init_db()

def db_save_message(chat_id: int, msg_id: int, biz_id: str = None):
    conn = sqlite3.connect("bot_data.db")
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO messages_history (chat_id, message_id, business_connection_id) VALUES (?, ?, ?)",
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
    conn.close()

def db_get_and_clear_history(chat_id: int):
    conn = sqlite3.connect("bot_data.db")
    cursor = conn.cursor()
    cursor.execute("SELECT message_id, business_connection_id FROM messages_history WHERE chat_id = ?", (chat_id,))
    rows = cursor.fetchall()
    cursor.execute("DELETE FROM messages_history WHERE chat_id = ?", (chat_id,))
    conn.commit()
    conn.close()
    return rows

def db_set_user_state(chat_id: int, is_personal: int = None, is_welcomed: int = None, is_manager: int = None, biz_id: str = None):
    conn = sqlite3.connect("bot_data.db")
    cursor = conn.cursor()
    now_str = datetime.now().isoformat()
    cursor.execute("INSERT OR IGNORE INTO user_states (chat_id, last_activity) VALUES (?, ?)", (chat_id, now_str))
    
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
    conn.close()

def db_get_user_state(chat_id: int):
    conn = sqlite3.connect("bot_data.db")
    cursor = conn.cursor()
    cursor.execute("SELECT is_personal, is_welcomed, is_manager_active, biz_connection_id FROM user_states WHERE chat_id = ?", (chat_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return {
            "is_personal": bool(row[0]),
            "is_welcomed": bool(row[1]),
            "is_manager": bool(row[2]),
            "biz_id": row[3]
        }
    return {"is_personal": False, "is_welcomed": False, "is_manager": False, "biz_id": None}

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
# ВСПАМОГАТЕЛЬНЫЕ ФУНКЦИИ
# =========================================================

async def clear_all_chat_history(chat_id: int, biz_id: str = None):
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
        logging.error(f"Ошибка отправки и сохранения: {e}")
        return None

async def safe_cb_answer_and_edit(cb: types.CallbackQuery, text: str, reply_markup=None):
    try:
        await cb.answer()
    except Exception:
        pass
    
    if not cb.message:
        return

    chat_id = cb.message.chat.id
    state_info = db_get_user_state(chat_id)
    biz_id = getattr(cb, 'business_connection_id', None) or getattr(cb.message, 'business_connection_id', None) or state_info["biz_id"]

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
        db_save_message(chat_id, cb.message.message_id, biz_id)
    except Exception as e:
        logging.error(f"Ошибка редактирования: {e}")
        await safe_send_and_save(chat_id, text, reply_markup, biz_id)

# =========================================================
# ХЭНДЛЕРЫ СООБЩЕНИЙ
# =========================================================

async def send_welcome(message: types.Message, state: FSMContext):
    """Прямой чат с ботом"""
    try:
        clean_text = message.text.strip() if message.text else ""

        if clean_text == "1":
            await state.clear()
            db_set_user_state(message.chat.id, is_personal=0)
            db_save_message(message.chat.id, message.message_id)
            await clear_all_chat_history(message.chat.id)

            welcome_text = (
                "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
                "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
                "Оберіть формат нашого спілкування:\n"
                "вас цікавить співпраця щодо IT-розробки,\n"
                "чи ви бажаєте написати мені особисто?\n\n"
                "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
            )
            await safe_send_and_save(message.chat.id, welcome_text, start_inline_keyboard)
            return

        welcome_text = (
            "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
            "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
            "Оберіть формат нашого спілкування:\n"
            "вас цікавить співпраця щодо IT-розробки,\n"
            "чи ви бажаєте написати мені особисто?\n\n"
            "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
        )
        await safe_send_and_save(message.chat.id, welcome_text, start_inline_keyboard)
    except Exception as e:
        logging.error(f"Ошибка в send_welcome: {e}")

async def handle_business_message(message: types.Message, state: FSMContext):
    """Чат Telegram Business"""
    biz_id = getattr(message, 'business_connection_id', None)
    if biz_id:
        db_set_user_state(message.chat.id, biz_id=biz_id)

    user_state = db_get_user_state(message.chat.id)

    try:
        clean_text = message.text.strip() if message.text else ""
        clean_text_lower = clean_text.lower()
        is_owner = (message.from_user and message.from_user.id == MY_CHAT_ID) or getattr(message, 'is_outgoing', False)

        # 1. ОБРАБОТКА ЦИФРЫ "1": ПОЛНАЯ ОЧИСТКА ЧАТА
        if not is_owner and clean_text == "1":
            db_set_user_state(message.chat.id, is_personal=0)
            await state.clear()
            db_save_message(message.chat.id, message.message_id, biz_id)

            await clear_all_chat_history(message.chat.id, biz_id)

            welcome_text = (
                "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
                "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
                "Оберіть формат нашого спілкування:\n"
                "вас цікавить співпраця щодо IT-розробки,\n"
                "чи ви бажаєте написати мені особисто?\n\n"
                "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
            )
            await safe_send_and_save(message.chat.id, welcome_text, start_inline_keyboard, biz_id)
            return

        # 2. РЕЖИМ ЛИЧНОГО ЧАТА (РАЗРЕШЕНО ПИСАТЬ)
        if not is_owner and user_state["is_personal"]:
            db_save_message(message.chat.id, message.message_id, biz_id)

            user = message.from_user
            safe_name = escape(user.full_name) if user and user.full_name else "Без імені"
            username = f"@{user.username}" if user and user.username else f"ID: {user.id}"

            header_text = f"📩 <b>НОВЕ ПОВІДОМЛЕННЯ В ОСОБИСТОМУ ДІАЛОЗІ</b>\n👤 <b>Від:</b> {safe_name} ({username})"

            try:
                await bot.send_message(chat_id=MY_CHAT_ID, text=header_text, parse_mode="HTML")
                await bot.copy_message(chat_id=MY_CHAT_ID, from_chat_id=message.chat.id, message_id=message.message_id)
            except Exception as e:
                logging.error(f"Ошибка дублирования в бот: {e}")
            return

        # 3. ВВОД ПАРОЛЯ В FSM
        current_state = await state.get_state()
        if not is_owner and current_state == AuthState.waiting_for_key.state:
            db_save_message(message.chat.id, message.message_id, biz_id)
            user_input = clean_text
            await state.clear()
            if user_input.lower() == "qwerty17":
                await safe_send_and_save(
                    message.chat.id,
                    "🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:",
                    discord_keyboard,
                    biz_id
                )
            else:
                await safe_send_and_save(
                    message.chat.id,
                    "❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:",
                    fx_retry_keyboard,
                    biz_id
                )
            return

        # 4. ВЫКЛЮЧЕНИЕ МЕНЕДЖЕРА ВЛАДЕЛЬЦЕМ
        if is_owner and clean_text_lower in ["*", "stop", "off", ".off", "/stop"]:
            db_set_user_state(message.chat.id, is_welcomed=0, is_manager=0, is_personal=0)
            await safe_send_and_save(
                message.chat.id,
                "🔴 <b>Діалог з менеджером завершено.</b>",
                back_inline_keyboard,
                biz_id
            )
            return

        # 5. ПОДКЛЮЧЕНИЕ МЕНЕДЖЕРА ВЛАДЕЛЬЦЕМ
        if is_owner and not user_state["is_manager"]:
            if not user_state["is_personal"]:
                db_set_user_state(message.chat.id, is_manager=1)
                try:
                    await message.delete()
                except Exception:
                    pass
                
                await safe_send_and_save(
                    message.chat.id,
                    "🟢 <b>Менеджер підключився до діалогу та на зв'язку!</b>",
                    None,
                    biz_id
                )
            return

        # 6. ПЕРВОЕ ПРИВЕТСТВИЕ (ОТПРАВЛЯЕТСЯ ТОЛЬКО ОДИН РАЗ)
        if not is_owner and not user_state["is_welcomed"] and not user_state["is_personal"]:
            db_set_user_state(message.chat.id, is_welcomed=1)
            welcome_text = (
                "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
                "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
                "Оберіть формат нашого спілкування:\n"
                "вас цікавить співпраця щодо IT-розробки,\n"
                "чи ви бажаєте написати мені особисто?\n\n"
                "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
            )
            await safe_send_and_save(message.chat.id, welcome_text, start_inline_keyboard, biz_id)
            return

        # 7. ИГНОРИРОВАНИЕ / УДАЛЕНИЕ "ЛЕВЫХ" СООБЩЕНИЙ ДО НАЖАТИЯ КНОПОК
        # Если пользователь уже получил меню (is_welcomed=1), но еще не выбрал личный чат (is_personal=0)
        if not is_owner and user_state["is_welcomed"] and not user_state["is_personal"]:
            try:
                # Удаляем стороннее сообщение, чтобы чат оставался чистым
                if biz_id:
                    await bot.delete_message(chat_id=message.chat.id, message_id=message.message_id, business_connection_id=biz_id)
                else:
                    await message.delete()
            except Exception:
                pass
            return

    except Exception as e:
        logging.error(f"Ошибка в handle_business_message: {e}")

# =========================================================
# ОБРАБОТЧИКИ КНОПОК
# =========================================================

async def process_start_work(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        db_set_user_state(cb.message.chat.id, is_personal=0)
        
    main_menu_text = (
        "🎯 <b>ГОЛОВНЕ МЕНЮ ПОСЛУГ</b>\n\n"
        "Оберіть напрямок, який вас цікавить:"
    )
    await safe_cb_answer_and_edit(cb, main_menu_text, reply_markup=topics_inline_keyboard)

async def process_start_personal(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    chat_id = cb.message.chat.id if cb.message else cb.from_user.id
    user_state = db_get_user_state(chat_id)
    biz_id = getattr(cb, 'business_connection_id', None) or (cb.message and getattr(cb.message, 'business_connection_id', None)) or user_state["biz_id"]
    
    # Активируем режим личного чата
    db_set_user_state(chat_id, is_personal=1, is_welcomed=0, is_manager=0, biz_id=biz_id)

    # 1. Полностью очищаем весь накопившийся чат
    await clear_all_chat_history(chat_id, biz_id)

    # 2. Уведомление вам в бот
    user = cb.from_user
    safe_name = escape(user.full_name) if user and user.full_name else "Без імені"
    username = f"@{user.username}" if user and user.username else f"ID: {user.id}"
    
    notify_text = (
        f"🔔 <b>КОРИСТУВАЧ ВІДКРИВ ОСОБИСТИЙ ЧАТ</b>\n\n"
        f"👤 <b>Від:</b> {safe_name} ({username})\n"
        f"ℹ️ <i>Користувач відкрив особисті повідомлення, але ще нічого не написав.</i>"
    )
    try:
        await bot.send_message(chat_id=MY_CHAT_ID, text=notify_text, parse_mode="HTML")
    except Exception as e:
        logging.error(f"Ошибка оповещения владельца: {e}")

    # 3. Отправляем карточку "Особистий чат відкрито"
    personal_text = (
        "✍️ <b>ОСОБИСТИЙ ЧАТ ВІДКРИТО</b>\n\n"
        "Опишіть ваше запитання або тему нижче.\n"
        "Я прочитаю повідомлення та відповім за першої можливості!\n\n"
        "<b>💡 НАДІШЛІТЬ «1» У ЧАТ, ЯКЩО БАЖАЄТЕ ПОВЕРНУТИСЯ ДО ГОЛОВНОГО МЕНЮ.</b>"
    )
    await safe_send_and_save(chat_id, personal_text, None, biz_id)

async def process_back_to_welcome(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    welcome_text = (
        "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
        "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
        "Оберіть формат нашого спілкування:\n"
        "вас цікавить співпраця щодо IT-розробки,\n"
        "чи ви бажаєте написати мені особисто?\n\n"
        "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
    )
    await safe_cb_answer_and_edit(cb, welcome_text, reply_markup=start_inline_keyboard)

async def process_continue(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        db_set_user_state(cb.message.chat.id, is_personal=0)
    main_menu_text = (
        "🎯 <b>ГОЛОВНЕ МЕНЮ ПОСЛУГ</b>\n\n"
        "Оберіть напрямок, який вас цікавить:"
    )
    await safe_cb_answer_and_edit(cb, main_menu_text, reply_markup=topics_inline_keyboard)

async def process_bot(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, "Супер! 🎯 Напишіть ваше запитання щодо розробки бота нижче:", reply_markup=back_inline_keyboard)

async def process_fx(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, "📊 Закрита інфраструктура FX Funded.\nОберіть дію:", reply_markup=fx_menu_keyboard)

async def process_fx_request(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    user = cb.from_user
    safe_name = escape(user.full_name) if user.full_name else "Без імені"
    user_info = f"@{user.username}" if user.username else f"ID: {user.id} ({safe_name})"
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
    user = cb.from_user
    safe_name = escape(user.full_name) if user.full_name else "Без імені"
    user_info = f"@{user.username}" if user.username else f"ID: {user.id} ({safe_name})"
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

# Регистрация хэндлеров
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
# АВТО-ОЧИСТКА ЧЕРЕЗ 47 ЧАСОВ
# =========================================================

async def auto_cleanup_task():
    while True:
        try:
            await asyncio.sleep(3600)
            conn = sqlite3.connect("bot_data.db")
            cursor = conn.cursor()
            cursor.execute("SELECT chat_id, last_activity, biz_connection_id FROM user_states")
            rows = cursor.fetchall()
            conn.close()

            now = datetime.now()
            for chat_id, last_activity_str, biz_id in rows:
                if last_activity_str:
                    last_time = datetime.fromisoformat(last_activity_str)
                    if now - last_time >= timedelta(hours=47):
                        logging.info(f"Авто-очистка чата {chat_id} по неактивности...")
                        db_set_user_state(chat_id, is_personal=0, is_welcomed=0, is_manager=0)
                        await clear_all_chat_history(chat_id, biz_id)

        except Exception as e:
            logging.error(f"Ошибка авто-очистки: {e}")

# =========================================================
# ВЕБ-СЕРВЕР И ПОЛЛИНГ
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
        logging.error(f"Ошибка получения тикеров: {e}")
        return web.json_response([])

async def handle_analysis(request):
    try:
        symbol = request.query.get("symbol", "BTC")
        data = await get_coin_full_analysis(symbol)
        return web.json_response(data if data else {})
    except Exception as e:
        logging.error(f"Ошибка анализа: {e}")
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

async def start_bot_polling():
    while True:
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            logging.info("Успешный запуск Polling...")
            await dp.start_polling(
                bot, 
                allowed_updates=["message", "callback_query", "business_message", "edited_business_message", "business_connection"],
                handle_signals=False
            )
        except Exception as e:
            logging.error(f"Ошибка поллинга: {e}. Перезапуск через 5 сек...")
            await asyncio.sleep(5)

async def main():
    asyncio.create_task(auto_cleanup_task())
    await asyncio.gather(
        start_web_server(),
        start_bot_polling()
    )

if __name__ == "__main__":
    asyncio.run(main())
