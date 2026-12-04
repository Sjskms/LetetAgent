import html
import logging
import re
from datetime import datetime, timezone
from urllib.parse import quote
from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    KeyboardButtonRequestUsers,
    Message,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from config import ADMIN_IDS, bot_config
from data.database import Database
from Payment.common import fmt_price, format_user_label, log_event, short_preview

router = Router()
logger = logging.getLogger(__name__)
AUTHOR_MARKER = "\n\n👤 Автор вопроса:"
MAX_CAPTION_LEN = 1024


class SendMsgState(StatesGroup):
    waiting_recipient = State()


class AskState(StatesGroup):
    question = State()


class ReplyState(StatesGroup):
    answer = State()


class ChangeLinkState(StatesGroup):
    custom_token = State()


def supports_caption(message: Message) -> bool:
    return bool(
        message.photo
        or message.video
        or message.animation
        or message.document
        or message.audio
        or message.voice
    )


def extract_question_payload(message: Message) -> tuple[str, str | None, str | None]:
    if message.text:
        return "text", message.text, None
    if message.photo:
        return "photo", message.caption, message.photo[-1].file_id
    if message.video:
        return "video", message.caption, message.video.file_id
    if message.animation:
        return "animation", message.caption, message.animation.file_id
    if message.document:
        return "document", message.caption, message.document.file_id
    if message.audio:
        return "audio", message.caption, message.audio.file_id
    if message.voice:
        return "voice", message.caption, message.voice.file_id
    if message.sticker:
        return "sticker", None, message.sticker.file_id
    if message.video_note:
        return "video_note", None, message.video_note.file_id
    return "other", message.caption, None


def build_labeled_caption(plain_header: str, html_header: str, raw_caption: str | None) -> str | None:
    if not raw_caption:
        return html_header
    if len(plain_header) + 2 + len(raw_caption) > MAX_CAPTION_LEN:
        return None
    return f"{html_header}\n\n{html.escape(raw_caption)}"


async def can_use_delete(db: Database, user_id: int) -> tuple[bool, str]:
    mode = bot_config.get("delete_mode", "premium")
    if mode == "off":
        return False, "Удаление вопросов отключено администратором."
    if mode == "all":
        return True, ""
    if mode == "admin":
        if user_id in ADMIN_IDS:
            return True, ""
        return False, "Удаление вопросов доступно только администраторам."
    if await db.is_premium(user_id):
        return True, ""
    return False, "⭐ Удаление вопросов доступно только Premium-пользователям."


def should_show_delete_btn(user_id: int) -> bool:
    mode = bot_config.get("delete_mode", "premium")
    if mode == "off":
        return False
    if mode == "admin" and user_id not in ADMIN_IDS:
        return False
    return True


async def user_link(bot, db: Database, user_id: int) -> str:
    row = await db.get_user(user_id)
    if row is None:
        raise ValueError(f"Пользователь {user_id} не найден в базе данных")
    me = await bot.get_me()
    return f"https://t.me/{me.username}?start={row['link_token']}"


def main_kb(link: str):
    share_text = "Задай мне анонимный вопрос! Отвечу честно 👇"
    share_url = f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💌 Отправить сообщение", callback_data="send_msg")],
        [InlineKeyboardButton(text="🔗 Скопировать ссылку", copy_text=CopyTextButton(text=link))],
        [InlineKeyboardButton(text="📤 Поделиться ссылкой", url=share_url)],
        [InlineKeyboardButton(text="❓ Как получить вопросы?", callback_data="how")],
        [InlineKeyboardButton(text="⭐ Купить Premium", callback_data="buy_premium")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile")],
        [InlineKeyboardButton(text="✏️ Изменить ссылку", callback_data="change_link")],
    ])


def select_recipient_reply_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text="Выбрать пользователя",
                    request_users=KeyboardButtonRequestUsers(
                        request_id=1,
                        user_is_bot=False,
                        max_quantity=1,
                        request_name=True,
                        request_username=True,
                    ),
                )
            ],
            [KeyboardButton(text="Отмена")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def home_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")
    ]])


def profile_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭐ Купить Premium", callback_data="buy_premium")],
        [InlineKeyboardButton(text="👥 Реферальная система", callback_data="referral_info")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


def link_change_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎲 Случайная ссылка", callback_data="change_link_random")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
    ])


def question_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="💬 Ответить", callback_data=f"reply:{qid}"),
        InlineKeyboardButton(text="🕵 Кто это?", callback_data=f"who:{qid}"),
    ]])


