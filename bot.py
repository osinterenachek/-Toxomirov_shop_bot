import asyncio
import os
from pathlib import Path

from aiohttp import web
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    WebAppInfo,
)

import db

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {9132148438, 9142493271}
WEBAPP_URL = os.getenv("WEBAPP_URL", "").rstrip("/")
PORT = int(os.getenv("PORT", "8080"))

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)


class AddNumberFSM(StatesGroup):
    phone = State()
    email = State()
    price = State()


class ReplyCodeFSM(StatesGroup):
    waiting_code = State()


def main_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text="🛒 Открыть магазин",
                web_app=WebAppInfo(url=WEBAPP_URL),
            )
        ],
        [
            InlineKeyboardButton(text="👨‍💻 Админ 1", url="tg://user?id=9132148438"),
            InlineKeyboardButton(text="👨‍💻 Админ 2", url="tg://user?id=9142493271"),
        ],
    ]
    if user_id in ADMIN_IDS:
        rows.append([InlineKeyboardButton(text="➕ Добавить номер", callback_data="admin:add")])
        rows.append([InlineKeyboardButton(text="🎁 Вывод денег (подарками)", callback_data="admin:withdraw")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def notify_admins(text: str, reply_markup: InlineKeyboardMarkup | None = None, parse_mode: str | None = None) -> None:
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup, parse_mode=parse_mode)
        except Exception:
            pass


@router.message(Command("start", "admin"))
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = "Добро пожаловать! Нажмите кнопку ниже, чтобы выбрать и купить номер за Telegram Stars ⭐."
    if message.from_user and message.from_user.id in ADMIN_IDS:
        text += "\n\n👑 Вы вошли как администратор."
    await message.answer(text, reply_markup=main_keyboard(message.from_user.id))


@router.callback_query(F.data == "admin:add")
async def admin_add_start(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AddNumberFSM.phone)
    await callback.message.answer("📱 Введите номер телефона (например, +79991234567):")
    await callback.answer()


@router.message(AddNumberFSM.phone)
async def admin_add_phone(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.update_data(phone=message.text.strip())
    await state.set_state(AddNumberFSM.email)
    await message.answer("📧 Введите email, привязанный к аккаунту:")


@router.message(AddNumberFSM.email)
async def admin_add_email(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.update_data(email=message.text.strip())
    await state.set_state(AddNumberFSM.price)
    await message.answer("⭐ Введите цену в звёздах (целое число, например 50):")


@router.message(AddNumberFSM.price)
async def admin_add_price(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Введите положительное целое число (например, 50):")
        return

    data = await state.get_data()
    price = int(raw)
    account_id = db.add_account(data["phone"], data["email"], price)
    await state.clear()

    await message.answer(
        f"✅ Номер добавлен в витрину Mini App!\n\n"
        f"ID: {account_id}\n"
        f"📱 Номер: {data['phone']} (скрыт до покупки)\n"
        f"📧 Email: {data['email']}\n"
        f"⭐ Цена: {price} Stars",
        reply_markup=main_keyboard(message.from_user.id),
    )


@router.callback_query(F.data == "admin:withdraw")
async def admin_withdraw(callback: CallbackQuery) -> None:
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Нет доступа", show_alert=True)
        return

    await callback.answer("Проверяю баланс...")

    try:
        balance_obj = await bot.get_my_star_balance()
        balance = balance_obj.amount
        gifts_obj = await bot.get_available_gifts()
        available = sorted(
            [g for g in gifts_obj.gifts if g.remaining_count is None or g.remaining_count > 0],
            key=lambda g: g.star_count,
            reverse=True,
        )
    except Exception as e:
        await callback.message.answer(f"Ошибка при получении баланса/подарков: {e}")
        return

    if not available:
        await callback.message.answer("Сейчас нет доступных подарков для отправки.")
        return

    min_price = available[-1].star_count
    if balance < min_price:
        await callback.message.answer(
            f"💰 Баланс бота: {balance} ⭐.\n"
            f"Самый дешёвый подарок стоит {min_price} ⭐ — пока недостаточно звёзд."
        )
        return

    sent_count = 0
    spent = 0
    target_id = callback.from_user.id

    while balance >= min_price:
        gift_to_send = next((g for g in available if g.star_count <= balance), None)
        if not gift_to_send:
            break
        try:
            await bot.send_gift(user_id=target_id, gift_id=gift_to_send.id)
            balance -= gift_to_send.star_count
            spent += gift_to_send.star_count
            sent_count += 1
        except Exception as e:
            await callback.message.answer(
                f"⚠️ Отправка прервана после {sent_count} подарков: {e}\n"
                f"Остаток баланса: {balance} ⭐"
            )
            return

    await callback.message.answer(
        f"🎁 Готово! Отправлено подарков: {sent_count} шт.\n"
        f"💸 Потрачено: {spent} ⭐\n"
        f"💰 Остаток на балансе бота: {balance} ⭐"
    )


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
    payload = pre_checkout_query.invoice_payload
    if not payload.startswith("acc_"):
        await pre_checkout_query.answer(ok=False, error_message="Некорректный заказ")
        return

    account_id = int(payload.split("_")[1])
    account = db.get_account_by_id(account_id)
    if not account or account["is_sold"] == 1:
        await pre_checkout_query.answer(ok=False, error_message="Упс! Этот номер уже купили.")
        return

    await pre_checkout_query.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message) -> None:
    payload = message.successful_payment.invoice_payload
    account_id = int(payload.split("_")[1])
    sold = db.mark_as_sold(account_id, message.from_user.id)

    if not sold:
        await message.answer("⚠️ Оплата прошла, но товар уже был выкуплен. Свяжитесь с администратором.")
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📩 Получить код", callback_data=f"req_code:{sold['id']}")]
        ]
    )

    await message.answer(
        f"🎉 Спасибо за покупку!\n\n"
        f"📱 Номер: `{sold['phone']}`\n"
        f"📧 Email: `{sold['email']}`\n\n"
        f"Введите этот номер при входе в Telegram, затем нажмите кнопку ниже или напишите «Код».",
        parse_mode="Markdown",
        reply_markup=kb,
    )

    await notify_admins(
        f"🔔 Новая продажа за {sold['price']} ⭐!\n"
        f"Покупатель: {message.from_user.id}\n"
        f"Номер: {sold['phone']}"
    )


@router.callback_query(F.data.startswith("req_code:"))
async def buyer_request_code(callback: CallbackQuery) -> None:
    account_id = int(callback.data.split(":")[1])
    account = db.get_account_by_id(account_id)

    if not account or account["buyer_id"] != callback.from_user.id:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    await callback.answer("Запрос отправлен!")
    await callback.message.answer("⏳ Запрос отправлен! Ожидайте код — он придёт прямо сюда.")

    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✉️ Отправить код покупателю",
                    callback_data=f"send_code:{account_id}:{callback.from_user.id}",
                )
            ]
        ]
    )
    await notify_admins(
        f"🔑 Покупатель ({callback.from_user.id}) нажал «Получить код»!\n"
        f"📱 Номер: `{account['phone']}`\n"
        f"📧 Email: `{account['email']}`",
        reply_markup=admin_kb,
        parse_mode="Markdown",
    )


