import asyncio
import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from data.database import Database
from keyboard.admin_kb import admin_kb, broadcast_preview_kb

from . import is_admin
from .states import AdminState

router = Router()
logger = logging.getLogger(__name__)


def _make_user_kb(buttons: list[list[dict]]) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row] for row in buttons]
    )


async def _send_one(bot, uid: int, text, file_id, media_type, caption, user_kb):
    """Отправляет одно сообщение рассылки пользователю uid."""
    if media_type and file_id:
        senders = {
            "photo": bot.send_photo,
            "video": bot.send_video,
            "animation": bot.send_animation,
            "audio": bot.send_audio,
            "document": bot.send_document,
        }
        fn = senders.get(media_type)
        if fn:
            await fn(
                uid,
                file_id,
                caption=caption or None,
                parse_mode="HTML" if caption else None,
                reply_markup=user_kb,
            )
            return
        await bot.send_message(
            uid,
            f"[{media_type}] " + (caption or ""),
            parse_mode="HTML" if caption else None,
            reply_markup=user_kb,
        )
        return
    await bot.send_message(
        uid,
        text or "(пусто)",
        parse_mode="HTML",
        reply_markup=user_kb,
        disable_web_page_preview=True,
    )


class _FakeCall:
    """Обёртка, чтобы переиспользовать _show_broadcast_preview из message-хендлера."""
    def __init__(self, bot, from_user, message):
        self.bot = bot
        self.from_user = from_user
        self.message = message
        self.data = ""

    async def answer(self, *a, **k):
        pass


async def _show_broadcast_preview(call: CallbackQuery | _FakeCall, state: FSMContext):
    data = await state.get_data()
    text = data.get("bc_text")
    file_id = data.get("bc_file_id")
    media_type = data.get("bc_media_type")
    caption = data.get("bc_caption")
    buttons: list[list[dict]] = data.get("bc_buttons") or []

    if not text and not file_id:
        await call.answer("Нет содержимого для превью.", show_alert=True)
        return

    user_kb = _make_user_kb(buttons)

    try:
        await _send_one(call.bot, call.from_user.id, text, file_id, media_type, caption, user_kb)
    except Exception as e:
        await call.answer(f"Ошибка превью: {e}", show_alert=True)
        return

    info = "👁 <b>Превью рассылки</b>\n\n"
    if text:
        info += f"📝 Текст: <i>{html.escape(text[:200])}{'...' if len(text) > 200 else ''}</i>\n"
    if file_id:
        info += f"🖼 Медиа: <code>{media_type}</code>\n"
    if buttons:
        info += f"🔗 Кнопок: <b>{sum(len(r) for r in buttons)}</b>\n"
    info += "\nПроверьте и отправьте или отредактируйте:"

    try:
        await call.message.edit_text(info, parse_mode="HTML", reply_markup=broadcast_preview_kb(bool(buttons)))
    except Exception:
        await call.message.answer(info, parse_mode="HTML", reply_markup=broadcast_preview_kb(bool(buttons)))


async def _broadcast_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminState.broadcast_collect)
    await state.update_data(
        bc_text=None,
        bc_file_id=None,
        bc_media_type=None,
        bc_caption=None,
        bc_buttons=[],
    )
    await call.message.answer(
        "📣 <b>Новая рассылка</b>\n\n"
        "Отправьте сообщение (текст, фото, видео, гиф, музыку, документ) — оно будет основой рассылки.\n"
        "Подпись к медиа — станет текстом.\n\n"
        "После отправки вы увидите превью и сможете добавить кнопки-ссылки.\n"
        "Для отмены: /cancel",
        parse_mode="HTML",
    )


