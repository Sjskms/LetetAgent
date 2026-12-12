from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import bot_config
from keyboard.admin_kb import referral_menu_kb

from . import is_admin
from .states import AdminState
from .texts import referral_menu_text

router = Router()


@router.callback_query(F.data.startswith("admref:"))
async def adm_referral_actions(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    parts = call.data.split(":")
    action = parts[1]

    if action == "toggle_sys":
        cur = bool(bot_config.get("referral_enabled", True))
        s = await bot_config.set("referral_enabled", not cur)
        await call.message.edit_text(referral_menu_text(s), reply_markup=referral_menu_kb(s), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_lvl" and len(parts) > 2:
        lvl = parts[2]
        s = await bot_config.toggle_referral_level(lvl)
        await call.message.edit_text(referral_menu_text(s), reply_markup=referral_menu_kb(s), parse_mode="HTML")
        await call.answer(f"Уровень {lvl} обновлён")
        return

    if action == "pct" and len(parts) > 2:
        lvl = parts[2]
        await state.set_state(AdminState.edit_ref_percent)
        await state.update_data(ref_level=lvl)
        await call.message.answer(f"Введите процент начисления для {lvl}-го уровня (например: 10 или 2.5, или /cancel):")
        await call.answer()
        return

    await call.answer()


@router.message(AdminState.edit_ref_percent, ~F.text.startswith("/"))
async def save_ref_percent(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        pct = float((message.text or "").strip().replace(",", "."))
        if not 0 <= pct <= 100:
            raise ValueError()
    except ValueError:
        await message.answer("Введите процент от 0 до 100:")
        return

    data = await state.get_data()
    lvl = str(data.get("ref_level", "1"))
    s = await bot_config.set_referral_percent(lvl, pct)
    await state.clear()
    await message.answer(
        referral_menu_text(s),
        parse_mode="HTML",
        reply_markup=referral_menu_kb(s),
    )