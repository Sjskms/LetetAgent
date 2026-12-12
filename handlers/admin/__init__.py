python
from . import ( 
    askall,
    balance,
    broadcast,
    complaints,
    menu,
    payments,
    rating,          
    referral,
    settings,
)

router = Router()
router.include_router(menu.router)
router.include_router(complaints.router)
router.include_router(settings.router)
router.include_router(balance.router)
router.include_router(payments.router)
router.include_router(referral.router)
router.include_router(rating.router)    
router.include_router(broadcast.router)
router.include_router(askall.router)