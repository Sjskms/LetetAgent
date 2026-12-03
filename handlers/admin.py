import asyncio
import html
import logging
from typing import Any
from aiogram import F, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_IDS, bot_config
from data.database import Database
from handlers.user import extract_question_payload, question_kb

router = Router()
logger = logging.getLogger(__name__)

DELETE_MODE_LABELS = {
    "off": "Выкл ❌",
    "all": "Для всех 👥",
    "premium": "Только Premium ⭐",
    "admin": "Только админы 🛡",
}
DELETE_MODE_CYCLE = ["off", "all", "premium", "admin"]


class AdminState(StatesGroup):
    broadcast = State()
    askall = State()
    premium_uid = State()
    premium_days = State()
    revoke_uid = State()


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def admin_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика", callback_data="adm:stats")],
        [InlineKeyboardButton(text="📣 Рассылка", callback_data="adm:broadcast")],
        [InlineKeyboardButton(text="💌 Анонимный вопрос всем", callback_data="adm:askall")],
        [InlineKeyboardButton(text="⭐ Выдать Premium", callback_data="adm:premium")],
        [InlineKeyboardButton(text="🚫 Снять Premium", callback_data="adm:revoke")],
        [InlineKeyboardButton(text="⚙️ Настройки функций", callback_data="adm:settings")],
    ])


def settings_kb(settings: dict[str, Any]):
    visit_on = bool(settings.get("notify_link_visit", True))
    restore_on = bool(settings.get("restore_enabled", True))
    del_mode = settings.get("delete_mode", "premium")

    visit_label = "👀 Переход по ссылке: Вкл ✅" if visit_on else "👀 Переход по ссылке: Выкл ❌"
    del_label = f"🗑 Удаление: {DELETE_MODE_LABELS.get(del_mode, del_mode)}"
    restore_label = "♻️ Восстановление (Premium): Вкл ✅" if restore_on else "♻️ Восстановление (Premium): Выкл ❌"

    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=visit_label, callback_data="admset:visit")],
        [InlineKeyboardButton(text=del_label, callback_data="admset:delete_mode")],
        [InlineKeyboardButton(text=restore_label, callback_data="admset:restore")],
        [InlineKeyboardButton(text="◀️ Назад в админ-меню", callback_data="adm:back")],
    ])


def settings_text(settings: dict[str, Any]) -> str:
    visit_str = "Включено ✅" if settings.get("notify_link_visit", True) else "Выключено ❌"
    del_str = DELETE_MODE_LABELS.get(settings.get("delete_mode", "premium"), "Только Premium ⭐")
    restore_str = "Включено ✅" if settings.get("restore_enabled", True) else "Выключено ❌"
    return (
        "⚙️ <b>Настройки функций бота</b>\n\n"
        f"• Уведомление о переходе по ссылке: <b>{visit_str}</b>\n"
        f"• Удаление отправленных вопросов: <b>{del_str}</b>\n"
        f"• Восстановление удалённых вопросов получателем (Premium): <b>{restore_str}</b>\n\n"
        "<i>Все настройки сохраняются в data/bot_config.json</i>\n\n"
        "Нажмите на пункт ниже, чтобы переключить:"
    )


