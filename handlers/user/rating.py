import html

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from config import bot_config
from data.database import Database
from keyboard.user_kb import rating_kb
from Payment.common import fmt_price

router = Router()

RATING_TITLES = {
    "received": "🥇 Получено сообщений",
    "sent":     "🥈 Отправлено сообщений",
    "invited":  "🥉 Приглашено друзей",
    "replies":  "💬 Ответов",
}

PERIOD_TITLES = {
    "day": "📅 День",
    "week": "📆 Неделя",
    "month": "🗓 Месяц",
    "all": "🏆 Всё время",
}


def _masked_label(r) -> str:
    if r["hide_exact"]:
        return "🕶 <i>Скрытый пользователь</i>"
    name = html.escape(r["user_name"] or "Пользователь")
    uname = f" (@{html.escape(r['username'])})" if r["username"] else ""
    return f"{name}{uname}"


async def render_rating(message: Message, db: Database, uid: int, period: str, kind: str, edit: bool = True):
    rows = await db.get_leaderboard(kind, period=period, limit=10)

    period_title = PERIOD_TITLES.get(period, period)
    kind_title = RATING_TITLES.get(kind, kind)

    lines = [f"🏆 <b>РЕЙТИНГ — {period_title}</b>", f"<i>{kind_title}</i>", ""]
    if not rows:
        lines.append("<i>Пока нет данных за этот период.</i>")
    else:
        for i, r in enumerate(rows, 1):
            label = _masked_label(r)
            val = r["value"]
            val_str = f"{fmt_price(val)} ₽" if kind == "balance" else str(int(val))
            lines.append(f"  {i}. {label} — <b>{val_str}</b>")

    my_rank = await db.get_user_rank(uid, kind, period=period)
    if my_rank:
        if not rows or my_rank > len(rows):
            lines.append("")
            lines.append(f"📍 <b>Твоё место:</b> {my_rank}")
        else:
            lines.append("")
            lines.append(f"📍 <b>Твоё место:</b> {my_rank} (в списке выше)")

    text = "\n".join(lines)
    kb = rating_kb(period=period, kind=kind)
    if edit:
        try:
            await message.edit_text(text, parse_mode="HTML", reply_markup=kb)
            return
        except Exception:
            pass
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "rating")
async def rating_menu(call: CallbackQuery, db: Database):
    if not bot_config.get("rating_enabled", True):
        await call.answer("Рейтинг скрыт администратором.", show_alert=True)
        return
    await render_rating(call.message, db, call.from_user.id, period="all", kind="received", edit=True)
    await call.answer()


@router.callback_query(F.data.startswith("rating:"))
async def rating_switch(call: CallbackQuery, db: Database):
    if not bot_config.get("rating_enabled", True):
        await call.answer("Рейтинг скрыт администратором.", show_alert=True)
        return
    try:
        _, period, kind = call.data.split(":", 2)
    except ValueError:
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    if period not in PERIOD_TITLES:
        period = "all"
    if kind not in RATING_TITLES:
        kind = "received"
    await render_rating(call.message, db, call.from_user.id, period=period, kind=kind, edit=True)
    await call.answer()