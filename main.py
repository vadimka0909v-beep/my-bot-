import os
import asyncio
import logging
from aiogram import Bot, Dispatcher, types, F
from aiogram.enums import ChatAction
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiohttp import web

# Логирование для Render
logging.basicConfig(level=logging.INFO)

TOKEN = "8957978373:AAFLVegJcAi8Cuq3SqMmXk9Q4SOSJ8TgzsY"
MY_PHONE_NUMBER = "+380632873008" 
MY_CHAT_ID = 8980459481  # ⚠️ ВСТАВЬТЕ СУДА ВАШ TELEGRAM ID

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Множество для хранения ID активных личных чатов (где бот молчит)
active_direct_chats = set()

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

back_inline_keyboard = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Главное меню", callback_data="continue_flow")]
    ]
)

# =========================================================
# УНИВЕРСАЛЬНАЯ ОТПРАВКА С TYPING ЭФФЕКТОМ
# =========================================================

async def send_response(message: types.Message, text: str, reply_markup=None, parse_mode=None):
    try:
        if hasattr(message, 'business_connection_id') and message.business_connection_id:
            await bot.send_chat_action(
                chat_id=message.chat.id, 
                action=ChatAction.TYPING, 
                business_connection_id=message.business_connection_id
            )
            await asyncio.sleep(1)
            
            await bot.send_message(
                chat_id=message.chat.id,
                text=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                business_connection_id=message.business_connection_id
            )
        else:
            await bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
            await asyncio.sleep(1)
            await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception as e:
        logging.error(f"Ошибка отправки: {e}")

# =========================================================
# ЛОГИКА УПРАВЛЕНИЯ ЧАТАМИ И ТРИГГЕРЫ
# =========================================================

async def send_welcome(message: types.Message):
    # 1. ЕСЛИ ПИШЕТЕ ВЫ (Владелец)
    if message.from_user.id == MY_CHAT_ID:
        
        # КОМАНДА ВЫХОДА ИЗ ЧАТА (отправка символа *)
        if message.text and message.text.strip() == "*":
            active_direct_chats.discard(message.chat.id)

            # Системное уведомление о выходе + кнопка возврата в Главное меню
            system_exit_text = (
                "```\n🔴 [SYSTEM]: Vadim left the chat.\n```\n"
                "Спасибо за разговор! 👋 Если появятся новые вопросы — воспользуйтесь меню ниже:"
            )
            
            await send_response(
                message, 
                system_exit_text, 
                reply_markup=back_inline_keyboard,
                parse_mode="MarkdownV2"
            )
            return

        # ПЕРВОЕ СООБЩЕНИЕ ВЛАДЕЛЬЦА В ЧАТ (Авто-вход в режим ручного общения)
        if message.chat.id not in active_direct_chats:
            active_direct_chats.add(message.chat.id)
            
            system_join_text = "```\n🟢 [SYSTEM]: Vadim joined the chat.\n```"
            
            await send_response(
                message, 
                system_join_text,
                parse_mode="MarkdownV2"
            )
        return

    # 2. ЕСЛИ ПИШЕТ КЛИЕНТ (И чат находится в режиме ручного диалога с вами)
    if message.chat.id in active_direct_chats:
        return

    # 3. ОБЫЧНАЯ РАБОТА БОТА (Автоответчик для новых/свободных чатов)
    logging.info(f"Входящий запрос от {message.from_user.id}: {message.text}")
    await send_response(
        message, 
        "Здравствуйте! 👋 Вы хотите со мной поговорить?", 
        reply_markup=start_inline_keyboard
    )

# =========================================================
# ОБРАБОТКА КНОПОК
# =========================================================

async def process_yes(callback: types.CallbackQuery):
    await callback.answer("🟢 Сессия активирована!")
    await callback.message.edit_text(
        "🔄 Авторизация сессии...\n"
        "🟢 Идентификация успешно завершена!\n\n"
        "Доступ к системе открыт. Выберите действие для продолжения:",
        reply_markup=continue_inline_keyboard
    )

async def process_continue(callback: types.CallbackQuery):
    active_direct_chats.discard(callback.message.chat.id)
    await callback.answer("⚡️ Загрузка направлений...")
    await callback.message.edit_text(
        "Отлично! 😎 Что именно вас интересует?",
        reply_markup=topics_inline_keyboard
    )

async def process_bot(callback: types.CallbackQuery):
    await callback.answer("🤖 Разработка ботов")
    await callback.message.edit_text(
        "Супер! 🎯 Напишите ниже максимально детально ваш вопрос по разработке бота, "
        "и я обязательно отвечу вам в ближайшее время!",
        reply_markup=back_inline_keyboard
    )

async def process_fx(callback: types.CallbackQuery):
    await callback.answer("📊 Сервер FX")
    await callback.message.edit_text(
        "Отлично! 🎯 Напишите ваш вопрос по поводу сервера FX Funded, "
        "и я отвечу вам в ближайшее время!",
        reply_markup=back_inline_keyboard
    )

async def process_direct_chat(callback: types.CallbackQuery):
    user_info = f"@{callback.from_user.username}" if callback.from_user.username else f"ID {callback.from_user.id}"
    
    try:
        await bot.send_message(
            MY_CHAT_ID, 
            f"🚨 **ВЫЗОВ В ЧАТ!**\nПользователь {user_info} хочет пообщаться напрямую!"
        )
    except Exception as e:
        logging.error(f"Ошибка уведомления админа: {e}")

    await callback.answer("🚨 Сигнал отправлен!")
    await callback.message.edit_text(
        "Отлично! Я передал сигнал. Подключаюсь к диалогу и отвечу вам прямо сюда в ближайшие минуты! ✍️",
        reply_markup=back_inline_keyboard
    )

async def process_manager(callback: types.CallbackQuery):
    await callback.answer("📞 Контакты")
    await callback.message.edit_text(
        f"Номер менеджера: {MY_PHONE_NUMBER}\nЖдём звонка! 📞",
        reply_markup=back_inline_keyboard
    )

async def process_end_chat(callback: types.CallbackQuery):
    active_direct_chats.discard(callback.message.chat.id)
    await callback.answer("👋 Чат закрыт")
    await callback.message.edit_text("Чат завершен. Если потребуется помощь — просто напишите! 👋")

# =========================================================
# РЕГИСТРАЦИЯ ХЭНДЛЕРОВ И ВЕБ-СЕРВЕР DEDICATED FOR RENDER
# =========================================================

dp.message.register(send_welcome, F.text)
dp.business_message.register(send_welcome, F.text)

dp.callback_query.register(process_yes, F.data == "yes_start")
dp.callback_query.register(process_continue, F.data == "continue_flow")
dp.callback_query.register(process_bot, F.data == "topic_bot")
dp.callback_query.register(process_fx, F.data == "topic_fx")
dp.callback_query.register(process_direct_chat, F.data == "topic_direct")
dp.callback_query.register(process_manager, F.data == "topic_manager")
dp.callback_query.register(process_end_chat, F.data == "end_chat")

async def handle(request):
    return web.Response(text="Bot is LIVE")

async def main():
    app = web.Application()
    app.router.add_get("/", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
