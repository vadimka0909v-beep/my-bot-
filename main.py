import asyncio
import logging
from aiogram import Bot, Dispatcher, F, types
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

API_TOKEN = '8957978373:AAFMHrwSoSsK8nCssHNLHJobUZKpakGV3gc'

logging.basicConfig(level=logging.INFO)
bot = Bot(token=API_TOKEN)
dp = Dispatcher()


def get_main_keyboard():
  kb = [
      [
          InlineKeyboardButton(
              text='📊 Quant & Algo Stack', callback_data='btn_stack'
          )
      ],
      [
          InlineKeyboardButton(
              text='📈 Prop Trading & Forex', callback_data='btn_prop'
          )
      ],
      [
          InlineKeyboardButton(
              text='⚙️ Заказать бота / Индикатор', callback_data='btn_order'
          )
      ],
      [
          InlineKeyboardButton(
              text='📍 Локация и офис', callback_data='btn_office'
          )
      ],
  ]
  return InlineKeyboardMarkup(inline_keyboard=kb)


@dp.business_message()
async def handle_business_message(message: types.Message):
  await message.answer(
      'Привет! На связи автоматический ассистент Вадима.\n\n'
      'Вадим — **Funded Trader & Quant Developer**. Занимается бэктестингом,'
      ' алгоритмической торговлей и разработкой скриптов (Python/Pine'
      ' Script).\n\n'
      'Выберите интересующий раздел ниже:',
      reply_markup=get_main_keyboard(),
      parse_mode='Markdown',
  )


@dp.callback_query(F.data.startswith('btn_'))
async def process_callbacks(callback: types.CallbackQuery):
  if callback.data == 'btn_stack':
    text = (
        '💻 **Технический стек:**\n• Python (aiogram, pandas)\n• Pine Script'
        ' (TradingView)\n• Backtesting & Data Analysis'
    )
  elif callback.data == 'btn_prop':
    text = (
        '📈 **Trading & Forex:**\n• Quant Analysis & Prop Capital\n• Рынки:'
        ' Forex & Crypto'
    )
  elif callback.data == 'btn_order':
    text = (
        '⚙️ **Заказ:** Напишите ТЗ прямо в этот чат, Вадим ответит при первой'
        ' возможности.'
    )
  elif callback.data == 'btn_office':
    text = '📍 **Локация:** БЦ «Optima Plaza», Львов | Братислава'

  await callback.message.answer(
      text, parse_mode='Markdown', reply_markup=get_main_keyboard()
  )
  await callback.answer()


async def main():
  await dp.start_polling(bot)


if __name__ == '__main__':
  asyncio.run(main())
