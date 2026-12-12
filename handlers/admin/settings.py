import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import bot_config
from data.database import Database
from keyboard.admin_kb import (
    settings_kb,
    logging_menu_kb,
    DELETE_MODE_CYCLE,
    LOG_EVENT_LABELS,
)

from . import is_admin
from .states import AdminState
from .texts import settings_text, logging_menu_text

router = Router()


# --- Настройки функций ---

@router.callback_query(F.data.startswith("admset:"))
async def admin_toggle_setting(call: CallbackQuery, state: FSMContext):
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
    elif item == "complaints":
        cur = bool(bot_config.get("complaints_enabled", True))
        s = await bot_config.set("complaints_enabled", not cur)
    elif item == "reveal_price":
        await state.set_state(AdminState.edit_reveal_price)
        await call.message.answer("Введите цену открытия автора в ₽ (например: 10 или 15.5, или /cancel):")
        await call.answer()
        return
    elif item == "reveal_quota":
        await state.set_state(AdminState.edit_reveal_quota)
        await call.message.answer("Введите количество стартовых кредитов на открытие автора (целое число ≥ 0, или /cancel):")
        await call.answer()
        return
        
    elif item == "rating_btn":
    	cur = bool(bot_config.get("rating_enabled", True))
    	s = await bot_config.set("rating_enabled", not cur)
    elif item == "referral_btn":
    	cur = bool(bot_config.get("referral_button_enabled", True))
    	s = await bot_config.set("referral_button_enabled", not cur)
    	
    else:
        s = bot_config.all()

    try:
        await call.message.edit_text(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")
    except Exception:
        pass
    await call.answer("Настройка сохранена")


@router.message(AdminState.edit_reveal_price, ~F.text.startswith("/"))
async def save_reveal_price(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        price = float((message.text or "").strip().replace(",", "."))
        if price < 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите неотрицательное число (например: 10 или 15.5):")
        return
    s = await bot_config.set("reveal_price", round(price, 2))
    await state.clear()
    await message.answer(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")


@router.message(AdminState.edit_reveal_quota, ~F.text.startswith("/"))
async def save_reveal_quota(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        q = int((message.text or "").strip())
        if q < 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите целое число ≥ 0:")
        return
    s = await bot_config.set("reveal_free_quota", q)
    await state.clear()
    await message.answer(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")


# --- Логирование ---

@router.callback_query(F.data.startswith("admlog:"))
async def admin_logging_actions(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    parts = call.data.split(":")
    action = parts[1]

    if action == "toggle":
        s = await bot_config.toggle_logging()
        await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
        await call.answer("Логирование переключено")
        return

    if action == "clear_chat":
        s = await bot_config.set_logging_chat_id(None)
        await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
        await call.answer("Чат сброшен — логи пойдут в ЛС админам")
        return

    if action == "set_chat":
        await state.set_state(AdminState.edit_log_chat)
        await call.message.answer(
            "💬 Отправьте числовой ID чата/канала для логов (например <code>-1001234567890</code>) "
            "или перешлите сюда сообщение из нужного канала/группы.\n\n"
            "Бот должен быть добавлен туда с правом отправки сообщений.\n"
            "Для сброса на ЛС админам отправьте <code>0</code> (или /cancel).",
            parse_mode="HTML",
        )
        await call.answer()
        return

    if action == "set_complaints_chat":
        await state.set_state(AdminState.edit_complaints_chat)
        await call.message.answer(
            "🚩 Отправьте числовой ID чата/канала для жалоб (например <code>-1001234567890</code>) "
            "или перешлите сюда сообщение из нужного канала.\n\n"
            "Бот должен быть админом канала, чтобы кнопки работали.\n"
            "Для сброса на ЛС админам отправьте <code>0</code> (или /cancel).",
            parse_mode="HTML",
        )
        await call.answer()
        return

    if action == "ev" and len(parts) > 2:
        event_key = parts[2]
        if event_key in LOG_EVENT_LABELS:
            s = await bot_config.toggle_log_event(event_key)
            await call.message.edit_text(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")
            await call.answer("Событие обновлено")
            return

    await call.answer()


@router.message(AdminState.edit_log_chat, ~F.text.startswith("/"))
async def save_log_chat(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    chat_id: int | None = None
    if message.forward_from_chat:
        chat_id = message.forward_from_chat.id
    else:
        raw = (message.text or "").strip()
        if raw == "0":
            s = await bot_config.set_logging_chat_id(None)
            await state.clear()
            await message.answer(
                "✅ Чат сброшен: логи будут приходить в ЛС админам.",
                reply_markup=logging_menu_kb(s),
            )
            return
        try:
            chat_id = int(raw)
        except ValueError:
            await message.answer("Введите числовой ID чата (например -100...), 0 для сброса или перешлите сообщение из канала.")
            return

    try:
        await message.bot.send_message(chat_id, "✅ Этот чат успешно подключён для логов бота.")
    except Exception as e:
        await message.answer(
            f"❌ Не удалось отправить тестовое сообщение в чат <code>{chat_id}</code> ({html.escape(str(e))}).\n"
            "Убедитесь, что бот добавлен в чат и имеет право писать.",
            parse_mode="HTML",
        )
        return

    s = await bot_config.set_logging_chat_id(chat_id)
    await state.clear()
    await message.answer(logging_menu_text(s), reply_markup=logging_menu_kb(s), parse_mode="HTML")


@router.message(AdminState.edit_complaints_chat, ~F.text.startswith("/"))
async def save_complaints_chat(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    chat_id: int | None = None
    if message.forward_from_chat:
        chat_id = message.forward_from_chat.id
    else:
        raw = (message.text or "").strip()
        if raw == "0":
            s = await bot_config.set_complaints_chat_id(None)
            await state.clear()
            await message.answer(
                "✅ Канал жалоб сброшен: жалобы будут приходить в ЛС админам.",
                reply_markup=settings_kb(s),
                parse_mode="HTML",
            )
            return
        try:
            chat_id = int(raw)
        except ValueError:
            await message.answer("Введите числовой ID чата, 0 для сброса или перешлите сообщение из канала.")
            return

    try:
        await message.bot.send_message(chat_id, "✅ Этот чат подключён для жалоб.")
    except Exception as e:
        await message.answer(
            f"❌ Не удалось отправить тестовое сообщение в чат <code>{chat_id}</code> ({html.escape(str(e))}).\n"
            "Убедитесь, что бот добавлен в чат и имеет право писать.",
            parse_mode="HTML",
        )
        return

    s = await bot_config.set_complaints_chat_id(chat_id)
    await state.clear()
    await message.answer(settings_text(s), reply_markup=settings_kb(s), parse_mode="HTML")