@router.callback_query(F.data.startswith("send_code:"))
async def admin_start_send_code(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Нет доступа", show_alert=True)
        return

    _, account_id, buyer_id = callback.data.split(":")
    await state.update_data(account_id=int(account_id), buyer_id=int(buyer_id))
    await state.set_state(ReplyCodeFSM.waiting_code)
    await callback.message.answer("✍️ Напишите код для покупателя (он сразу получит его в чат):")
    await callback.answer()


@router.message(ReplyCodeFSM.waiting_code)
async def admin_finish_send_code(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in ADMIN_IDS:
        return

    data = await state.get_data()
    buyer_id = data["buyer_id"]
    code_text = (message.text or "").strip()

    await bot.send_message(
        buyer_id,
        f"🔑 Ваш код для входа: `{code_text}`",
        parse_mode="Markdown",
    )
    await state.clear()
    await message.answer("✅ Код успешно отправлен покупателю!")


@router.message(F.text)
async def buyer_text_request_code(message: Message) -> None:
    if not message.from_user or message.from_user.id in ADMIN_IDS:
        return

    orders = db.get_user_orders(message.from_user.id)
    if not orders:
        await message.answer("Нажмите /start и выберите номер в магазине.")
        return

    latest = orders[0]
    await message.answer("⏳ Запрос отправлен! Ожидайте код — он придёт прямо сюда.")

    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✉️ Отправить код покупателю",
                    callback_data=f"send_code:{latest['id']}:{message.from_user.id}",
                )
            ]
        ]
    )
    await notify_admins(
        f"🔑 Покупатель ({message.from_user.id}) написал: «{message.text}»\n"
        f"📱 Номер: `{latest['phone']}`\n"
        f"📧 Email: `{latest['email']}`",
        reply_markup=admin_kb,
        parse_mode="Markdown",
    )


async def handle_index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(Path(__file__).parent / "webapp" / "index.html")


async def handle_items(request: web.Request) -> web.Response:
    raw = db.get_available_accounts()
    safe_items = [
        {"id": it["id"], "prefix": it["phone"][:5], "price": it["price"]}
        for it in raw
    ]
    return web.json_response(safe_items)


async def handle_orders(request: web.Request) -> web.Response:
    user_id = int(request.query.get("user_id", "0") or 0)
    if not user_id:
        return web.json_response([])
    return web.json_response(db.get_user_orders(user_id))


async def handle_create_invoice(request: web.Request) -> web.Response:
    body = await request.json()
    item_id = int(body.get("item_id", 0))
    account = db.get_account_by_id(item_id)

    if not account or account["is_sold"] == 1:
        return web.json_response({"error": "Номер уже продан"}, status=400)

    invoice_link = await bot.create_invoice_link(
        title="Аккаунт Telegram",
        description="Физический номер + привязанный email (откроется после оплаты)",
        payload=f"acc_{account['id']}",
        currency="XTR",
        prices=[LabeledPrice(label="Оплата звёздами", amount=account["price"])],
    )
    return web.json_response({"invoice_link": invoice_link})


async def main() -> None:
    db.init_db()

    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/items", handle_items)
    app.router.add_get("/api/orders", handle_orders)
    app.router.add_post("/api/create_invoice", handle_create_invoice)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    print(f"Mini App запущен на порту {PORT}")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
