import os
import asyncio
import logging
from html import escape
from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web
from bybit_service import get_all_usdt_tickers, get_coin_full_analysis

logging.basicConfig(level=logging.INFO)

# =========================================================
# ДАННЫЕ
# =========================================================
TOKEN = os.getenv("BOT_TOKEN", "8957978373:AAFLVegJcAi8Cuq3SOSJ8TgzsY")
MY_CHAT_ID = 8980459481
MY_PHONE_NUMBER = "+380632873008"
DISCORD_LINK = "https://discord.gg/your_link_here"
WEBAPP_URL = os.getenv("RENDER_EXTERNAL_URL", "https://holost-v.onrender.com")

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

welcomed_business_users = set()
active_managers = set()

class AuthState(StatesGroup):
    waiting_for_key = State()

# =========================================================
# КЛАВІАТУРИ (UKRAINIAN)
# =========================================================

start_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="🟢 Так", callback_data="yes_start"),
            InlineKeyboardButton(text="🟢 Тааак 😏", callback_data="yes_start")
        ]
    ]
)

# Для обычного бота (поддерживает WebApp)
topics_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="📈 Трейдинг Сканер (Mini App)", web_app=WebAppInfo(url=WEBAPP_URL))],
        [InlineKeyboardButton(text="🤖 Бот під замовлення [🔥 Популярне]", callback_data="topic_bot")],
        [InlineKeyboardButton(text="📊 Сервер FX Funded [🟢 Онлайн]", callback_data="topic_fx")],
        [InlineKeyboardButton(text="💬 Прямий зв'язок [⚡️ Швидка відповідь]", callback_data="topic_direct")],
        [InlineKeyboardButton(text="📞 Зв'язок з менеджером [⏳ Очікування]", callback_data="topic_manager")],
        [InlineKeyboardButton(text="❌ Завершити діалог", callback_data="end_chat")]
    ]
)

# Для Telegram Business (без WebApp, чтобы Telegram не выдавал BUTTON_TYPE_INVALID)
topics_business_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="📈 Трейдинг Сканер (Открыть)", url=WEBAPP_URL)],
        [InlineKeyboardButton(text="🤖 Бот під замовлення [🔥 Популярне]", callback_data="topic_bot")],
        [InlineKeyboardButton(text="📊 Сервер FX Funded [🟢 Онлайн]", callback_data="topic_fx")],
        [InlineKeyboardButton(text="💬 Прямий зв'язок [⚡️ Швидка відповідь]", callback_data="topic_direct")],
        [InlineKeyboardButton(text="📞 Зв'язок з менеджером [⏳ Очікування]", callback_data="topic_manager")],
        [InlineKeyboardButton(text="❌ Завершити діалог", callback_data="end_chat")]
    ]
)

fx_menu_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⚡️ Цікавит доступ до сервера", callback_data="fx_request")],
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
# БЕЗПЕЧНЕ РЕДАГУВАННЯ (З ПІДДЕРЖКОЮ TELEGRAM BUSINESS)
# =========================================================

async def safe_cb_answer_and_edit(cb: types.CallbackQuery, text: str, reply_markup=None):
    try:
        await cb.answer()
    except Exception:
        pass
    
    if not cb.message:
        return

    biz_id = getattr(cb, 'business_connection_id', None) or getattr(cb.message, 'business_connection_id', None)
    chat_id = cb.message.chat.id

    # Выбираем безопасную клавиатуру для бизнеса
    if biz_id and reply_markup == topics_inline_keyboard:
        reply_markup = topics_business_keyboard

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
        logging.error(f"Помилка редагування: {e}")
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=reply_markup,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
        except Exception as err:
            logging.error(f"Критична помилка відправки: {err}")

# =========================================================
# ХЕНДЛЕРИ ПОВІДОМЛЕНЬ
# =========================================================

async def send_welcome(message: types.Message, state: FSMContext):
    """Обслуговує прямі повідомлення в особисті повідомлення бота"""
    logging.info(f"DIRECT MESSAGE | chat={message.chat.id} user={message.from_user.id if message.from_user else 'None'} text={message.text}")
    try:
        current_state = await state.get_state()
        if current_state == AuthState.waiting_for_key.state:
            user_input = message.text.strip() if message.text else ""
            await state.clear()
            if user_input.lower() == "qwerty17":
                await message.answer(
                    "🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:",
                    reply_markup=discord_keyboard,
                    parse_mode="HTML"
                )
            else:
                await message.answer(
                    "❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:",
                    reply_markup=fx_retry_keyboard,
                    parse_mode="HTML"
                )
            return

        await message.answer(
            "Вітаю! 👋 Бажаєте поспілкуватися?", 
            reply_markup=start_inline_keyboard
        )
    except Exception as e:
        logging.error(f"Помилка в send_welcome: {e}")

