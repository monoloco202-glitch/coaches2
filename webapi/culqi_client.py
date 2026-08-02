import time
import httpx
from bot.config import settings

CULQI_BASE = "https://api.culqi.com/v2"


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.CULQI_SECRET_KEY}"}


async def create_order(
    *, amount_centimos: int, description: str, order_number: str,
    first_name: str, last_name: str, email: str, phone_number: str,
) -> dict:
    payload = {
        "amount": amount_centimos,
        "currency_code": "PEN",
        "description": description,
        "order_number": order_number,
        "client_details": {
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone_number": phone_number,
        },
        "expiration_date": int(time.time()) + 1800,
        "confirm": False,
    }
    async with httpx.AsyncClient(timeout=30) as http:
        resp = await http.post(f"{CULQI_BASE}/orders", json=payload, headers=_headers())
    resp.raise_for_status()
    return resp.json()


async def attach_order_metadata(order_id: str, metadata: dict) -> dict:
    async with httpx.AsyncClient(timeout=30) as http:
        resp = await http.patch(
            f"{CULQI_BASE}/orders/{order_id}",
            json={"metadata": metadata},
            headers=_headers(),
        )
    resp.raise_for_status()
    return resp.json()


async def get_order(order_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as http:
        resp = await http.get(f"{CULQI_BASE}/orders/{order_id}", headers=_headers())
    resp.raise_for_status()
    return resp.json()
