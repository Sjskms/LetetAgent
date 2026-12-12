from aiogram import Router

from Payment import card, cb, common, yookassa,stars


router = Router()
router.include_router(common.router)
router.include_router(card.router)
router.include_router(cb.router)
router.include_router(yookassa.router)
router.include_router(stars.router)