def revealed_kb(qid: int, author_url: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Профиль автора", url=author_url)],
        [InlineKeyboardButton(text="💬 Ответить", callback_data=f"reply:{qid}")],
        [InlineKeyboardButton(text="🔒 Скрыть информацию", callback_data=f"hide:{qid}")],
    ])


def again_kb(link: str):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❓ Задать ещё вопрос", url=link)
    ]])


def sender_delete_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_ask:{qid}")
    ]])


def sender_confirm_delete_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"del_yes:{qid}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"del_no:{qid}"),
    ]])


def recipient_restore_kb(qid: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="♻️ Восстановить", callback_data=f"restore:{qid}")
    ]])


async def send_stored_question_to_recipient(
    bot,
    recipient_id: int,
    content_type: str,
    text_content: str | None,
    file_id: str | None,
    qid: int | None = None,
) -> tuple[int, int | None]:
    rec_plain = "💌 Вам отправили новый вопрос!"
    rec_html = "💌 <b>Вам отправили новый вопрос!</b>"
    markup = question_kb(qid) if qid is not None else None

    if content_type == "text":
        sent = await bot.send_message(
            recipient_id,
            f"{rec_html}\n\n{html.escape(text_content or '')}",
            parse_mode="HTML",
            reply_markup=markup,
        )
        return sent.message_id, None

    caption_types = {
        "photo": bot.send_photo,
        "video": bot.send_video,
        "animation": bot.send_animation,
        "document": bot.send_document,
        "audio": bot.send_audio,
        "voice": bot.send_voice,
    }

    if content_type in caption_types and file_id:
        caption = build_labeled_caption(rec_plain, rec_html, text_content)
        sender_fn = caption_types[content_type]
        if caption is not None:
            sent = await sender_fn(
                recipient_id,
                file_id,
                caption=caption,
                parse_mode="HTML",
                reply_markup=markup,
            )
            return sent.message_id, None
        else:
            notice = await bot.send_message(recipient_id, rec_html, parse_mode="HTML")
            notice_id = notice.message_id
            sent = await sender_fn(
                recipient_id,
                file_id,
                caption=html.escape(text_content) if text_content else None,
                parse_mode="HTML" if text_content else None,
                reply_to_message_id=notice_id,
                reply_markup=markup,
            )
            return sent.message_id, notice_id

    notice = await bot.send_message(recipient_id, rec_html, parse_mode="HTML")
    notice_id = notice.message_id
    if content_type == "sticker" and file_id:
        sent = await bot.send_sticker(recipient_id, file_id, reply_to_message_id=notice_id, reply_markup=markup)
    elif content_type == "video_note" and file_id:
        sent = await bot.send_video_note(recipient_id, file_id, reply_to_message_id=notice_id, reply_markup=markup)
    else:
        sent = await bot.send_message(
            recipient_id,
            html.escape(text_content or "[Медиасообщение]"),
            parse_mode="HTML",
            reply_to_message_id=notice_id,
            reply_markup=markup,
        )
    return sent.message_id, notice_id


async def deliver_pending_messages(bot, db: Database, recipient_id: int):
    """Отправляет пользователю все отложенные анонимные сообщения при его первом /start."""
    pending = await db.get_pending_messages(recipient_id)
    if not pending:
        return

    for item in pending:
        try:
            q_mid, notice_mid = await send_stored_question_to_recipient(
                bot,
                recipient_id,
                item["content_type"] or "text",
                item["text_content"],
                item["file_id"],
                qid=None,
            )
            qid = await db.add_delivered_question(
                sender_id=item["sender_id"],
                recipient_id=recipient_id,
                sender_message_id=item["sender_message_id"] or 0,
                question_message_id=q_mid,
                notice_message_id=notice_mid,
                content_type=item["content_type"],
                text_content=item["text_content"],
                file_id=item["file_id"],
            )
            await bot.edit_message_reply_markup(
                chat_id=recipient_id,
                message_id=q_mid,
                reply_markup=question_kb(qid),
            )
            await db.delete_pending_message(item["id"])
        except Exception as e:
            logger.warning("Ошибка доставки отложенного сообщения #%s для %s: %s", item["id"], recipient_id, e)


