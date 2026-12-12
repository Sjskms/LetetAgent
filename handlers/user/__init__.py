from aiogram import Router
from keyboard.user_kb import question_kb  # noqa: E402,F401

# Собираем один роутер из подмодулей
from . import (  # noqa: E402
    complaint,
    delete,
    menu,
    question,
    rating,
    recipient,
    reply,
    reveal,
    start,
)

router = Router()
router.include_router(start.router)
router.include_router(recipient.router)
router.include_router(question.router)
router.include_router(reply.router)
router.include_router(delete.router)
router.include_router(reveal.router)
router.include_router(complaint.router)
router.include_router(menu.router)
router.include_router(rating.router)

# Реэкспорт публичных имён, которые используются в других частях проекта
# (handlers/admin/* и т.п.)
from .start import render_home, deliver_pending_messages  # noqa: E402,F401
from .rating import render_rating  # noqa: E402,F401
from .common import (  # noqa: E402,F401
    AskState,
    ReplyState,
    SendMsgState,
    ChangeLinkState,
    extract_question_payload,
    user_link,
    notify_if_banned,
    send_stored_question_to_recipient,
    supports_caption,
    build_labeled_caption,
)
from .delete import can_use_delete, should_show_delete_btn  # noqa: E402,F401