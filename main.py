import os
import asyncio
import logging
from html import escape
from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("❌ ОШИБКА: Не задана переменная окружения BOT_TOKEN на сервере!")

MY_PHONE_NUMBER = "+380632873008" 
MY_CHAT_ID = 8980459481  # ⚠️ ОБЯЗАТЕЛЬНО ВПИШИТЕ СВОЙ TELEGRAM ID ЧИСЛОМ!
DISCORD_LINK = "https://discord.gg/your_link_here"

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

welcomed_business_users = set()
active_managers = set() # Множество активных подключений менеджера к чатам

class AuthState(StatesGroup):
    waiting_for_key = State()

# =========================================================
# КЛАВИАТУРЫ
# =========================================================

start_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="🟢 Да", callback_data="yes_start"),
            InlineKeyboardButton(text="🟢 Дааа 😏", callback_data="yes_start")
        ]
    ]
)

continue_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [
            InlineKeyboardButton(text="⚡️ Продолжить", callback_data="continue_flow"),
            InlineKeyboardButton(text="❌ Завершить чат", callback_data="end_chat")
        ]
    ]
)

topics_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🤖 Бот под заказ [🔥 Популярное]", callback_data="topic_bot")],
        [InlineKeyboardButton(text="📊 Сервер FX Funded [🟢 Онлайн]", callback_data="topic_fx")],
        [InlineKeyboardButton(text="💬 Связь напрямую [⚡️ Быстрый ответ]", callback_data="topic_direct")],
        [InlineKeyboardButton(text="📞 Связь с менеджером [⏳ Ожидание]", callback_data="topic_manager")],
        [InlineKeyboardButton(text="❌ Завершить диалог", callback_data="end_chat")]
    ]
)

fx_menu_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⚡️ Интересует доступ к серверу", callback_data="fx_request")],
        [InlineKeyboardButton(text="🗝 Прямой вход", callback_data="fx_direct_login")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="continue_flow")]
    ]
)

fx_auth_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="topic_fx")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="continue_flow")]
    ]
)

fx_retry_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Попробовать снова", callback_data="fx_direct_login")],
        [InlineKeyboardButton(text="📞 Связь с менеджером", callback_data="topic_manager")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="continue_flow")]
    ]
)

discord_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="👾 Войти в Discord", url=DISCORD_LINK)],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="continue_flow")]
    ]
)

back_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="continue_flow")]
    ]
)

# =========================================================
# БЕЗОПАСНОЕ РЕДАКТИРОВАНИЕ
# =========================================================