@router.message(AdminState.broadcast_collect, ~F.text.startswith("/"))
async def broadcast_collect(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    text = message.text if message.text else None
    caption = message.caption if message.caption else None
    media_type = None
    file_id = None

    if message.photo:
        media_type, file_id = "photo", message.photo[-1].file_id
    elif message.video:
        media_type, file_id = "video", message.video.file_id
    elif message.animation:
        media_type, file_id = "animation", message.animation.file_id
    elif message.audio:
        media_type, file_id = "audio", message.audio.file_id
    elif message.document:
        media_type, file_id = "document", message.document.file_id

    if not text and not media_type:
        await message.answer("Поддерживаются: текст, фото, видео, гиф, музыка, документ. Попробуйте снова.")
        return

    await state.update_data(
        bc_text=text,
        bc_file_id=file_id,
        bc_media_type=media_type,
        bc_caption=caption,
    )
    await _show_broadcast_preview(
        _FakeCall(message.bot, message.from_user, message), state
    )
    await state.set_state(None)


@router.callback_query(F.data.startswith("bc:"))
async def broadcast_control(call: CallbackQuery, state: FSMContext, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    action = call.data.split(":", 1)[1]

    if action == "edit":
        await state.set_state(AdminState.broadcast_collect)
        await call.answer("Отправьте новое содержимое")
        return

    if action == "add_btn":
        await state.set_state(AdminState.broadcast_button_text)
        await call.message.answer(
            "🔗 Введите текст кнопки (например: «Открыть бота»):\n"
            "Для отмены: /cancel"
        )
        await call.answer()
        return

    if action == "clear_btns":
        await state.update_data(bc_buttons=[])
        await _show_broadcast_preview(call, state)
        await call.answer("Кнопки удалены")
        return

    if action == "preview":
        await _show_broadcast_preview(call, state)
        await call.answer()
        return

    if action == "cancel":
        await state.clear()
        pending = await db.count_pending_complaints()
        await call.message.answer("Рассылка отменена.", reply_markup=admin_kb(pending))
        await call.answer()
        return

    if action == "send":
        await state.set_state(None)
        await call.answer("Начинаю рассылку...")
        await _do_broadcast(call, state, db)
        return

    await call.answer()


@router.message(AdminState.broadcast_button_text, ~F.text.startswith("/"))
async def broadcast_btn_text(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    btn_text = (message.text or "").strip()
    if not btn_text:
        await message.answer("Текст кнопки не может быть пустым:")
        return
    await state.update_data(bc_tmp_btn_text=btn_text)
    await state.set_state(AdminState.broadcast_button_url)
    await message.answer("🔗 Теперь отправьте URL (например: https://t.me/your_bot):")


@router.message(AdminState.broadcast_button_url, ~F.text.startswith("/"))
async def broadcast_btn_url(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    url = (message.text or "").strip()
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("tg://")):
        await message.answer("URL должен начинаться с http://, https:// или tg://. Попробуйте снова:")
        return

    data = await state.get_data()
    btn_text = data.get("bc_tmp_btn_text")
    buttons = data.get("bc_buttons") or []
    buttons.append([{"text": btn_text, "url": url}])
    await state.update_data(bc_buttons=buttons, bc_tmp_btn_text=None)
    await state.set_state(None)

    await message.answer(
        f"✅ Кнопка добавлена: <b>{html.escape(btn_text)}</b> → {html.escape(url)}",
        parse_mode="HTML",
    )
    await _show_broadcast_preview(
        _FakeCall(message.bot, message.from_user, message), state
    )


async def _do_broadcast(call: CallbackQuery, state: FSMContext, db: Database):
    data = await state.get_data()
    text = data.get("bc_text")
    file_id = data.get("bc_file_id")
    media_type = data.get("bc_media_type")
    caption = data.get("bc_caption")
    buttons: list[list[dict]] = data.get("bc_buttons") or []

    if not text and not file_id:
        await call.message.answer("Нет содержимого для рассылки.")
        await state.clear()
        return

    user_kb = _make_user_kb(buttons)
    users = await db.all_user_ids()
    ok = bad = 0
    status = await call.message.answer(f"📣 Начинаю рассылку для {len(users)} пользователей...")

    for uid in users:
        try:
            await _send_one(call.bot, uid, text, file_id, media_type, caption, user_kb)
            ok += 1
            await asyncio.sleep(0.04)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await _send_one(call.bot, uid, text, file_id, media_type, caption, user_kb)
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