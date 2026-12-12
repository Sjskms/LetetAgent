import html
import re
from datetime import datetime, timezone

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import bot_config
from data.database import Database
from keyboard.user_kb import home_kb, link_change_kb, privacy_kb, profile_kb
from Payment.common import fmt_price
from emojis import tg_emoji

from .common import ChangeLinkState, user_link
from .start import render_home

router = Router()


@router.callback_query(F.data == "how")
async def how(call: CallbackQuery):
    text = (f"{tg_emoji('question', '❓')} <b>Как получить вопросы?</b>\n\n"
        "1. Скопируй свою ссылку или поделись ею.\n"
        "2. Опубликуй её в соцсетях или профиле.\n"
        "3. Друзья смогут задавать тебе анонимные вопросы!"
    )
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=home_kb())
    await call.answer()


@router.callback_query(F.data == "profile")
async def profile(call: CallbackQuery, db: Database):
    row = await db.get_user(call.from_user.id)
    if row is None:
        await call.answer("Сначала запусти бота командой /start.", show_alert=True)
        return

    premium = await db.get_premium_info(call.from_user.id)
    status = f"Не активен {tg_emoji('cross', '❌')}"
    if premium:
        try:
            end = datetime.fromisoformat(premium["expires_at"])
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            delta = end - datetime.now(timezone.utc)
            if delta.total_seconds() > 0:
                days, remainder = divmod(int(delta.total_seconds()), 86400)
                hours = remainder // 3600
                status = f"{tg_emoji('vip', '👑')} Активен  — ещё {days} дн. {hours} ч."
        except (ValueError, TypeError):
            pass

    credits = await db.get_reveal_credits(call.from_user.id)
    priv_marks = []
    if row["hide_from_rating"]:
        priv_marks.append("🙈 скрыт из топа")
    if row["hide_exact"]:
        priv_marks.append("🕶 имя скрыто")
    priv_str = ", ".join(priv_marks) if priv_marks else "открыт"

    text = (f'''
<b>ТВОЙ ПРОФИЛЬ</b>
━━━━━━━━━━━━━━━━━━
{tg_emoji('user', '👤')}  {call.from_user.full_name}
{tg_emoji("id", '🪪')}  {call.from_user.id}


{tg_emoji('money', '💰')} <b>Баланс</b>
　└ <code>{fmt_price(row['balance'])} ₽</code>

{tg_emoji('star', '⭐')} <b>Premium</b>
　└ {status}

🔓 <b>Кредиты открытия</b>
　└ <code>{credits}</code>

{tg_emoji('mail', '💌')} <b>Сообщения</b>
　├ Получено: <b>{row['received_messages']}</b>
　└ Отправлено: <b>{row['sent_messages']}</b>

{tg_emoji('users', '👥')} <b>Приглашено</b>
　└ Пользователей <b>{row['invited_users']}</b>

🏆 <b>Приватность в рейтинге</b>
　└ {priv_str}''')
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=profile_kb())
    await call.answer()


@router.callback_query(F.data == "privacy_menu")
async def privacy_menu(call: CallbackQuery, db: Database):
    row = await db.get_user(call.from_user.id)
    if row is None:
        await call.answer("Сначала запусти бота командой /start.", show_alert=True)
        return
    text = (
        "⚙️ <b>Приватность в рейтинге</b>\n\n"
        "• <b>Скрыть меня из рейтинга</b> — ты не будешь отображаться в топах, "
        "но твоё место всё равно будет считаться для уведомлений.\n"
        "• <b>Скрывать моё имя</b> — в топе будет «Скрытый пользователь» вместо имени и @username. "
        "ID не показывается никогда.\n\n"
        "Остальные настройки рейтинга не влияют на твои сообщения и ответы."
    )
    await call.message.edit_text(
        text, parse_mode="HTML",
        reply_markup=privacy_kb(bool(row["hide_from_rating"]), bool(row["hide_exact"])),
    )
    await call.answer()


@router.callback_query(F.data == "privacy_toggle_hide")
async def privacy_toggle_hide(call: CallbackQuery, db: Database):
    row = await db.get_user(call.from_user.id)
    if row is None:
        await call.answer("Сначала запусти бота командой /start.", show_alert=True)
        return
    new_val = not bool(row["hide_from_rating"])
    await db.set_hide_from_rating(call.from_user.id, new_val)
    row = await db.get_user(call.from_user.id)
    await call.message.edit_reply_markup(
        reply_markup=privacy_kb(bool(row["hide_from_rating"]), bool(row["hide_exact"]))
    )
    await call.answer("Скрыт из рейтинга ✅" if new_val else "Снова в рейтинге ✅")


