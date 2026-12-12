from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from data.database import Database
from Payment.common import fmt_price
from keyboard.admin_kb import admin_kb, balance_user_kb

from . import is_admin
from .states import AdminState
from .texts import balance_user_text

router = Router()


@router.message(AdminState.balance_user, ~F.text.startswith("/"))
async def balance_find_user(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    raw = (message.text or "").strip()
    if not raw:
        await message.answer("Введите ID пользователя или @username (или /cancel):")
        return

    if raw.lstrip("-").isdigit():
        row = await db.get_user(int(raw))
    else:
        row = await db.get_user_by_username(raw)

    if not row:
        await message.answer("❌ Пользователь не найден в базе. Проверьте ID/@username и попробуйте снова (или /cancel):")
        return

    await state.clear()
    await message.answer(
        balance_user_text(row),
        reply_markup=balance_user_kb(row["user_id"]),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("admbal:"))
async def balance_choose_mode(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    parts = call.data.split(":")
    if len(parts) < 3:
        await call.answer("Некорректный запрос.", show_alert=True)
        return

    mode = parts[1]
    try:
        uid = int(parts[2])
    except ValueError:
        await call.answer("Некорректный ID.", show_alert=True)
        return

    row = await db.get_user(uid)
    if not row:
        await call.answer("Пользователь не найден.", show_alert=True)
        return

    if mode in ("credit_add", "credit_sub", "credit_set"):
        try:
            if mode == "credit_add":
                new_val = await db.add_reveal_credits(uid, 1)
                msg = f"✅ +1 кредит. Теперь: <b>{new_val}</b>"
            elif mode == "credit_sub":
                new_val = await db.add_reveal_credits(uid, -1)
                msg = f"✅ -1 кредит. Теперь: <b>{new_val}</b>"
            else:
                new_val = await db.set_reveal_credits(uid, 0)
                msg = f"✅ Кредиты сброшены: <b>{new_val}</b>"
        except ValueError as e:
            await call.answer(str(e), show_alert=True)
            return

        row = await db.get_user(uid)
        await call.message.edit_text(
            msg + "\n\n" + balance_user_text(row),
            reply_markup=balance_user_kb(uid),
            parse_mode="HTML",
        )
        await call.answer("Сохранено")
        return

    if mode not in ("add", "sub", "set"):
        await call.answer("Неизвестный режим.", show_alert=True)
        return

    await state.set_state(AdminState.balance_amount)
    await state.update_data(bal_uid=uid, bal_mode=mode)

    cur = fmt_price(row["balance"])
    prompts = {
        "add": f"➕ Введите сумму в ₽, которую нужно <b>добавить</b> к балансу {uid} (сейчас: <b>{cur} ₽</b>):",
        "sub": f"➖ Введите сумму в ₽, на которую нужно <b>убавить</b> баланс {uid} (сейчас: <b>{cur} ₽</b>):",
        "set": f"📝 Введите новый баланс в ₽, который нужно <b>присвоить</b> пользователю {uid} (сейчас: <b>{cur} ₽</b>):",
    }
    await call.message.answer(prompts[mode] + "\n\nДля отмены: /cancel", parse_mode="HTML")
    await call.answer()


@router.message(AdminState.balance_amount, ~F.text.startswith("/"))
async def balance_apply_amount(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    data = await state.get_data()
    uid = data.get("bal_uid")
    mode = data.get("bal_mode")
    if not uid or mode not in ("add", "sub", "set"):
        await state.clear()
        await message.answer("Сессия истекла.")
        return

    try:
        amount = float((message.text or "").strip().replace(",", "."))
    except ValueError:
        await message.answer("Введите корректное число (например: 100 или 50.5):")
        return

    try:
        old_bal, new_bal = await db.adjust_balance(int(uid), mode, amount)
    except ValueError as e:
        await message.answer(f"❌ {e} Попробуйте ещё раз или /cancel:")
        return

    await state.clear()
    row = await db.get_user(int(uid))
    mode_names = {"add": "Добавление", "sub": "Списание", "set": "Присвоение"}
    await message.answer(
        f"✅ <b>{mode_names[mode]} баланса выполнено!</b>\n"
        f"Было: <b>{fmt_price(old_bal)} ₽</b> → Стало: <b>{fmt_price(new_bal)} ₽</b>\n\n"
        + (balance_user_text(row) if row else ""),
        reply_markup=balance_user_kb(int(uid)) if row else admin_kb(),
        parse_mode="HTML",
    )