import os
import asyncio
import logging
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
# ДАНІ ТА НАЛАШТУВАННЯ
# =========================================================
TOKEN = os.getenv("BOT_TOKEN", "8957978373:AAFLVegJcAi8Cuq3SOSJ8TgzsY")
MY_CHAT_ID = 8980459481
MY_PHONE_NUMBER = "+380632873008"
DISCORD_LINK = "https://discord.gg/your_link_here"

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

welcomed_business_users = set()
active_managers = set()
personal_chat_users = set()

# Сховища для повідомлень та таймерів авто-очищення
last_bot_messages = {}
user_history_messages = {}  # {chat_id: [(msg_id, biz_id), ...]}
last_activity_time = {}    # {chat_id: datetime}

class AuthState(StatesGroup):
    waiting_for_key = State()

# =========================================================
# КЛАВІАТУРИ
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
# ДОПОМІЖНІ ФУНКЦІЇ ОЧИЩЕННЯ
# =========================================================

def save_user_message(chat_id: int, msg_id: int, biz_id: str = None):
    """Зберігає ID повідомлення для майбутнього очищення"""
    if chat_id not in user_history_messages:
        user_history_messages[chat_id] = []
    user_history_messages[chat_id].append((msg_id, biz_id))
    last_activity_time[chat_id] = datetime.now()

async def clear_all_chat_history(chat_id: int, biz_id: str = None):
    """Повністю видаляє всі накопичені повідомлення у чаті"""
    # 1. Видаляємо останнє меню бота
    msg_id = last_bot_messages.get(chat_id)
    if msg_id:
        try:
            if biz_id:
                await bot.delete_message(chat_id=chat_id, message_id=msg_id, business_connection_id=biz_id)
            else:
                await bot.delete_message(chat_id=chat_id, message_id=msg_id)
        except Exception:
            pass
        last_bot_messages.pop(chat_id, None)

    # 2. Видаляємо всі збережені повідомлення користувача
    history = user_history_messages.get(chat_id, [])
    for m_id, b_id in history:
        try:
            target_biz = b_id or biz_id
            if target_biz:
                await bot.delete_message(chat_id=chat_id, message_id=m_id, business_connection_id=target_biz)
            else:
                await bot.delete_message(chat_id=chat_id, message_id=m_id)
        except Exception:
            pass
    user_history_messages[chat_id] = []

async def safe_cb_answer_and_edit(cb: types.CallbackQuery, text: str, reply_markup=None):
    try:
        await cb.answer()
    except Exception:
        pass
    
    if not cb.message:
        return

    biz_id = getattr(cb, 'business_connection_id', None) or getattr(cb.message, 'business_connection_id', None)
    chat_id = cb.message.chat.id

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
        last_bot_messages[chat_id] = cb.message.message_id
    except Exception as e:
        logging.error(f"Помилка редагування: {e}")
        try:
            sent_msg = await bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
            if sent_msg:
                last_bot_messages[chat_id] = sent_msg.message_id
        except Exception as err:
            logging.error(f"Критична помилка відправки: {err}")

# =========================================================
# ХЕНДЛЕРИ СООБЩЕНИЙ
# =========================================================

async def send_welcome(message: types.Message, state: FSMContext):
    """Прямий чат з ботом"""
    try:
        clean_text = message.text.strip() if message.text else ""

        if clean_text == "1":
            await state.clear()
            personal_chat_users.discard(message.chat.id)
            save_user_message(message.chat.id, message.message_id)
            await clear_all_chat_history(message.chat.id)

            welcome_text = (
                "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
                "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
                "Оберіть формат нашого спілкування:\n"
                "вас цікавить співпраця щодо IT-розробки,\n"
                "чи ви бажаєте написати мені особисто?\n\n"
                "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
            )
            sent = await message.answer(welcome_text, reply_markup=start_inline_keyboard, parse_mode="HTML")
            last_bot_messages[message.chat.id] = sent.message_id
            return

        welcome_text = (
            "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
            "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
            "Оберіть формат нашого спілкування:\n"
            "вас цікавить співпраця щодо IT-розробки,\n"
            "чи ви бажаєте написати мені особисто?\n\n"
            "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
        )
        sent = await message.answer(welcome_text, reply_markup=start_inline_keyboard, parse_mode="HTML")
        if sent:
            last_bot_messages[message.chat.id] = sent.message_id
    except Exception as e:
        logging.error(f"Помилка в send_welcome: {e}")