@router.message(Command("admin", "adm"))
async def admin_menu(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("⚙️ <b>Панель администратора</b>", reply_markup=admin_kb(), parse_mode="HTML")


@router.message(StateFilter(AdminState), Command("cancel"))
async def admin_cancel(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=admin_kb())


@router.callback_query(F.data.startswith("adm:"))
async def admin_action(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    action = call.data.split(":", 1)[1]
    if action == "back":
        await state.clear()
        await call.message.edit_text("⚙️ <b>Панель администратора</b>", reply_markup=admin_kb(), parse_mode="HTML")
    elif action == "settings":
        s = bot_config.all()
        await call.message.edit_text(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")
    elif action == "stats":
        s = await db.stats()
        await call.message.answer(
            f"📊 <b>Статистика пользователей</b>\n\n"
            f"Всего: {s['total']}\n"
            f"Сегодня: {s['today']}\n"
            f"За неделю: {s['week']}\n"
            f"За месяц: {s['month']}",
            parse_mode="HTML",
        )
    elif action == "broadcast":
        await state.set_state(AdminState.broadcast)
        await call.message.answer(
            "📣 Отправьте сообщение для обычной рассылки (без кнопок ответа).\n"
            "Для отмены: /cancel"
        )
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


@router.callback_query(F.data.startswith("admset:"))
async def admin_toggle_setting(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    item = call.data.split(":", 1)[1]
    if item == "visit":
        cur = bool(bot_config.get("notify_link_visit", True))
        s = await bot_config.set("notify_link_visit", not cur)
    elif item == "restore":
        cur = bool(bot_config.get("restore_enabled", True))
        s = await bot_config.set("restore_enabled", not cur)
    elif item == "delete_mode":
        cur = bot_config.get("delete_mode", "premium")
        idx = DELETE_MODE_CYCLE.index(cur) if cur in DELETE_MODE_CYCLE else 0
        next_mode = DELETE_MODE_CYCLE[(idx + 1) % len(DELETE_MODE_CYCLE)]
        s = await bot_config.set("delete_mode", next_mode)
    else:
        s = bot_config.all()

    try:
        await call.message.edit_text(
            settings_text(s),
            reply_markup=settings_kb(s),
            parse_mode="HTML",
        )
    except Exception:
        pass
    await call.answer("Настройка сохранена")


@router.message(AdminState.broadcast, ~F.text.startswith("/"))
async def do_broadcast(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    users = await db.all_user_ids()
    ok = bad = 0
    status = await message.answer(f"Начинаю рассылку для {len(users)} пользователей...")

    for uid in users:
        try:
            await message.bot.copy_message(
                chat_id=uid,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
            )
            ok += 1
            await asyncio.sleep(0.04)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await message.bot.copy_message(uid, message.chat.id, message.message_id)
                ok += 1
            except Exception:
                bad += 1
        except TelegramForbiddenError:
            bad += 1
        except Exception as e:
            logger.warning("Ошибка рассылки юзеру %s: %s", uid, e)
            bad += 1

    await status.edit_text(f"📣 Рассылка завершена!\n\nДоставлено: {ok}\nОшибок/заблокировали: {bad}")
    await state.clear()


@router.message(AdminState.askall, ~F.text.startswith("/"))
async def do_askall(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    admin_id = message.from_user.id
    users = [uid for uid in await db.all_user_ids() if uid != admin_id]
    ok = bad = 0
    status = await message.answer(f"💌 Отправляю анонимный вопрос {len(users)} пользователям...")
    content_type, text_content, file_id = extract_question_payload(message)

    for uid in users:
        try:
            if message.text:
                sent = await message.bot.send_message(
                    chat_id=uid,
                    text=f"💌 <b>Вам отправили новый вопрос!</b>\n\n{html.escape(message.text)}",
                    parse_mode="HTML",
                )
            else:
                caption_html = "💌 <b>Вам отправили новый вопрос!</b>"
                if message.caption:
                    caption_html += f"\n\n{html.escape(message.caption)}"
                sent = await message.bot.copy_message(
                    chat_id=uid,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=caption_html,
                    parse_mode="HTML",
                )

            qid = await db.add_delivered_question(
                sender_id=admin_id,
                recipient_id=uid,
                sender_message_id=message.message_id,
                question_message_id=sent.message_id,
                content_type=content_type,
                text_content=text_content,
                file_id=file_id,
            )
            await message.bot.edit_message_reply_markup(
                chat_id=uid,
                message_id=sent.message_id,
                reply_markup=question_kb(qid),
            )
            ok += 1
            await asyncio.sleep(0.04)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            bad += 1
        except TelegramForbiddenError:
            bad += 1
        except Exception as e:
            logger.warning("Ошибка отправки массового вопроса юзеру %s: %s", uid, e)
            bad += 1

    await status.edit_text(
        f"💌 Анонимный вопрос разослан!\n\nДоставлено: {ok}\nОшибок/заблокировали: {bad}"
    )
    await state.clear()


@router.message(AdminState.premium_uid, ~F.text.startswith("/"))
async def premium_uid(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Нужен числовой ID. Попробуйте ещё раз или /cancel:")
        return

    await state.update_data(premium_uid=uid)
    await state.set_state(AdminState.premium_days)
    await message.answer("На сколько дней выдать Premium? Введите положительное число.")


@router.message(AdminState.premium_days, ~F.text.startswith("/"))
async def premium_days(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    try:
        days = int(message.text.strip())
        if days <= 0:
            raise ValueError()
    except (ValueError, AttributeError):
        await message.answer("Введите целое положительное число дней.")
        return

    data = await state.get_data()
    try:
        await db.grant_premium(data["premium_uid"], days)
        await message.answer(f"Premium успешно выдан пользователю {data['premium_uid']} на {days} дней.")
    except ValueError as e:
        await message.answer(f"Ошибка: {e}")

    await state.clear()


@router.message(AdminState.revoke_uid, ~F.text.startswith("/"))
async def revoke_premium(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Нужен числовой ID.")
        return

    await db.revoke_premium(uid)
    await message.answer(f"Premium для пользователя {uid} снят.")
    await state.clear()
