import html

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from data.database import Database
from keyboard.admin_kb import admin_rating_kb, ADMIN_RATING_KINDS, ADMIN_RATING_PERIODS

router = Router()


def _admin_label(r) -> str:
    """Имя + @username + ID + ссылка. Без маскировки (админ видит всё)."""
    uid = r["user_id"]
    name = html.escape(r["user_name"] or "Без имени")
    username = r["username"]
    uname_part = f" @{html.escape(username)}" if username else ""
    # Ссылка на профиль: по username, если есть, иначе tg://user?id=
    if username:
        url = f"https://t.me/{username}"
    else:
        url = f"tg://user?id={uid}"
    return f'<a href="{url}">{name}</a>{uname_part} <code>{uid}</code>'


async def render_admin_rating(
    message: Message,
    db: Database,
    period: str = "all",
    kind: str = "received",
    edit: bool = True,
):
    rows = await db.get_leaderboard(kind, period=period, limit=20)

    period_titles = dict(ADMIN_RATING_PERIODS)
    kind_titles = dict(ADMIN_RATING_KINDS)
    period_title = period_titles.get(period, period)
    kind_title = kind_titles.get(kind, kind)

    lines = [
        f"🏆 <b>АДМИН-РЕЙТИНГ — {period_title}</b>",
        f"<i>{kind_title}</i>",
        "",
    ]
    if not rows:
        lines.append("<i>Пока нет данных за этот период.</i>")
    else:
        for i, r in enumerate(rows, 1):
            label = _admin_label(r)
            val = r["value"]
            val_str = str(int(val))
            lines.append(f"{i}. {label} — <b>{val_str}</b>")

    text = "\n".join(lines)
    kb = admin_rating_kb(period=period, kind=kind)
    if edit:
        try:
            await message.edit_text(text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)
            return
        except Exception:
            pass
    await message.answer(text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)


@router.callback_query(F.data.startswith("adm_rating:"))
async def admin_rating_switch(call: CallbackQuery, db: Database):
    from . import is_admin
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    try:
        _, period, kind = call.data.split(":", 2)
    except ValueError:
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    if period not in dict(ADMIN_RATING_PERIODS):
        period = "all"
    if kind not in dict(ADMIN_RATING_KINDS):
        kind = "received"

    await render_admin_rating(call.message, db, period=period, kind=kind, edit=True)
    await call.answer()