async def handle_business_message(message: types.Message, state: FSMContext):
    """Чат Telegram Business"""
    biz_id = getattr(message, 'business_connection_id', None)

    try:
        clean_text = message.text.strip() if message.text else ""
        clean_text_lower = clean_text.lower()
        is_owner = (message.from_user and message.from_user.id == MY_CHAT_ID) or getattr(message, 'is_outgoing', False)

        # 1. ПОЛНЕ ОЧИЩЕННЯ ПРИ ЦИФРІ "1"
        if not is_owner and clean_text == "1":
            personal_chat_users.discard(message.chat.id)
            await state.clear()
            save_user_message(message.chat.id, message.message_id, biz_id)

            await clear_all_chat_history(message.chat.id, biz_id)

            welcome_text = (
                "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
                "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
                "Оберіть формат нашого спілкування:\n"
                "вас цікавить співпраця щодо IT-розробки,\n"
                "чи ви бажаєте написати мені особисто?\n\n"
                "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
            )
            sent = await bot.send_message(
                chat_id=message.chat.id,
                text=welcome_text,
                reply_markup=start_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
            if sent:
                last_bot_messages[message.chat.id] = sent.message_id
            return

        # 2. ОСОБИСТИЙ ЧАТ: ДУБЛЮВАННЯ ВСІХ ТИПІВ ПОВІДОМЛЕНЬ ВАМ У БОТ
        if not is_owner and message.chat.id in personal_chat_users:
            save_user_message(message.chat.id, message.message_id, biz_id)

            user = message.from_user
            safe_name = escape(user.full_name) if user and user.full_name else "Без імені"
            username = f"@{user.username}" if user and user.username else f"ID: {user.id}"

            caption_text = f"📩 <b>НОВЕ ПОВІДОМЛЕННЯ В ОСОБИСТОМУ ДІАЛОЗІ</b>\n👤 <b>Від:</b> {safe_name} ({username})"

            try:
                # Пересилаємо повідомлення вам у бот
                await bot.send_message(chat_id=MY_CHAT_ID, text=caption_text, parse_mode="HTML")
                await bot.forward_message(chat_id=MY_CHAT_ID, from_chat_id=message.chat.id, message_id=message.message_id)
            except Exception as e:
                logging.error(f"Помилка дублювання повідомлення: {e}")
            return

        # 3. Перевірка секретного коду
        current_state = await state.get_state()
        if not is_owner and current_state == AuthState.waiting_for_key.state:
            save_user_message(message.chat.id, message.message_id, biz_id)
            user_input = clean_text
            await state.clear()
            if user_input.lower() == "qwerty17":
                sent = await bot.send_message(
                    chat_id=message.chat.id,
                    text="🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:",
                    reply_markup=discord_keyboard,
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            else:
                sent = await bot.send_message(
                    chat_id=message.chat.id,
                    text="❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:",
                    reply_markup=fx_retry_keyboard,
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            if sent:
                last_bot_messages[message.chat.id] = sent.message_id
            return

        # 4. Відключення менеджера
        if is_owner and clean_text_lower in ["*", "stop", "off", ".off", "/stop"]:
            welcomed_business_users.discard(message.chat.id)
            active_managers.discard(message.chat.id)
            personal_chat_users.discard(message.chat.id)
            sent = await bot.send_message(
                chat_id=message.chat.id,
                text="🔴 <b>Діалог з менеджером завершено.</b>",
                reply_markup=back_inline_keyboard,
                parse_mode="HTML",
                business_connection_id=biz_id
            )
            if sent:
                last_bot_messages[message.chat.id] = sent.message_id
            return

        # 5. Підключення менеджера
        if is_owner and message.chat.id not in active_managers:
            if message.chat.id not in personal_chat_users:
                active_managers.add(message.chat.id)
                try:
                    await message.delete()
                except Exception:
                    pass
                
                await bot.send_message(
                    chat_id=message.chat.id,
                    text="🟢 <b>Менеджер підключився до діалогу та на зв'язку!</b>",
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            return

        # 6. Перше привітання
        if not is_owner and message.chat.id not in welcomed_business_users and message.chat.id not in personal_chat_users:
            welcomed_business_users.add(message.chat.id)
            welcome_text = (
                "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
                "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
                "Оберіть формат нашого спілкування:\n"
                "вас цікавить співпраця щодо IT-розробки,\n"
                "чи ви бажаєте написати мені особисто?\n\n"
                "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
            )
            sent = await bot.send_message(
                chat_id=message.chat.id,
                text=welcome_text,
                reply_markup=start_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
            if sent:
                last_bot_messages[message.chat.id] = sent.message_id
    except Exception as e:
        logging.error(f"Помилка в handle_business_message: {e}")

# =========================================================
# ОБРОБНИКИ КНОПОК (CALLBACKS)
# =========================================================

async def process_start_work(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        personal_chat_users.discard(cb.message.chat.id)
        
    main_menu_text = (
        "🎯 <b>ГОЛОВНЕ МЕНЮ ПОСЛУГ</b>\n\n"
        "Оберіть напрямок, який вас цікавить:"
    )
    await safe_cb_answer_and_edit(cb, main_menu_text, reply_markup=topics_inline_keyboard)

async def process_start_personal(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    chat_id = cb.message.chat.id if cb.message else cb.from_user.id
    biz_id = getattr(cb, 'business_connection_id', None) or (cb.message and getattr(cb.message, 'business_connection_id', None))
    
    personal_chat_users.add(chat_id)
    welcomed_business_users.discard(chat_id)
    active_managers.discard(chat_id)

    # Повністю очищаємо чат перед переходом
    await clear_all_chat_history(chat_id, biz_id)

    # Сповіщення власнику, що користувач відкрив чат (навіть якщо ще нічого не написав)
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
        logging.error(f"Помилка сповіщення власника: {e}")

    # Надсилаємо текст клієнту з великим жирним шрифтом
    personal_text = (
        "✍️ <b>ОСОБИСТИЙ ЧАТ ВІДКРИТО</b>\n\n"
        "Опишіть ваше запитання або тему нижче.\n"
        "Я прочитаю повідомлення та відповім за першої можливості!\n\n"
        "<b>💡 НАДІШЛІТЬ «1» У ЧАТ, ЯКЩО БАЖАЄТЕ ПОВЕРНУТИСЯ ДО ГОЛОВНОГО МЕНЮ.</b>"
    )
    
    try:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=personal_text,
            business_connection_id=biz_id,
            parse_mode="HTML"
        )
        if sent:
            last_bot_messages[chat_id] = sent.message_id
            save_user_message(chat_id, sent.message_id, biz_id)
    except Exception as e:
        logging.error(f"Помилка відправки особистого чату: {e}")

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
        personal_chat_users.discard(cb.message.chat.id)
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
        welcomed_business_users.discard(cb.message.chat.id)
        active_managers.discard(cb.message.chat.id)
        personal_chat_users.discard(cb.message.chat.id)
    await safe_cb_answer_and_edit(cb, "Чат завершено. Якщо знадобиться допомога — просто напишіть! 👋", reply_markup=back_inline_keyboard)

# Реєстрація хендлерів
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
# ФОНОВИЙ ТАЙМЕР АВТО-ОЧИЩЕННЯ (47 ГОДИН)
# =========================================================

async def auto_cleanup_task():
    """Фоновий процес очищення чатів, що були неактивні майже 48 годин"""
    while True:
        try:
            await asyncio.sleep(3600)  # Перевіряємо кожну годину
            now = datetime.now()
            chats_to_clear = []

            for chat_id, last_time in list(last_activity_time.items()):
                # Якщо з моменту останнього повідомлення минуло більше 47 годин
                if now - last_time >= timedelta(hours=47):
                    chats_to_clear.append(chat_id)

            for chat_id in chats_to_clear:
                logging.info(f"Авто-очищення чату {chat_id} за неактивністю...")
                personal_chat_users.discard(chat_id)
                welcomed_business_users.discard(chat_id)
                active_managers.discard(chat_id)
                await clear_all_chat_history(chat_id)
                last_activity_time.pop(chat_id, None)

        except Exception as e:
            logging.error(f"Помилка авто-очищення: {e}")

# =========================================================
# ВЕБ-СЕРВЕР ТА ПОЛІНГ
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
        logging.error(f"Помилка отримання тікерів: {e}")
        return web.json_response([])

async def handle_analysis(request):
    try:
        symbol = request.query.get("symbol", "BTC")
        data = await get_coin_full_analysis(symbol)
        return web.json_response(data if data else {})
    except Exception as e:
        logging.error(f"Помилка аналізу: {e}")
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
            logging.info("Успішний запуск Polling...")
            await dp.start_polling(
                bot, 
                allowed_updates=["message", "callback_query", "business_message", "edited_business_message", "business_connection"],
                handle_signals=False
            )
        except Exception as e:
            logging.error(f"Помилка полінгу: {e}. Перезапуск через 5 сек...")
            await asyncio.sleep(5)

async def main():
    # Запускаємо фоновий таймер очищення разом із ботом
    asyncio.create_task(auto_cleanup_task())
    await asyncio.gather(
        start_web_server(),
        start_bot_polling()
    )

if __name__ == "__main__":
    asyncio.run(main())
