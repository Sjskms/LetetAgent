from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from emojis import tg_emoji
from config import bot_config
from data.database import Database
from handlers.user import render_rating
from Payment.common import fmt_price
from keyboard.admin_kb import (
    admin_kb,
    admin_back_kb,
    settings_kb,
    logging_menu_kb,
    payment_menu_kb,
    referral_menu_kb,
    complaints_list_kb,
)

from .states import AdminState
from .texts import settings_text, logging_menu_text, payment_menu_text, referral_menu_text

router = Router()


def is_admin(uid: int) -> bool:
    from . import is_admin as _is_admin
    return _is_admin(uid)


@router.message(Command("admin", "adm"))
async def admin_menu(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    pending = await db.count_pending_complaints()
    text = (
        f"{tg_emoji('stats', '📊')} <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\n"
        f"<i>Жалоб ожидают: {pending}</i>"
    )
    await message.answer(text, reply_markup=admin_kb(pending), parse_mode="HTML")


@router.message(StateFilter(AdminState), Command("cancel"))
async def admin_cancel(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    pending = await db.count_pending_complaints()
    await message.answer("Действие отменено.", reply_markup=admin_kb(pending))


@router.callback_query(F.data.startswith("adm:"))
async def admin_action(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    action = call.data.split(":", 1)[1]

    if action == "back":
        pending = await db.count_pending_complaints()
        await call.message.edit_text(
            f"{tg_emoji('stats', '📊')} <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\n<i>Жалоб ожидают: {pending}</i>",
            reply_markup=admin_kb(pending),
            parse_mode="HTML",
        )
    elif action == "settings":
        s = bot_config.all()
        await call.message.edit_text(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")
    elif action == "logging":
        s = bot_config.all()
        await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
    elif action == "payment":
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
    elif action == "referral":
        s = bot_config.all()
        await call.message.edit_text(referral_menu_text(s), reply_markup=referral_menu_kb(s), parse_mode="HTML")
    elif action == "stats":
        s = await db.stats()
        txt = (
            "📊 <b>Статистика пользователей</b>\n\n"
            f"Всего: <b>{s['total']}</b>\n"
            f"Сегодня: <b>{s['today']}</b>\n"
            f"За неделю: <b>{s['week']}</b>\n"
            f"За месяц: <b>{s['month']}</b>"
        )
        try:
            await call.message.edit_text(txt, reply_markup=admin_back_kb("adm:stats"), parse_mode="HTML")
        except Exception:
            pass
    elif action == "pay_stats":
        ps = await db.payment_stats()
        real_sum = float(ps.get("manual_sum", 0)) + float(ps.get("crypto_sum", 0)) + float(ps.get("yk_sum", 0))
        real_cnt = int(ps.get("manual_count", 0)) + int(ps.get("crypto_count", 0)) + int(ps.get("yk_count", 0))
        txt = f"""{tg_emoji('stats', '📈')} <b>ФИНАНСОВАЯ СТАТИСТИКА</b>
━━━━━━━━━━━━━━━━━━━━━━
{tg_emoji('bank', '🏦')} <b>Всего оплачено:</b> {ps['paid_count']} шт. на <b>{fmt_price(ps['paid_sum'])} ₽</b>
• Реальные деньги: {real_cnt} шт. ({fmt_price(real_sum)} ₽)

{tg_emoji('meshok', '💰')} <b>По периодам:</b>
▫️ Сегодня: <b>{ps['today_count']} шт.</b> / {fmt_price(ps['today_sum'])} ₽
▫️ За 7 дней: <b>{ps['week_count']} шт.</b> / {fmt_price(ps['week_sum'])} ₽
▫️ За 30 дней: <b>{ps['month_count']} шт.</b> / {fmt_price(ps['month_sum'])} ₽
━━━━━━━━━━━━━━━━━━━━━━

{tg_emoji('cac', '🪙')} <b>Способы оплаты:</b>
• Карта (ручная): <b>{ps['manual_count']}</b> ({fmt_price(ps['manual_sum'])} ₽)
• CryptoBot: <b>{ps['crypto_count']}</b> ({fmt_price(ps['crypto_sum'])} ₽)
• ЮKassa: <b>{ps.get('yk_count', 0)}</b> ({fmt_price(ps.get('yk_sum', 0))} ₽)
• С баланса: <b>{ps['balance_count']}</b> ({fmt_price(ps['balance_sum'])} ₽)
• Telegram Stars: <b>{ps.get('stars_count', 0)}</b> ({fmt_price(ps.get('stars_sum', 0))} ₽)
━━━━━━━━━━━━━━━━━━━━━━

{tg_emoji('monetka', '🪙')} <b>Статусы и рефералы:</b>
• Ожидают карту: <b>{ps.get('pending_manual', 0)}</b>
• Неопл. CryptoBot: <b>{ps.get('pending_crypto', 0)}</b>
• Неопл. ЮKassa: <b>{ps.get('pending_yk', 0)}</b>
• Неопл. Stars: <b>{ps.get('pending_stars', 0)}</b>
• Отклонено: <b>{ps.get('rejected_count', 0)}</b>
• Выплачено рефералам: <b>{fmt_price(ps.get('ref_sum', 0))} ₽</b>"""
        try:
            await call.message.edit_text(txt, reply_markup=admin_back_kb("adm:pay_stats"), parse_mode="HTML")
        except Exception:
            pass
    elif action == "complaints":
        total = await db.count_pending_complaints()
        items = await db.list_pending_complaints(limit=5, offset=0)
        await call.message.edit_text(
            f"🚩 <b>Жалобы</b>\n\nОжидают рассмотрения: <b>{total}</b>",
            reply_markup=complaints_list_kb(items, offset=0, total=total),
            parse_mode="HTML",
        )
    
    elif action == "rating":
        from .rating import render_admin_rating
        await render_admin_rating(call.message, db, period="all", kind="received", edit=True)
        
    elif action == "balance":
        await state.set_state(AdminState.balance_user)
        await call.message.answer(
            "💵 <b>Управление балансом</b>\n\n"
            "Введите числовой Telegram ID пользователя или его @username (для отмены /cancel):",
            parse_mode="HTML",
        )
    elif action == "broadcast":
        # делегируем в broadcast.py
        from .broadcast import _broadcast_start
        await _broadcast_start(call, state)
    elif action == "askall":
        await state.set_state(AdminState.askall)
        await call.message.answer(
            "💌 Введите анонимный вопрос, который получат все пользователи.\n"
            "У каждого будет кнопка «💬 Ответить» — ответы придут лично вам.\n\n"
            "Для отмены: /cancel"
        )
    elif action == "premium":
        await state.set_state(AdminState.premium_uid)
        await call.message.answer("Введите числовой Telegram ID пользователя для выдачи Premium.")
    elif action == "revoke":
        await state.set_state(AdminState.revoke_uid)
        await call.message.answer("Введите ID пользователя, у которого нужно снять Premium.")

    await call.answer()