async def handle_business_message(message: types.Message, state: FSMContext):
    """Обслуговує вхідні та вихідні повідомлення через Telegram Business"""
    user_id = message.from_user.id if message.from_user else 'None'
    biz_id = getattr(message, 'business_connection_id', None)
    logging.info(f"BUSINESS MESSAGE RECEIVED | chat={message.chat.id} user={user_id} biz_id={biz_id} text={message.text}")

    try:
        clean_text = message.text.strip().lower() if message.text else ""
        is_owner = (message.from_user and message.from_user.id == MY_CHAT_ID) or getattr(message, 'is_outgoing', False)

        # Перевірка пароля в бізнес-чаті
        current_state = await state.get_state()
        if not is_owner and current_state == AuthState.waiting_for_key.state:
            user_input = message.text.strip() if message.text else ""
            await state.clear()
            if user_input.lower() == "qwerty17":
                await bot.send_message(
                    chat_id=message.chat.id,
                    text="🎉 <b>ДОСТУП ПІДТВЕРДЖЕНО!</b>\nПерсональне посилання активовано:",
                    reply_markup=discord_keyboard,
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            else:
                await bot.send_message(
                    chat_id=message.chat.id,
                    text="❌ <b>ПОМИЛКА ДОСТУПУ</b>\nНевірний пароль. Спробуйте ще раз:",
                    reply_markup=fx_retry_keyboard,
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            return

        # Завершення діалогу з конкретним клієнтом
        if is_owner and clean_text in ["*", "stop", "off", ".off", "/stop"]:
            welcomed_business_users.discard(message.chat.id)
            active_managers.discard(message.chat.id)
            await bot.send_message(
                chat_id=message.chat.id,
                text="🔴 <b>Діалог з менеджером завершено.</b>",
                reply_markup=back_inline_keyboard,
                parse_mode="HTML",
                business_connection_id=biz_id
            )
            return

        # Підключення менеджера у конкретному чаті
        if is_owner and message.chat.id not in active_managers:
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

        # Привітання нового бізнес-клієнта (или если чат был сброшен)
        if not is_owner and message.chat.id not in welcomed_business_users:
            welcomed_business_users.add(message.chat.id)
            await bot.send_message(
                chat_id=message.chat.id,
                text="Вітаю! 👋 Бажаєте поспілкуватися?",
                reply_markup=start_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
    except Exception as e:
        logging.error(f"Помилка в handle_business_message: {e}")

# =========================================================
# ОБРОБКА КНОПОК (CALLBACK)
# =========================================================

async def process_yes(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: yes_start | user={cb.from_user.id}")
    await state.clear()
    await safe_cb_answer_and_edit(cb, "Чудово! 😎 Що саме вас цікавить?", reply_markup=topics_inline_keyboard)

async def process_continue(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: continue_flow | user={cb.from_user.id}")
    await state.clear()
    await safe_cb_answer_and_edit(cb, "Чудово! 😎 Що саме вас цікавить?", reply_markup=topics_inline_keyboard)

async def process_bot(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: topic_bot | user={cb.from_user.id}")
    await state.clear()
    await safe_cb_answer_and_edit(cb, "Супер! 🎯 Напишіть ваше запитання щодо розробки бота нижче:", reply_markup=back_inline_keyboard)

async def process_fx(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: topic_fx | user={cb.from_user.id}")
    await state.clear()
    await safe_cb_answer_and_edit(cb, "📊 Закрита інфраструктура FX Funded.\nОберіть дію:", reply_markup=fx_menu_keyboard)

async def process_fx_request(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: fx_request | user={cb.from_user.id}")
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
    logging.info(f"CALLBACK RECEIVED: fx_direct_login | user={cb.from_user.id}")
    await state.set_state(AuthState.waiting_for_key)
    await safe_cb_answer_and_edit(
        cb,
        "🔒 <b>АВТОРИЗАЦІЯ ДОСТУПУ</b>\nВведіть секретний пароль для доступу до системи:",
        reply_markup=fx_auth_keyboard
    )

async def process_direct_chat(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: topic_direct | user={cb.from_user.id}")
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
    logging.info(f"CALLBACK RECEIVED: topic_manager | user={cb.from_user.id}")
    await state.clear()
    await safe_cb_answer_and_edit(cb, f"Номер менеджера: {MY_PHONE_NUMBER}\nЧекаємо на дзвінок! 📞", reply_markup=back_inline_keyboard)

async def process_end_chat(cb: types.CallbackQuery, state: FSMContext):
    logging.info(f"CALLBACK RECEIVED: end_chat | user={cb.from_user.id}")
    await state.clear()
    if cb.message:
        welcomed_business_users.discard(cb.message.chat.id)
        active_managers.discard(cb.message.chat.id)
    await safe_cb_answer_and_edit(cb, "Чат завершено. Якщо знадобиться допомога — просто напишіть! 👋", reply_markup=back_inline_keyboard)

# =========================================================
# РЕЄСТРАЦІЯ ХЕНДЛЕРІВ
# =========================================================

dp.business_message.register(handle_business_message)
dp.message.register(send_welcome, F.chat.type == "private", ~F.business_connection_id)

dp.callback_query.register(process_yes, F.data == "yes_start")
dp.callback_query.register(process_continue, F.data == "continue_flow")
dp.callback_query.register(process_bot, F.data == "topic_bot")
dp.callback_query.register(process_fx, F.data == "topic_fx")
dp.callback_query.register(process_fx_request, F.data == "fx_request")
dp.callback_query.register(process_fx_direct_login, F.data == "fx_direct_login")
dp.callback_query.register(process_direct_chat, F.data == "topic_direct")
dp.callback_query.register(process_manager, F.data == "topic_manager")
dp.callback_query.register(process_end_chat, F.data == "end_chat")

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
    await asyncio.gather(
        start_web_server(),
        start_bot_polling()
    )

if __name__ == "__main__":
    asyncio.run(main())