@router.callback_query(F.data == "privacy_toggle_exact")
async def privacy_toggle_exact(call: CallbackQuery, db: Database):
    row = await db.get_user(call.from_user.id)
    if row is None:
        await call.answer("Сначала запусти бота командой /start.", show_alert=True)
        return
    new_val = not bool(row["hide_exact"])
    await db.set_hide_exact(call.from_user.id, new_val)
    row = await db.get_user(call.from_user.id)
    await call.message.edit_reply_markup(
        reply_markup=privacy_kb(bool(row["hide_from_rating"]), bool(row["hide_exact"]))
    )
    await call.answer("Имя скрыто в топе ✅" if new_val else "Имя снова видно ✅")


@router.callback_query(F.data == "referral_info")
async def referral_info(call: CallbackQuery, db: Database):
    if not bot_config.get("referral_button_enabled", True):
        await call.answer("Реферальная система скрыта администратором.", show_alert=True)
        return
    row = await db.get_user(call.from_user.id)
    if row is None:
        await call.answer("Сначала запусти бота командой /start.", show_alert=True)
        return

    link = await user_link(call.bot, db, call.from_user.id)
    stats = await db.get_referral_stats(call.from_user.id)
    ref_enabled = bool(bot_config.get("referral_enabled", True))
    levels = bot_config.get("referral_levels", {})

    lvl_lines = []
    for lvl_num in ("1", "2", "3"):
        info = levels.get(lvl_num, {})
        on = bool(info.get("enabled", False)) and ref_enabled
        pct = fmt_price(info.get("percent", 0))
        cnt = stats[f"l{lvl_num}_count"]
        ern = stats[f"l{lvl_num}_earned"]
        state_mark = f"{pct}% ✅" if on else "Выкл ❌"
        lvl_lines.append(f"• {lvl_num} уровень ({state_mark}): <b>{cnt}</b> чел. — заработано <b>{ern} ₽</b>")

    sys_status = "Активна ✅" if ref_enabled else "Отключена ❌"
    text = (
        "👥 <b>Реферальная система (3 уровня)</b>\n\n"
        f"Статус: <b>{sys_status}</b>\n"
        f"Ваш баланс: <b>{fmt_price(row['balance'])} ₽</b>\n"
        f"Всего заработано с рефералов: <b>{fmt_price(stats['total_earned'])} ₽</b>\n\n"
        "<b>Статистика по уровням:</b>\n"
        + "\n".join(lvl_lines)
        + f"\n\n🔗 <b>Ваша ссылка:</b>\n<code>{html.escape(link)}</code>\n\n"
        "<i>Каждый, кто впервые зайдёт в бота по вашей ссылке, становится вашим рефералом!</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Скопировать ссылку", copy_text=CopyTextButton(text=link))],
        [InlineKeyboardButton(text="◀️ Назад в профиль", callback_data="profile")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "change_link")
async def change_link_prompt(call: CallbackQuery, state: FSMContext):
    await state.set_state(ChangeLinkState.custom_token)
    await call.message.edit_text(
        f'''{tg_emoji('Pencil', '✏️')} <b>Изменение ссылки</b>
Отправьте желаемый код: 3–20 символов, латинские буквы, цифры, дефис или подчёркивание.''',
        parse_mode="HTML",
        reply_markup=link_change_kb(),
    )
    await call.answer()


@router.message(ChangeLinkState.custom_token, ~F.text.startswith("/"))
async def process_custom_link(message: Message, state: FSMContext, db: Database):
    token = (message.text or "").strip()
    if not 3 <= len(token) <= 20 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        await message.answer(f"{tg_emoji('cross', '❌')} Код должен быть длиной 3–20 символов и содержать только латиницу, цифры, _ или -.")
        return
    if not await db.set_custom_token(message.from_user.id, token):
        await message.answer(f"{tg_emoji('cross', '❌')} Этот код уже занят. Попробуйте другой.")
        return
    await state.clear()
    await message.answer("✅ Код ссылки изменён.")
    await render_home(message, db, message.from_user.id)


@router.callback_query(F.data == "change_link_random")
async def change_link_random(call: CallbackQuery, state: FSMContext, db: Database):
    await state.clear()
    token = await db.change_token(call.from_user.id)
    me = await call.bot.get_me()
    text = f"✅ Случайная ссылка:\n<code>https://t.me/{me.username}?start={token}</code>"
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=home_kb())
    await call.answer("Ссылка обновлена")