async def send_sender_confirmation(
    message: Message,
    snd_html: str,
    snd_plain: str,
    del_markup: InlineKeyboardMarkup | None = None,
) -> int:
    if message.text:
        confirm = await message.answer(
            f"{snd_html}\n\n{html.escape(message.text)}",
            parse_mode="HTML",
            reply_markup=del_markup,
        )
        return confirm.message_id
    if supports_caption(message):
        sender_caption = build_labeled_caption(snd_plain, snd_html, message.caption)
        if sender_caption is not None:
            confirm = await message.bot.copy_message(
                chat_id=message.chat.id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                caption=sender_caption,
                parse_mode="HTML",
                reply_markup=del_markup,
            )
            return confirm.message_id
        media_copy = await message.bot.copy_message(
            chat_id=message.chat.id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        confirm = await message.answer(
            f"{snd_html}\n\n<i>Медиасообщение с текстом отправлено.</i>",
            parse_mode="HTML",
            reply_to_message_id=media_copy.message_id,
            reply_markup=del_markup,
        )
        return confirm.message_id

    media_copy = await message.bot.copy_message(
        chat_id=message.chat.id,
        from_chat_id=message.chat.id,
        message_id=message.message_id,
    )
    confirm = await message.answer(
        snd_html,
        parse_mode="HTML",
        reply_to_message_id=media_copy.message_id,
        reply_markup=del_markup,
    )
    return confirm.message_id


async def render_home(message: Message, db: Database, user_id: int, edit: bool = False):
    created, _ = await db.get_or_create_user(
        user_id,
        message.from_user.full_name if message.from_user.id == user_id else "Пользователь",
        message.from_user.username if message.from_user.id == user_id else None,
    )
    if created and message.from_user.id == user_id:
        await log_event(
            message.bot,
            "new_user",
            f"👤 <b>Новый пользователь</b>\n"
            f"Пользователь: {format_user_label(user_id, message.from_user.full_name, message.from_user.username)}",
        )
    link = await user_link(message.bot, db, user_id)
    text = (
        "Добро пожаловать в бота анонимных вопросов! 💌\n\n"
        f"Твоя персональная ссылка:\n<code>{html.escape(link)}</code>\n\n"
        "Размести её в профиле или отправь друзьям, чтобы получать вопросы!"
    )
    if edit:
        try:
            await message.edit_text(text, reply_markup=main_kb(link), parse_mode="HTML")
            return
        except Exception:
            pass
    await message.answer(text, reply_markup=main_kb(link), parse_mode="HTML")


def get_question_body(message: Message) -> str:
    text = message.text or message.caption or ""
    header = "💌 Вам отправили новый вопрос!"
    if text.startswith(header):
        text = text[len(header):].lstrip("\n")
    if AUTHOR_MARKER in text:
        text = text.split(AUTHOR_MARKER, 1)[0]
    return text


@router.callback_query(F.data == "home")
async def cb_home(call: CallbackQuery, db: Database, state: FSMContext):
    await state.clear()
    await render_home(call.message, db, call.from_user.id, edit=True)
    await call.answer()


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext, db: Database):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=ReplyKeyboardRemove())
    await render_home(message, db, message.from_user.id)


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, db: Database):
    await state.clear()
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""
    token = payload[2:] if payload.startswith("q_") else (payload or None)

    created, _ = await db.get_or_create_user(
        message.from_user.id,
        message.from_user.full_name,
        message.from_user.username,
        token,
    )
    if created:
        ref_line = ""
        if token:
            ref_user = await db.get_user_by_token(token)
            if ref_user and ref_user["user_id"] != message.from_user.id:
                ref_line = f"\nПригласил: {format_user_label(ref_user['user_id'], ref_user['user_name'], ref_user['username'])}"
        await log_event(
            message.bot,
            "new_user",
            f"👤 <b>Новый пользователь</b>\n"
            f"Пользователь: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}"
            f"{ref_line}",
        )

    # Доставляем накопившиеся отложенные анонимные сообщения (если есть).
    await deliver_pending_messages(message.bot, db, message.from_user.id)

    if token:
        target = await db.get_user_by_token(token)
        if not target:
            await message.answer("❌ Эта ссылка недействительна или больше не активна.")
            await render_home(message, db, message.from_user.id)
            return
        if target["user_id"] == message.from_user.id:
            await message.answer("❌ Нельзя задавать анонимные вопросы самому себе!")
            await render_home(message, db, message.from_user.id)
            return

        if bot_config.get("notify_link_visit", True):
            try:
                await message.bot.send_message(target["user_id"], "👀 Кто-то перешёл по твоей ссылке!")
            except Exception:
                pass

        me = await message.bot.get_me()
        await state.update_data(
            recipient_id=target["user_id"],
            recipient_link=f"https://t.me/{me.username}?start={target['link_token']}",
        )
        await state.set_state(AskState.question)
        await message.answer(
            "Напишите вопрос одним сообщением (текст, фото, видео, голос или стикер).\n"
            "Он будет доставлен анонимно 💌\n\nДля отмены введите /cancel."
        )
        return

    await render_home(message, db, message.from_user.id)


