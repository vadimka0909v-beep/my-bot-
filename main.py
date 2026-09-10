import os
import asyncio
import logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.enums import ChatAction
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web

logging.basicConfig(level=logging.INFO)

TOKEN = "8957978373:AAFLVegJcAi8Cuq3SqMmXk9Q4SOSJ8TgzsY"
MY_PHONE_NUMBER = "+380632873008" 
MY_CHAT_ID = 8980459481  # ⚠️ УКАЖИТЕ ВАШ TELEGRAM ID
DISCORD_LINK = "https://discord.gg/your_link_here"  # ⚠️ ВСТАВЬТЕ ВАШУ ССЫЛКУ НА DISCORD

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

active_direct_chats = set()
pinned_system_messages = {}

# Определение состояний FSM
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
# БЕЗОПАСНАЯ ОТПРАВКА
# =========================================================

async def safe_send(message: types.Message, text: str, reply_markup=None, parse_mode=None):
    try:
        biz_id = getattr(message, 'business_connection_id', None)
        if biz_id:
            try:
                await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING, business_connection_id=biz_id)
            except Exception:
                pass
            return await bot.send_message(
                chat_id=message.chat.id,
                text=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                business_connection_id=biz_id
            )
        else:
            try:
                await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
            except Exception:
                pass
            return await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception as e:
        logging.error(f"Ошибка в safe_send: {e}")
        return None

# =========================================================
# ОБРАБОТКА ДЕЙСТВИЙ ВЛАДЕЛЬЦА И ВХОДЯЩИХ
# =========================================================

async def handle_owner_action(message: types.Message):
    try:
        clean_text = message.text.strip().lower() if message.text else ""

        if clean_text in ["*", "stop", "off", ".off", "/stop"]:
            active_direct_chats.discard(message.chat.id)

            if message.chat.id in pinned_system_messages:
                try:
                    msg_id = pinned_system_messages.pop(message.chat.id)
                    await bot.unpin_chat_message(
                        chat_id=message.chat.id,
                        message_id=msg_id,
                        business_connection_id=getattr(message, 'business_connection_id', None)
                    )
                except Exception:
                    pass

            system_exit_text = (
                "> 🔴 **[SYSTEM STATUS]**\n"
                "> `MANAGER: Vadim left the chat`\n\n"
                "Спасибо за разговор! 👋 Если появятся новые вопросы — воспользуйтесь меню ниже:"
            )
            await safe_send(message, system_exit_text, reply_markup=back_inline_keyboard, parse_mode="Markdown")
            return

        if message.chat.id not in active_direct_chats:
            active_direct_chats.add(message.chat.id)
            
            system_join_text = (
                "> 🟢 **[SYSTEM STATUS]**\n"
                "> `MANAGER: Vadim is now connected`"
            )
            sent_msg = await safe_send(message, system_join_text, parse_mode="Markdown")

            if sent_msg:
                try:
                    pinned_system_messages[message.chat.id] = sent_msg.message_id
                    await bot.pin_chat_message(
                        chat_id=message.chat.id,
                        message_id=sent_msg.message_id,
                        disable_notification=True,
                        business_connection_id=getattr(message, 'business_connection_id', None)
                    )
                except Exception:
                    pass
    except Exception as e:
        logging.error(f"Ошибка в handle_owner_action: {e}")

async def send_welcome(message: types.Message, state: FSMContext):
    try:
        # Проверяем, не находится ли пользователь в состоянии авторизации
        current_state = await state.get_state()
        if current_state == AuthState.waiting_for_key.state:
            await process_auth_input(message, state)
            return

        is_business = hasattr(message, 'business_connection_id') and message.business_connection_id
        is_owner = (message.from_user and message.from_user.id == MY_CHAT_ID)

        if is_business:
            if is_owner or getattr(message, 'is_outgoing', False):
                await handle_owner_action(message)
                return
        elif is_owner:
            await handle_owner_action(message)
            return

        if message.chat.id in active_direct_chats:
            return

        await safe_send(
            message, 
            "Здравствуйте! 👋 Вы хотите со мной поговорить?", 
            reply_markup=start_inline_keyboard
        )
    except Exception as e:
        logging.error(f"Ошибка в send_welcome: {e}")

# =========================================================
# ОБРАБОТКА АВТОРИЗАЦИИ (ПРОВЕРКА ВВОДА)
# =========================================================

