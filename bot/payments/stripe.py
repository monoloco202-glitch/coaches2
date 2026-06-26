import stripe
from bot.config import settings

stripe.api_key = settings.STRIPE_SECRET_KEY

PRICE_MAP = {
    100: 500,
    500: 2000,
    1000: 3500,
}


async def create_checkout_session(
    user_telegram_id: int,
    tokens: int,
    price_cents: int,
) -> str:
    """Create a Stripe Checkout Session and return the URL."""
    session = stripe.checkout.Session.create(
        payment_method_types=["card"],
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {"name": f"{tokens} tokens — Coaching Bot"},
                "unit_amount": price_cents,
            },
            "quantity": 1,
        }],
        mode="payment",
        success_url=f"https://t.me/{settings.BOT_USERNAME}?start=paid",
        cancel_url=f"https://t.me/{settings.BOT_USERNAME}",
        metadata={
            "user_telegram_id": str(user_telegram_id),
            "tokens": str(tokens),
        },
    )
    return session.url


def verify_webhook(payload: bytes, sig_header: str) -> dict:
    """Verify Stripe webhook signature and return event dict."""
    return stripe.Webhook.construct_event(
        payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
    )