# --- Выбор получателя по контакту или пересланному сообщению ---

@router.callback_query(F.data == "send_msg")
async def send_msg_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(SendMsgState.waiting_recipient)
    await call.message.answer(
        "💌 <b>Отправка анонимного сообщения</b>\n\n"
        "Выберите получателя одним из способов:\n"
        "1. Нажмите кнопку <b>«Выбрать пользователя»</b> под строкой ввода.\n"
        "2. Или <b>перешлите</b> сюда любое сообщение от нужного человека.\n\n"
        "Для отмены нажмите «Отмена» или введите /cancel.",
        parse_mode="HTML",
        reply_markup=select_recipient_reply_kb(),
    )
    await call.answer()


@router.message(SendMsgState.waiting_recipient, F.users_shared)
async def recipient_via_users_shared(message: Message, state: FSMContext, db: Database):
    shared = message.users_shared
    if not shared or not shared.users:
        await message.answer("Не удалось получить пользователя. Попробуйте выбрать ещё раз.")
        return

    chosen = shared.users[0]
    recipient_id = chosen.user_id

    if recipient_id == message.from_user.id:
        await state.clear()
        await message.answer(
            "❌ Нельзя отправлять анонимные сообщения самому себе!",
            reply_markup=ReplyKeyboardRemove(),
        )
        await render_home(message, db, message.from_user.id)
        return

    name_parts = [p for p in (chosen.first_name, chosen.last_name) if p]
    recipient_name = " ".join(name_parts) if name_parts else None
    recipient_username = chosen.username

    await state.update_data(
        recipient_id=recipient_id,
        recipient_name=recipient_name,
        recipient_username=recipient_username,
    )
    await state.set_state(AskState.question)

    label = recipient_name or (f"@{recipient_username}" if recipient_username else f"ID {recipient_id}")
    await message.answer(
        f"✅ Получатель выбран: <b>{html.escape(label)}</b>\n\n"
        "Напишите ваше анонимное сообщение одним сообщением (текст, фото, видео, голос или стикер).\n"
        "Для отмены введите /cancel.",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(SendMsgState.waiting_recipient, F.forward_origin)
async def recipient_via_forward(message: Message, state: FSMContext, db: Database):
    origin = message.forward_origin

    if isinstance(origin, MessageOriginHiddenUser):
        await message.answer(
            "🔒 Профиль этого пользователя скрыт настройками приватности Telegram, поэтому его ID недоступен при пересылке.\n\n"
            "Пожалуйста, воспользуйтесь кнопкой <b>«Выбрать пользователя»</b> под строкой ввода.",
            parse_mode="HTML",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    if isinstance(origin, (MessageOriginChat, MessageOriginChannel)):
        await message.answer(
            "❌ Это сообщение переслано из канала или группы, а не от конкретного пользователя.\n"
            "Перешлите личное сообщение от человека или нажмите <b>«Выбрать пользователя»</b> под строкой ввода.",
            parse_mode="HTML",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    if not isinstance(origin, MessageOriginUser):
        await message.answer(
            "❌ Не удалось определить автора сообщения. Воспользуйтесь кнопкой <b>«Выбрать пользователя»</b>.",
            parse_mode="HTML",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    sender = origin.sender_user
    if sender.is_bot:
        await message.answer(
            "❌ Нельзя отправлять анонимные сообщения ботам. Выберите реального пользователя.",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    recipient_id = sender.id
    if recipient_id == message.from_user.id:
        await state.clear()
        await message.answer(
            "❌ Нельзя отправлять анонимные сообщения самому себе!",
            reply_markup=ReplyKeyboardRemove(),
        )
        await render_home(message, db, message.from_user.id)
        return

    await state.update_data(
        recipient_id=recipient_id,
        recipient_name=sender.full_name,
        recipient_username=sender.username,
    )
    await state.set_state(AskState.question)

    label = sender.full_name or (f"@{sender.username}" if sender.username else f"ID {recipient_id}")
    await message.answer(
        f"✅ Получатель выбран: <b>{html.escape(label)}</b>\n\n"
        "Напишите ваше анонимное сообщение одним сообщением (текст, фото, видео, голос или стикер).\n"
        "Для отмены введите /cancel.",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(SendMsgState.waiting_recipient, F.text == "Отмена", ~F.forward_origin)
async def send_msg_cancel(message: Message, state: FSMContext, db: Database):
    await state.clear()
    await message.answer("Отправка отменена.", reply_markup=ReplyKeyboardRemove())
    await render_home(message, db, message.from_user.id)


@router.message(SendMsgState.waiting_recipient, ~F.text.startswith("/"))
async def send_msg_invalid_input(message: Message):
    await message.answer(
        "Пожалуйста, нажмите кнопку <b>«Выбрать пользователя»</b> под строкой ввода "
        "или перешлите сообщение от получателя.\n"
        "Для отмены нажмите «Отмена».",
        parse_mode="HTML",
        reply_markup=select_recipient_reply_kb(),
    )


# --- Вопросы и ответы ---

@router.message(AskState.question, ~F.text.startswith("/"))
async def receive_question(message: Message, state: FSMContext, db: Database):
    data = await state.get_data()
    recipient_id = data.get("recipient_id")
    if not recipient_id:
        await state.clear()
        await message.answer("Ошибка: адресат не найден.")
        await render_home(message, db, message.from_user.id)
        return

    rec_plain = "💌 Вам отправили новый вопрос!"
    rec_html = "💌 <b>Вам отправили новый вопрос!</b>"
    snd_plain = "💌 Вы отправили вопрос!"
    snd_html = "💌 <b>Вы отправили вопрос!</b>"

    content_type, text_content, file_id = extract_question_payload(message)
    target = await db.get_user(recipient_id)

    # Получателя ещё нет в базе -> сохраняем как отложенное сообщение
    if not target:
        pid = await db.add_pending_message(
            sender_id=message.from_user.id,
            recipient_id=recipient_id,
            sender_message_id=message.message_id,
            content_type=content_type,
            text_content=text_content,
            file_id=file_id,
        )
        confirm_msg_id = await send_sender_confirmation(
            message,
            "⏳ <b>Сообщение сохранено и ждёт получателя!</b>",
            "⏳ Сообщение сохранено и ждёт получателя!",
            del_markup=None,
        )
        await db.update_pending_sender_message_id(pid, confirm_msg_id)

        preview = short_preview(text_content)
        msg_body = f"\nТекст: <blockquote>{preview}</blockquote>" if preview else ""
        await log_event(
            message.bot,
            "new_message",
            f"⏳ <b>Отложенное сообщение #{pid}</b>\n"
            f"От: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
            f"Кому (ещё не в боте): {format_user_label(recipient_id, data.get('recipient_name'), data.get('recipient_username'))}\n"
            f"Тип: <code>{content_type}</code>"
            f"{msg_body}",
        )

        try:
            await message.delete()
        except Exception:
            pass

        invite_link = await user_link(message.bot, db, message.from_user.id)
        share_text = "Тебе пришло анонимное сообщение! Запусти бота, чтобы прочитать его 💌"
        share_url = f"https://t.me/share/url?url={quote(invite_link)}&text={quote(share_text)}"
        invite_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Скопировать приглашение", copy_text=CopyTextButton(text=invite_link))],
            [InlineKeyboardButton(text="📤 Отправить другу", url=share_url)],
            [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
        ])
        await message.answer(
            "🔔 Этот пользователь ещё не запускал бота.\n\n"
            "Мы сохранили ваше сообщение и <b>автоматически доставим</b> его, как только он впервые нажмёт /start.\n\n"
            f"Пригласите друга по ссылке:\n<code>{html.escape(invite_link)}</code>",
            parse_mode="HTML",
            reply_markup=invite_kb,
        )
        await state.clear()
        return

    notice_id = None
    try:
        if message.text:
            sent = await message.bot.send_message(
                recipient_id,
                f"{rec_html}\n\n{html.escape(message.text)}",
                parse_mode="HTML",
            )
        elif supports_caption(message):
            caption = build_labeled_caption(rec_plain, rec_html, message.caption)
            if caption is not None:
                sent = await message.bot.copy_message(
                    chat_id=recipient_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=caption,
                    parse_mode="HTML",
                )
            else:
                notice = await message.bot.send_message(recipient_id, rec_html, parse_mode="HTML")
                notice_id = notice.message_id
                sent = await message.bot.copy_message(
                    chat_id=recipient_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_to_message_id=notice_id,
                )
        else:
            notice = await message.bot.send_message(recipient_id, rec_html, parse_mode="HTML")
            notice_id = notice.message_id
            sent = await message.bot.copy_message(
                chat_id=recipient_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                reply_to_message_id=notice_id,
            )

        qid = await db.add_delivered_question(
            sender_id=message.from_user.id,
            recipient_id=recipient_id,
            sender_message_id=message.message_id,
            question_message_id=sent.message_id,
            notice_message_id=notice_id,
            content_type=content_type,
            text_content=text_content,
            file_id=file_id,
        )
        await message.bot.edit_message_reply_markup(
            chat_id=recipient_id,
            message_id=sent.message_id,
            reply_markup=question_kb(qid),
        )
    except Exception:
        await message.answer("Не удалось отправить вопрос. Возможно, пользователь заблокировал бота.")
        await state.clear()
        return

    rec_label = format_user_label(
        recipient_id,
        target["user_name"],
        target["username"],
    )
    preview = short_preview(text_content)
    msg_body = f"\nТекст: <blockquote>{preview}</blockquote>" if preview else ""
    await log_event(
        message.bot,
        "new_message",
        f"💌 <b>Новое сообщение #{qid}</b>\n"
        f"От: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
        f"Кому: {rec_label}\n"
        f"Тип: <code>{content_type}</code>"
        f"{msg_body}",
    )

    del_markup = sender_delete_kb(qid) if should_show_delete_btn(message.from_user.id) else None
    confirm_msg_id = await send_sender_confirmation(message, snd_html, snd_plain, del_markup=del_markup)
    await db.update_sender_message_id(qid, confirm_msg_id)

    try:
        await message.delete()
    except Exception:
        pass

    await render_home(message, db, message.from_user.id)
    await state.clear()


@router.callback_query(F.data.startswith("del_ask:"))
async def del_ask(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return

    q = await db.get_message(qid)
    if not q or q["sender_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if q["is_deleted"]:
        await call.answer("Этот вопрос уже удалён.", show_alert=True)
        return

    allowed, reason = await can_use_delete(db, call.from_user.id)
    if not allowed:
        await call.answer(reason, show_alert=True)
        return

    try:
        await call.message.edit_reply_markup(reply_markup=sender_confirm_delete_kb(qid))
        await call.answer("Подтвердите удаление")
    except Exception:
        await call.answer("Не удалось обновить кнопки.", show_alert=True)


@router.callback_query(F.data.startswith("del_no:"))
async def del_cancel(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return

    q = await db.get_message(qid)
    if not q or q["sender_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return

    show_del = should_show_delete_btn(call.from_user.id)
    try:
        await call.message.edit_reply_markup(
            reply_markup=sender_delete_kb(qid) if show_del else None
        )
    except Exception:
        pass
    await call.answer("Удаление отменено")


@router.callback_query(F.data.startswith("del_yes:"))
async def del_confirm(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return

    q = await db.get_message(qid)
    if not q or q["sender_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if q["is_deleted"]:
        await call.answer("Вопрос уже удалён.", show_alert=True)
        return

    allowed, reason = await can_use_delete(db, call.from_user.id)
    if not allowed:
        await call.answer(reason, show_alert=True)
        return

    for mid in (q["question_message_id"], q["notice_message_id"]):
        if not mid:
            continue
        try:
            await call.bot.delete_message(chat_id=q["recipient_id"], message_id=mid)
        except TelegramBadRequest as e:
            err = str(e).lower()
            if "message to delete not found" in err or "message_id_invalid" in err:
                continue
            await call.answer("Не удалось удалить: возможно, прошло более 48 часов.", show_alert=True)
            return
        except Exception:
            await call.answer("Ошибка при удалении сообщения у получателя.", show_alert=True)
            return

    await db.mark_deleted(qid)

    deleted_sender_text = "🗑 <b>Вопрос удалён у получателя.</b>"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=deleted_sender_text, parse_mode="HTML", reply_markup=None)
        else:
            await call.message.edit_text(deleted_sender_text, parse_mode="HTML", reply_markup=None)
    except Exception:
        pass

    restore_enabled = bool(bot_config.get("restore_enabled", True))
    can_restore = restore_enabled and q["content_type"] not in (None, "other")
    if can_restore:
        try:
            await call.bot.send_message(
                chat_id=q["recipient_id"],
                text="🗑 <b>Отправитель удалил свой вопрос.</b>",
                parse_mode="HTML",
                reply_markup=recipient_restore_kb(qid),
            )
        except Exception:
            pass

    await call.answer("Вопрос удалён у получателя")


@router.callback_query(F.data.startswith("restore:"))
async def restore_question(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return

    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if not q["is_deleted"]:
        await call.answer("Этот вопрос уже восстановлен.", show_alert=True)
        return

    if not bot_config.get("restore_enabled", True):
        await call.answer("Восстановление вопросов отключено администратором.", show_alert=True)
        return

    if not await db.is_premium(call.from_user.id):
        await call.answer("⭐ Восстановление вопросов доступно только Premium-пользователям.", show_alert=True)
        return

    try:
        if q["content_type"] == "text":
            restored_text = f"💌 <b>Вам отправили новый вопрос!</b>\n\n{html.escape(q['text_content'] or '')}"
            await call.message.edit_text(
                restored_text,
                parse_mode="HTML",
                reply_markup=question_kb(qid),
            )
            await db.mark_restored(qid, call.message.message_id, None)
        else:
            new_q_mid, new_notice_mid = await send_stored_question_to_recipient(
                call.bot,
                q["recipient_id"],
                q["content_type"],
                q["text_content"],
                q["file_id"],
                qid=qid,
            )
            await db.mark_restored(qid, new_q_mid, new_notice_mid)
            try:
                await call.message.delete()
            except Exception:
                pass
    except Exception:
        await call.answer("Не удалось восстановить вопрос.", show_alert=True)
        return

    await call.answer("Вопрос восстановлен ✅")


@router.callback_query(F.data.startswith("reply:"))
async def reply_start(call: CallbackQuery, state: FSMContext, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id or q["is_deleted"]:
        await call.answer("Вопрос не найден или был удалён.", show_alert=True)
        return
    await state.update_data(qid=qid, sender_id=q["sender_id"], sender_message_id=q["sender_message_id"])
    await state.set_state(ReplyState.answer)
    await call.message.answer("Напишите ответ одним сообщением. Для отмены используйте /cancel.")
    await call.answer()


@router.message(ReplyState.answer, ~F.text.startswith("/"))
async def send_reply(message: Message, state: FSMContext, db: Database):
    data = await state.get_data()
    qid = data.get("qid")
    sender_id = data.get("sender_id")
    sender_message_id = data.get("sender_message_id")
    if not sender_id:
        await state.clear()
        await message.answer("Не удалось определить автора вопроса.")
        return

    link = await user_link(message.bot, db, message.from_user.id)
    ans_plain = "💌 Вам ответили на вопрос!"
    ans_html = "💌 <b>Вам ответили на вопрос!</b>"
    reply_type, reply_text, _ = extract_question_payload(message)

    async def try_send_with_or_without_reply(send_fn):
        try:
            if sender_message_id:
                return await send_fn(reply_to=sender_message_id)
            return await send_fn(reply_to=None)
        except TelegramBadRequest:
            return await send_fn(reply_to=None)

    try:
        if message.text:
            async def _send_text(reply_to):
                kwargs = {
                    "chat_id": sender_id,
                    "text": f"{ans_html}\n\n{html.escape(message.text)}",
                    "parse_mode": "HTML",
                    "reply_markup": again_kb(link),
                }
                if reply_to:
                    kwargs["reply_to_message_id"] = reply_to
                return await message.bot.send_message(**kwargs)
            await try_send_with_or_without_reply(_send_text)
        elif supports_caption(message):
            caption = build_labeled_caption(ans_plain, ans_html, message.caption)
            if caption is not None:
                async def _copy_cap(reply_to):
                    kwargs = {
                        "chat_id": sender_id,
                        "from_chat_id": message.chat.id,
                        "message_id": message.message_id,
                        "caption": caption,
                        "parse_mode": "HTML",
                        "reply_markup": again_kb(link),
                    }
                    if reply_to:
                        kwargs["reply_to_message_id"] = reply_to
                    return await message.bot.copy_message(**kwargs)
                await try_send_with_or_without_reply(_copy_cap)
            else:
                async def _send_split(reply_to):
                    nk = {"chat_id": sender_id, "text": ans_html, "parse_mode": "HTML"}
                    if reply_to:
                        nk["reply_to_message_id"] = reply_to
                    notice = await message.bot.send_message(**nk)
                    return await message.bot.copy_message(
                        chat_id=sender_id,
                        from_chat_id=message.chat.id,
                        message_id=message.message_id,
                        reply_to_message_id=notice.message_id,
                        reply_markup=again_kb(link),
                    )
                await try_send_with_or_without_reply(_send_split)
        else:
            async def _send_other(reply_to):
                nk = {"chat_id": sender_id, "text": ans_html, "parse_mode": "HTML"}
                if reply_to:
                    nk["reply_to_message_id"] = reply_to
                notice = await message.bot.send_message(**nk)
                return await message.bot.copy_message(
                    chat_id=sender_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_to_message_id=notice.message_id,
                    reply_markup=again_kb(link),
                )
            await try_send_with_or_without_reply(_send_other)

        await message.answer("Ответ отправлен ✅")

        author_user = await db.get_user(sender_id)
        author_label = format_user_label(
            sender_id,
            author_user["user_name"] if author_user else None,
            author_user["username"] if author_user else None,
        )
        preview = short_preview(reply_text)
        ans_body = f"\nТекст: <blockquote>{preview}</blockquote>" if preview else ""
        q_part = f" на вопрос #{qid}" if qid else ""
        await log_event(
            message.bot,
            "new_reply",
            f"💬 <b>Новый ответ{q_part}</b>\n"
            f"Ответил: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
            f"Автору вопроса: {author_label}\n"
            f"Тип: <code>{reply_type}</code>"
            f"{ans_body}",
        )
    except Exception:
        await message.answer("Не удалось отправить ответ. Возможно, автор заблокировал бота.")
    await state.clear()


@router.callback_query(F.data.startswith("who:"))
async def who(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id or q["is_deleted"]:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if not await db.is_premium(call.from_user.id):
        await call.answer("Функция доступна только Premium-пользователям.", show_alert=True)
        return
    sender = await db.get_user(q["sender_id"])
    if not sender:
        await call.answer("Автор не найден.", show_alert=True)
        return

    name = html.escape(sender["user_name"] or "Без имени")
    username = sender["username"]
    username_text = f" (@{html.escape(username)})" if username else ""
    author_url = f"https://t.me/{username}" if username else f"tg://user?id={sender['user_id']}"

    if call.message.text is None and call.message.caption is None:
        raw_user = f"@{username}" if username else (sender["user_name"] or str(sender["user_id"]))
        await call.answer(f"Автор вопроса: {raw_user}", show_alert=True)
        return

    body = html.escape(get_question_body(call.message))
    body_block = f"\n\n{body}" if body else ""
    text = f"💌 <b>Вам отправили новый вопрос!</b>{body_block}{AUTHOR_MARKER} {name}{username_text}"

    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=text, parse_mode="HTML", reply_markup=revealed_kb(qid, author_url))
        else:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=revealed_kb(qid, author_url))
        await call.answer()
    except Exception:
        await call.answer("Не удалось обновить сообщение.", show_alert=True)


@router.callback_query(F.data.startswith("hide:"))
async def hide_who(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return

    body = html.escape(get_question_body(call.message))
    text = "💌 <b>Вам отправили новый вопрос!</b>"
    if body:
        text += f"\n\n{body}"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=text, parse_mode="HTML", reply_markup=question_kb(qid))
        else:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=question_kb(qid))
        await call.answer("Информация скрыта")
    except Exception:
        await call.answer("Не удалось обновить сообщение.", show_alert=True)


# --- Меню пользователя, профиль и реферальная система ---

@router.callback_query(F.data == "how")
async def how(call: CallbackQuery):
    text = (
        "❓ <b>Как получить вопросы?</b>\n\n"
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
    status = "Не активен ❌"
    if premium:
        try:
            end = datetime.fromisoformat(premium["expires_at"])
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            delta = end - datetime.now(timezone.utc)
            if delta.total_seconds() > 0:
                days, remainder = divmod(int(delta.total_seconds()), 86400)
                hours = remainder // 3600
                status = f"Активен ⭐ — ещё {days} дн. {hours} ч."
        except (ValueError, TypeError):
            pass

    text = (
        "👤 <b>Профиль</b>\n\n"
        f"💰 Баланс: <b>{fmt_price(row['balance'])} ₽</b>\n"
        f"Premium: <b>{status}</b>\n"
        f"Получено вопросов: <b>{row['received_messages']}</b>\n"
        f"Отправлено вопросов: <b>{row['sent_messages']}</b>\n"
        f"Приглашено пользователей: <b>{row['invited_users']}</b>"
    )
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=profile_kb())
    await call.answer()


@router.callback_query(F.data == "referral_info")
async def referral_info(call: CallbackQuery, db: Database):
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
        ern = fmt_price(stats[f"l{lvl_num}_earned"])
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
        + f"\n\n🔗 <b>Ваша ссылка:</b>\n<code>{html.escape(link)}</code>\n"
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
        "✏️ <b>Изменение ссылки</b>\n\n"
        "Отправьте желаемый код: 3–20 символов, латинские буквы, цифры, дефис или подчёркивание.",
        parse_mode="HTML",
        reply_markup=link_change_kb(),
    )
    await call.answer()


@router.message(ChangeLinkState.custom_token, ~F.text.startswith("/"))
async def process_custom_link(message: Message, state: FSMContext, db: Database):
    token = (message.text or "").strip()
    if not 3 <= len(token) <= 20 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        await message.answer("❌ Код должен быть длиной 3–20 символов и содержать только латиницу, цифры, _ или -.")
        return

    if not await db.set_custom_token(message.from_user.id, token):
        await message.answer("❌ Этот код уже занят. Попробуйте другой.")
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