async def safe_cb_answer_and_edit(cb: types.CallbackQuery, text: str, reply_markup=None):
    try:
        await cb.answer()
    except Exception:
        pass
    
    if not cb.message:
        return

    biz_id = getattr(cb.message, 'business_connection_id', None)
    
    try:
        if biz_id:
            await bot.edit_message_text(
                text=text,
                chat_id=cb.message.chat.id,
                message_id=cb.message.message_id,
                business_connection_id=biz_id,
                reply_markup=reply_markup,
                parse_mode="HTML"
            )
        else:
            await cb.message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
    except Exception as e:
        logging.error(f"Ошибка редактирования: {e}")
        try:
            await bot.send_message(
                chat_id=cb.message.chat.id,
                text=text,
                reply_markup=reply_markup,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
        except Exception as err:
            logging.error(f"Критическая ошибка отправки: {err}")

# =========================================================
# ХЭНДЛЕРЫ СООБЩЕНИЙ
# =========================================================

async def send_welcome(message: types.Message, state: FSMContext):
    try:
        current_state = await state.get_state()
        if current_state == AuthState.waiting_for_key.state:
            user_input = message.text.strip() if message.text else ""
            await state.clear()
            if user_input.lower() == "qwerty17":
                await message.answer(
                    "🎉 <b>ДОСТУП ПОДТВЕРЖДЁН!</b>\nПерсональная ссылка активирована:",
                    reply_markup=discord_keyboard,
                    parse_mode="HTML"
                )
            else:
                await message.answer(
                    "❌ <b>ОШИБКА ДОСТУПА</b>\nНеверный пароль. Попробуйте еще раз:",
                    reply_markup=fx_retry_keyboard,
                    parse_mode="HTML"
                )
            return

        await message.answer(
            "Здравствуйте! 👋 Вы хотите со мной поговорить?", 
            reply_markup=start_inline_keyboard
        )
    except Exception as e:
        logging.error(f"Ошибка в send_welcome: {e}")

async def handle_business_message(message: types.Message, state: FSMContext):
    try:
        biz_id = getattr(message, 'business_connection_id', None)
        clean_text = message.text.strip().lower() if message.text else ""
        is_owner = (message.from_user and message.from_user.id == MY_CHAT_ID) or getattr(message, 'is_outgoing', False)

        # === ДОБАВЛЕНО: ПРОВЕРКА ПАРОЛЯ В БИЗНЕС-ЧАТЕ ===
        current_state = await state.get_state()
        if not is_owner and current_state == AuthState.waiting_for_key.state:
            user_input = message.text.strip() if message.text else ""
            await state.clear()
            if user_input.lower() == "qwerty17":
                await bot.send_message(
                    chat_id=message.chat.id,
                    text="🎉 <b>ДОСТУП ПОДТВЕРЖДЁН!</b>\nПерсональная ссылка активирована:",
                    reply_markup=discord_keyboard,
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            else:
                await bot.send_message(
                    chat_id=message.chat.id,
                    text="❌ <b>ОШИБКА ДОСТУПА</b>\nНеверный пароль. Попробуйте еще раз:",
                    reply_markup=fx_retry_keyboard,
                    parse_mode="HTML",
                    business_connection_id=biz_id
                )
            return
        # ================================================

        # Если владелец пишет звездочку или стоп — завершаем сеанс
        if is_owner and clean_text in ["*", "stop", "off", ".off", "/stop"]:
            welcomed_business_users.discard(message.chat.id)
            active_managers.discard(message.chat.id)
            sent_msg = await bot.send_message(
                chat_id=message.chat.id,
                text="🔴 <b>Диалог с менеджером завершен.</b>",
                reply_markup=back_inline_keyboard,
                parse_mode="HTML",
                business_connection_id=biz_id
            )
            try:
                await bot.pin_chat_message(chat_id=message.chat.id, message_id=sent_msg.message_id, business_connection_id=biz_id)
            except Exception:
                pass
            return

        # Если владелец написал в чат с клиентом впервые после заявки — считаем, что менеджер подключился
        if is_owner and message.chat.id not in active_managers:
            active_managers.add(message.chat.id)
            try:
                await message.delete() # Удаляем ваше техническое сообщение
            except Exception:
                pass
            
            connect_msg = await bot.send_message(
                chat_id=message.chat.id,
                text="🟢 <b>Менеджер подключился к диалогу и на связи!</b>",
                parse_mode="HTML",
                business_connection_id=biz_id
            )
            try:
                await bot.pin_chat_message(chat_id=message.chat.id, message_id=connect_msg.message_id, business_connection_id=biz_id)
            except Exception:
                pass
            return

        # Приветствие для нового клиента
        if not is_owner and message.chat.id not in welcomed_business_users:
            welcomed_business_users.add(message.chat.id)
            await bot.send_message(
                chat_id=message.chat.id,
                text="Здравствуйте! 👋 Вы хотите со мной поговорить?",
                reply_markup=start_inline_keyboard,
                business_connection_id=biz_id,
                parse_mode="HTML"
            )
    except Exception as e:
        logging.error(f"Ошибка в handle_business_message: {e}")

# =========================================================
# ОБРАБОТКА КНОПОК (CALLBACK)
# =========================================================

async def process_yes(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(
        cb,
        "🔄 Авторизация сессии...\n🟢 Идентификация успешно завершена!\n\nВыберите действие:",
        reply_markup=continue_inline_keyboard
    )

async def process_continue(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, "Отлично! 😎 Что именно вас интересует?", reply_markup=topics_inline_keyboard)

async def process_bot(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, "Супер! 🎯 Напишите ваш вопрос по разработке бота ниже:", reply_markup=back_inline_keyboard)

async def process_fx(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, "📊 Закрытая инфраструктура FX Funded.\nВыберите действие:", reply_markup=fx_menu_keyboard)

async def process_fx_request(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    user = cb.from_user
    safe_name = escape(user.full_name) if user.full_name else "Без имени"
    user_info = f"@{user.username}" if user.username else f"ID: {user.id} ({safe_name})"
    try:
        await bot.send_message(MY_CHAT_ID, f"🚨 <b>Заявка на сервер FX!</b>\nОт: {user_info}", parse_mode="HTML")
    except Exception:
        pass
    await safe_cb_answer_and_edit(cb, "✅ Заявка подана! Ожидайте ответа менеджера.", reply_markup=back_inline_keyboard)

async def process_fx_direct_login(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(AuthState.waiting_for_key)
    await safe_cb_answer_and_edit(
        cb,
        "🔒 <b>АВТОРИЗАЦИЯ ДОСТУПА</b>\nВведите секретный пароль для доступа к системе:",
        reply_markup=fx_auth_keyboard
    )

async def process_direct_chat(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    user = cb.from_user
    safe_name = escape(user.full_name) if user.full_name else "Без имени"
    user_info = f"@{user.username}" if user.username else f"ID: {user.id} ({safe_name})"
    try:
        await bot.send_message(MY_CHAT_ID, f"🚨 <b>Вызов в чат!</b>\nПользователь: {user_info} зовет на связь!", parse_mode="HTML")
    except Exception:
        pass
    await safe_cb_answer_and_edit(cb, "Отлично! Сигнал отправлен. Ожидайте связи! ✍️", reply_markup=back_inline_keyboard)

async def process_manager(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_cb_answer_and_edit(cb, f"Номер менеджера: {MY_PHONE_NUMBER}\nЖдём звонка! 📞", reply_markup=back_inline_keyboard)

async def process_end_chat(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message:
        welcomed_business_users.discard(cb.message.chat.id)
        active_managers.discard(cb.message.chat.id)
    await safe_cb_answer_and_edit(cb, "Чат завершен. Если потребуется помощь — просто напишите! 👋", reply_markup=back_inline_keyboard)

# =========================================================
# РЕГИСТРАЦИЯ ХЭНДЛЕРОВ
# =========================================================

dp.message.register(send_welcome, F.text)
dp.business_message.register(handle_business_message, F.text)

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
# ВЕБ-СЕРВЕР И ПОЛЛИНГ
# =========================================================

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is LIVE"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

async def start_bot_polling():
    while True:
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            logging.info("Успешный запуск Polling...")
            await dp.start_polling(
                bot, 
                allowed_updates=["message", "business_message", "callback_query"],
                handle_signals=False
            )
        except Exception as e:
            logging.error(f"Ошибка поллинга: {e}. Перезапуск через 5 сек...")
            await asyncio.sleep(5)

async def main():
    await asyncio.gather(
        start_web_server(),
        start_bot_polling()
    )

if __name__ == "__main__":
    asyncio.run(main())