async def process_auth_input(message: types.Message, state: FSMContext):
    user_input = message.text.strip() if message.text else ""
    await state.clear()  # Сбрасываем состояние после ввода

    if user_input.lower() == "qwerty17":
        await safe_send(
            message,
            "🎉 **ДОСТУП ПОДТВЕРЖДЁН!**\n"
            "Добро пожаловать в закрытое комьюнити.\n"
            "Персональная ссылка на Discord-сервер активирована:",
            reply_markup=discord_keyboard,
            parse_mode="Markdown"
        )
    else:
        await safe_send(
            message,
            "❌ **ОШИБКА ДОСТУПА**\n"
            "Введены неверные данные или ID отсутствует в базе.\n"
            "Попробуйте ввести данные ещё раз или свяжитесь с поддержкой:",
            reply_markup=fx_retry_keyboard,
            parse_mode="Markdown"
        )

# =========================================================
# ОБРАБОТКА КНОПОК (CALLBACK)
# =========================================================

async def safe_callback_handle(callback: types.CallbackQuery, handler_func, state: FSMContext):
    try:
        await handler_func(callback, state)
    except Exception as e:
        logging.error(f"Ошибка Callback: {e}")
        try:
            await callback.answer()
        except Exception:
            pass

async def process_yes(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer("🟢 Сессия активирована!")
    await cb.message.edit_text(
        "🔄 Авторизация сессии...\n🟢 Идентификация успешно завершена!\n\nДоступ к системе открыт. Выберите действие:",
        reply_markup=continue_inline_keyboard
    )

async def process_continue(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    active_direct_chats.discard(cb.message.chat.id)
    await cb.answer("⚡️ Загрузка...")
    await cb.message.edit_text("Отлично! 😎 Что именно вас интересует?", reply_markup=topics_inline_keyboard)

async def process_bot(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer("🤖 Разработка ботов")
    await cb.message.edit_text("Супер! 🎯 Напишите ваш вопрос по разработке бота ниже:", reply_markup=back_inline_keyboard)

async def process_fx(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer("📊 Сервер FX")
    await cb.message.edit_text(
        "📊 Закрытая инфраструктура FX Funded.\n"
        "Выберите необходимое действие:",
        reply_markup=fx_menu_keyboard
    )

async def process_fx_request(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    user_info = f"@{cb.from_user.username}" if cb.from_user.username else f"ID {cb.from_user.id}"
    try:
        await bot.send_message(
            MY_CHAT_ID, 
            f"🚨 **ЗАЯВКА НА СЕРВЕР FX!**\nПользователь {user_info} подал заявку на доступ к серверу!"
        )
    except Exception:
        pass
    await cb.answer("✅ Заявка подана!")
    await cb.message.edit_text(
        "✅ Заявка успешно подана!\n"
        "Ожидайте, менеджер свяжется с вами в ближайшее время для выдачи доступа.",
        reply_markup=back_inline_keyboard
    )

async def process_fx_direct_login(cb: types.CallbackQuery, state: FSMContext):
    await state.set_state(AuthState.waiting_for_key)
    await cb.answer("🔒 Авторизация")
    await cb.message.edit_text(
        "🔒 **АВТОРИЗАЦИЯ ДОСТУПА**\n"
        "Введите ваш персональный ID или ответ на контрольный вопрос below:\n\n"
        "> ❓ 2+2?",
        reply_markup=fx_auth_keyboard,
        parse_mode="Markdown"
    )

async def process_direct_chat(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    user_info = f"@{cb.from_user.username}" if cb.from_user.username else f"ID {cb.from_user.id}"
    try:
        await bot.send_message(MY_CHAT_ID, f"🚨 **ВЫЗОВ В ЧАТ!**\nПользователь {user_info} хочет пообщаться напрямую!")
    except Exception:
        pass
    await cb.answer("🚨 Сигнал отправлен!")
    await cb.message.edit_text("Отлично! Я передал сигнал. Подключаюсь к диалогу! ✍️", reply_markup=back_inline_keyboard)

async def process_manager(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer("📞 Контакты")
    await cb.message.edit_text(f"Номер менеджера: {MY_PHONE_NUMBER}\nЖдём звонка! 📞", reply_markup=back_inline_keyboard)

async def process_end_chat(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    active_direct_chats.discard(cb.message.chat.id)
    await cb.answer("👋 Чат закрыт")
    await cb.message.edit_text("Чат завершен. Если потребуется помощь — просто напишите! 👋")

# =========================================================
# РЕГИСТРАЦИЯ ХЭНДЛЕРОВ
# =========================================================

dp.message.register(send_welcome, F.text)
dp.business_message.register(send_welcome, F.text)

dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_yes, s), F.data == "yes_start")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_continue, s), F.data == "continue_flow")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_bot, s), F.data == "topic_bot")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_fx, s), F.data == "topic_fx")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_fx_request, s), F.data == "fx_request")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_fx_direct_login, s), F.data == "fx_direct_login")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_direct_chat, s), F.data == "topic_direct")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_manager, s), F.data == "topic_manager")
dp.callback_query.register(lambda c, s: safe_callback_handle(c, process_end_chat, s), F.data == "end_chat")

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
