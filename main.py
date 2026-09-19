import os
import asyncio
import logging
from html import escape
from aiogram import Bot, Dispatcher, types, F
from aiogram.types import (
    InlineKeyboardMarkup, 
    InlineKeyboardButton, 
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove
)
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

welcomed_business_users = set()
active_managers = set()
personal_chat_users = set()

class AuthState(StatesGroup):
    waiting_for_key = State()

# =========================================================
# КЛАВИАТУРЫ
# =========================================================

# 1. Первые кнопки при входе
start_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="💼    Стосовно співпраці та розробки    💼", callback_data="start_work")],
        [InlineKeyboardButton(text="💬    Написати особисте повідомлення    💬", callback_data="start_personal")]
    ]
)

# 2. Главное меню тем
topics_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🤖   Бот під замовлення [🔥 Популярне]   🤖", callback_data="topic_bot")],
        [InlineKeyboardButton(text="📊   Сервер FX Funded [🟢 Онлайн]   📊", callback_data="topic_fx")],
        [InlineKeyboardButton(text="💬   Прямий зв'язок [⚡️ Швидка відповідь]   💬", callback_data="topic_direct")],
        [InlineKeyboardButton(text="📞   Зв'язок з менеджером [⏳ Очікування]   📞", callback_data="topic_manager")],
        [InlineKeyboardButton(text="❌   Завершити діалог   ❌", callback_data="end_chat")]
    ]
)

# 3. НИЖНЯЯ КНОПКА ПОД ЧАТОМ (Фиксированная)
return_to_business_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🏠 Повернутися до бізнес-меню")]
    ],
    resize_keyboard=True,
    is_persistent=True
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
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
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
# ХЕНДЛЕРЫ СООБЩЕНИЙ
# =========================================================

async def send_welcome(message: types.Message, state: FSMContext):
    """Прямой чат с ботом"""
    try:
        # Реакция на нажатие нижней кнопки в прямом чате
        if message.text == "🏠 Повернутися до бізнес-меню":
            await state.clear()
            personal_chat_users.discard(message.chat.id)
            await message.answer("🔄 Оновлення...", reply_markup=ReplyKeyboardRemove())
            await message.answer(
                "🎯 <b>ГОЛОВНЕ МЕНЮ ПОСЛУГ</b>\n\nОберіть напрямок, який вас цікавить:",
                reply_markup=topics_inline_keyboard,
                parse_mode="HTML"
            )
            return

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

        welcome_text = (
            "─── <b>ОФІЦІЙНИЙ ЧАТ</b> ───\n\n"
            "👋 <b>Вітаю! Мене звати Vadim.</b>\n\n"
            "Оберіть формат нашого спілкування:\n"
            "вас цікавить співпраця щодо IT-розробки,\n"
            "чи ви бажаєте написати мені особисто?\n\n"
            "⬇️ <b>Оберіть варіант нижче:</b> ⬇️"
        )
        await message.answer(welcome_text, reply_markup=start_inline_keyboard, parse_mode="HTML")
    except Exception as e:
        logging.error(f"Помилка в send_welcome: {e}")

async def handle_business_message(message: types.Message, state: FSMContext):
    """Чат Telegram Business"""
    biz_id = getattr(message, 'business_connection_id', None)

    try:
        clean_text = message.text.strip() if message.text else ""
        clean_text_lower = clean_text.lower()
        is_owner = (message.from_user and message.from_user.id == MY_CHAT_ID) or getattr(message, 'is_outgoing', False)

        # 1. ОБРАБОТКА НАЖАТИЯ НИЖНЕЙ КНОПКИ В БИЗНЕС-ЧАТЕ
        if not is_owner and clean_text == "🏠 Повернутися до бізнес-меню":
            personal_chat_users.discard(message.chat.id)
            await state.clear()
            
            # Удаляем нижнюю панель напрямую через пользователя (БЕЗ business_connection_id)
            try:
                msg_rem = await bot.send_message(
                    chat_id=message.chat.id,
                    text="🔄",
                    reply_markup=ReplyKeyboardRemove()
                )
                await msg_rem.delete()
            except Exception:
                pass

            # Возвращаем главное бизнес-меню
            main_menu_text = (
                "🎯 <b>ГОЛОВНЕ МЕНЮ ПОСЛУГ</b>\n\n"
                "Оберіть напрямок, який вас цікавить:"
            )
            await bot.send_message(
                chat_id=message.chat.id,
                text=main_menu_text,
                reply_markup=topics_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
            return

        # 2. Проверка секретного кода
        current_state = await state.get_state()
        if not is_owner and current_state == AuthState.waiting_for_key.state:
            user_input = clean_text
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

        # 3. Отключение режима менеджера
        if is_owner and clean_text_lower in ["*", "stop", "off", ".off", "/stop"]:
            welcomed_business_users.discard(message.chat.id)
            active_managers.discard(message.chat.id)
            personal_chat_users.discard(message.chat.id)
            await bot.send_message(
                chat_id=message.chat.id,
                text="🔴 <b>Діалог з менеджером завершено.</b>",
                reply_markup=back_inline_keyboard,
                parse_mode="HTML",
                business_connection_id=biz_id
            )
            return

        # 4. Подключение менеджера при ответе владельца (Не выводится в личном режиме)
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

        # 5. Первое приветствие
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
            await bot.send_message(
                chat_id=message.chat.id,
                text=welcome_text,
                reply_markup=start_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
    except Exception as e:
        logging.error(f"Помилка в handle_business_message: {e}")

# =========================================================
# ОБРАБОТЧИКИ КНОПОК (CALLBACKS)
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
    
    personal_chat_users.add(chat_id)
    welcomed_business_users.discard(chat_id)
    active_managers.discard(chat_id)

    personal_text = (
        "✍️ <b>ОСОБИСТИЙ ЧАТ ВІДКРИТО</b>\n\n"
        "Опишіть ваше запитання або тему нижче.\n"
        "Я прочитаю повідомлення та відповім вам за першої можливості!"
    )
    
    # 1. Скрываем верхние inline-кнопки
    await safe_cb_answer_and_edit(cb, personal_text, reply_markup=None)

    # 2. Принудительно отправляем нижнюю кнопку НАПРЯМУЮ в чат пользователя (БЕЗ business_connection_id)
    # Благодаря этому Telegram рисует кнопку внизу экрана в бизнес-чатах!
    try:
        await bot.send_message(
            chat_id=chat_id,
            text="👇 <i>Ви у режимі прямого спілкування. Для повернення натисніть кнопку нижче:</i>",
            reply_markup=return_to_business_keyboard,
            parse_mode="HTML"
        )
    except Exception as e:
        logging.error(f"Помилка відправки нижньої кнопки: {e}")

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

# Регистрация
dp.business_message.register(handle_business_message)
dp.message.register(send_welcome, F.chat.type == "private", ~F.business_connection_id)

dp.callback_query.register(process_start_work, F.data == "start_work")
dp.callback_query.register(process_start_personal, F.data == "start_personal")
dp.callback_query.register(process_continue, F.data == "continue_flow")
dp.callback_query.register(process_bot, F.data == "topic_bot")
dp.callback_query.register(process_fx, F.data == "topic_fx")
dp.callback_query.register(process_fx_request, F.data == "fx_request")
dp.callback_query.register(process_fx_direct_login, F.data == "fx_direct_login")
dp.callback_query.register(process_direct_chat, F.data == "topic_direct")
dp.callback_query.register(process_manager, F.data == "topic_manager")
dp.callback_query.register(process_end_chat, F.data == "end_chat")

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
