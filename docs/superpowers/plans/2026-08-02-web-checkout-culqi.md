# Checkout de tokens desde la web — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mover la compra de tokens del bot a un backend web nuevo (`webapi/`), usando el Login Widget de Telegram para identidad y la API de Órdenes de Culqi para el pago, con el widget "Culqi Checkout" embebido en una página nueva del sitio.

**Architecture:** Servicio FastAPI nuevo (`webapi/`), hermano de `bot/` y `n8n/`, comparte `DATABASE_URL` y los modelos de `bot/db/models.py`. Cuatro rutas: `GET /api/coaches`, `POST /api/auth/telegram` (verifica JWT del Login Widget), `POST /api/checkout` (crea orden en Culqi), `POST /api/webhooks/culqi` (confirma pago server-to-server y acredita tokens). El bot pierde su propio flujo de compra — `/comprar` ahora solo manda a la web.

**Tech Stack:** FastAPI + uvicorn (nuevo), PyJWT[crypto] (nuevo, verificación JWT), httpx (ya existe, llamadas a la API de Culqi), SQLAlchemy async (ya existe).

## Global Constraints

- Rutas del backend bajo prefijo `/api/` — así coincide con lo que `coaches.html` y `contacto.html` ya esperan en sus `fetch()` comentados.
- Sin tests automatizados para `webapi/` por ahora — mismo criterio que se usó para `bot/payments/` (cero cobertura previa, no se agrega ahora tampoco).
- No se pide teléfono por formulario — viene verificado del JWT de Telegram (scope `phone`), se guarda tal cual.
- Precios: los mismos de `bot/pricing.py:TOKEN_PACKS` (S/20 / S/75 / S/130 para 100/500/1000 tokens) — una sola fuente, no se duplican los montos en `webapi/`.
- El widget de pago es **Culqi Checkout v4** (`https://checkout.culqi.com/js/v4`), no "Checkout Custom" — decisión tomada en el spec por simplicidad de integración, aunque v4 está marcada como deprecada en la doc de Culqi.
- Dos detalles no confirmables sin cuenta real de Culqi, marcados explícitamente en las tasks que los tocan — verificar y ajustar ahí si hace falta, no en otro lado:
  - El nombre exacto del campo de estado en la respuesta de `GET /v2/orders/{id}` (se asume `state == "paid"`).
  - Partir `User.display_name` en `first_name`/`last_name` para `client_details` (se asume: primera palabra = nombre, resto = apellido).

---

## Task 1: Esquema — email/teléfono en User, tabla WebAuthSession

**Files:**
- Modify: `bot/db/models.py`

**Interfaces:**
- Produces: `User.email: str | None`, `User.phone_number: str | None`, y el modelo `WebAuthSession` (`token: str`, `user_id: int`, `expires_at: datetime`) que las Tasks 3-5 usan para linkear la sesión web con el usuario.

- [ ] **Step 1: Agregar los campos nuevos a `User`**

En `bot/db/models.py`, en la clase `User` (después de `display_name`), agregar:
```python
    email = Column(String, nullable=True)
    phone_number = Column(String, nullable=True)
```

- [ ] **Step 2: Agregar el modelo `WebAuthSession`**

Al final de `bot/db/models.py`, agregar:
```python
class WebAuthSession(Base):
    __tablename__ = "web_auth_sessions"
    id = Column(Integer, primary_key=True)
    token = Column(String, unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
```

- [ ] **Step 3: Verificar que las tablas se crean sin error**

Run:
```bash
python -c "
import asyncio
from bot.db.connection import create_tables
asyncio.run(create_tables())
print('ok')
"
```
Expected: imprime `ok`, sin excepciones. (Esto corre contra el `DATABASE_URL` de `.env` — con sqlite local, `create_all` solo agrega tablas nuevas, no altera `users` si ya existe con datos viejos; verificar borrando `coaching_bot.db` local antes si hace falta una tabla `users` limpia con las columnas nuevas.)

- [ ] **Step 4: Commit**

```bash
git add bot/db/models.py
git commit -m "feat: add User.email/phone_number and WebAuthSession model"
```

---

## Task 2: Arreglar `/comprar` — manda a la web en vez de Stripe

**Files:**
- Create: `bot/pricing.py`
- Modify: `bot/config.py`
- Modify: `bot/handlers/client.py`
- Modify: `.env.example`

**Interfaces:**
- Produces: `bot.pricing.TOKEN_PACKS` (misma lista de packs, ahora en su propio módulo — la importa `bot/handlers/client.py` y, en la Task 5, `webapi/checkout.py`).
- Produces: `settings.WEBSITE_URL: str`, `settings.CULQI_PUBLIC_KEY: str` (ambos con default `""`, mismo patrón que `ANTHROPIC_API_KEY`).

`bot/handlers/client.py` hoy importa `from bot.payments.stripe import create_checkout_session` — ese módulo no existe más (se borró en un task anterior de la migración a Culqi), así que `/comprar` está roto ahora mismo con `ModuleNotFoundError`. Este task lo arregla.

- [ ] **Step 1: Crear `bot/pricing.py`**

```python
TOKEN_PACKS = [
    {"label": "100 tokens — S/20", "tokens": 100, "price_centimos": 2000},
    {"label": "500 tokens — S/75", "tokens": 500, "price_centimos": 7500},
    {"label": "1000 tokens — S/130", "tokens": 1000, "price_centimos": 13000},
]
```

- [ ] **Step 2: Agregar `WEBSITE_URL` y `CULQI_PUBLIC_KEY` a `bot/config.py`**

En la clase `Settings`, junto a `CULQI_SECRET_KEY`, agregar:
```python
    CULQI_PUBLIC_KEY: str = ""
    WEBSITE_URL: str = ""
```

- [ ] **Step 3: Agregar las mismas variables a `.env.example`**

```
CULQI_PUBLIC_KEY=pk_test_...
WEBSITE_URL=https://tu-dominio.com
```

- [ ] **Step 4: Reescribir `comprar()` y borrar `buy_pack()` en `bot/handlers/client.py`**

Quitar la línea `from bot.payments.stripe import create_checkout_session` (línea 8) y agregar en su lugar:
```python
from bot.config import settings
```

Quitar la definición local de `TOKEN_PACKS` (líneas 10-14) — ya no se define acá, viene de `bot.pricing` si hiciera falta (en este archivo ya no se usa después de este cambio, no hace falta importarla).

Reemplazar la función `comprar` completa:
```python
async def comprar(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not settings.WEBSITE_URL:
        await update.message.reply_text("La compra de tokens todavía no está disponible. Probá más tarde.")
        return
    await update.message.reply_text(
        f"Comprá tokens acá: {settings.WEBSITE_URL}/comprar.html"
    )
```

Borrar la función `buy_pack` completa (ya no hace falta — no hay más selección de pack por botón dentro del bot).

En `build_client_handlers()`, quitar la línea:
```python
        CallbackQueryHandler(buy_pack, pattern=r"^buy:"),
```

- [ ] **Step 5: Verificar que el módulo importa sin error**

Run: `python -c "import bot.handlers.client; print('ok')"`
Expected: imprime `ok`, sin `ModuleNotFoundError`.

- [ ] **Step 6: Correr la suite de tests**

Run: `pytest -q`
Expected: mismo resultado que antes de este cambio (`test_coach_message_relayed_to_client` sigue fallando — es un bug preexistente no relacionado, ya documentado; todo lo demás pasa).

- [ ] **Step 7: Commit**

```bash
git add bot/pricing.py bot/config.py bot/handlers/client.py .env.example
git commit -m "fix: /comprar points to the website instead of the deleted Stripe module"
```

---

## Task 3: Esqueleto de `webapi/` + `GET /api/coaches`

**Files:**
- Create: `webapi/__init__.py`
- Create: `webapi/main.py`
- Create: `webapi/coaches.py`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: `bot.db.connection.AsyncSessionLocal`, `bot.db.models.Coach`, `bot.db.models.CoachStatus` (ya existen).
- Produces: `webapi.main.app` (instancia de `FastAPI`) — las Tasks 4-6 le agregan más routers acá.

- [ ] **Step 1: Agregar las dependencias nuevas a `requirements.txt`**

```
fastapi==0.141.1
uvicorn[standard]==0.52.1
```

- [ ] **Step 2: Instalar**

Run: `pip install -r requirements.txt`

- [ ] **Step 3: Crear `webapi/__init__.py`** (vacío)

- [ ] **Step 4: Crear `webapi/coaches.py`**

```python
from fastapi import APIRouter
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import Coach, CoachStatus

router = APIRouter()


@router.get("/coaches")
async def list_coaches():
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Coach).where(Coach.status == CoachStatus.approved)
        )).scalars().all()

    return [
        {
            "id": c.id,
            "nombre": c.name,
            "enfoque": c.bio,
            "precio_por_token": c.tokens_per_message,
            "avatar_url": None,
            "estado": "disponible",
        }
        for c in rows
    ]
```

(`estado` queda fijo en `"disponible"` — no existe todavía un concepto de disponibilidad en el modelo `Coach`. Es una simplificación deliberada, no un olvido.)

- [ ] **Step 5: Crear `webapi/main.py`**

```python
from fastapi import FastAPI
from webapi.coaches import router as coaches_router

app = FastAPI()
app.include_router(coaches_router, prefix="/api")
```

- [ ] **Step 6: Levantar el server y probar la ruta**

Run:
```bash
uvicorn webapi.main:app --port 8000 &
sleep 1
curl -s http://127.0.0.1:8000/api/coaches
kill %1
```
Expected: responde `200` con una lista JSON (vacía si no hay coaches aprobados en la DB local, o con los coaches existentes) — no un error 404/500.

- [ ] **Step 7: Commit**

```bash
git add webapi/ requirements.txt
git commit -m "feat: webapi service skeleton with GET /api/coaches"
```

---

## Task 4: `POST /api/auth/telegram` — verificar el Login Widget

**Files:**
- Create: `webapi/telegram_verify.py`
- Create: `webapi/telegram_auth.py`
- Modify: `webapi/main.py`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: `settings.BOT_TOKEN` (ya existe), `bot.db.models.User`, `bot.db.models.WebAuthSession` (de la Task 1).
- Produces: `webapi.telegram_verify.verify_telegram_id_token(id_token: str) -> dict` (las Tasks 5-6 no la usan directo, pero Task 5 sí reutiliza el patrón de `WebAuthSession` que este task deja armado). Ruta `POST /api/auth/telegram` devuelve `{"session_token": str}`.

- [ ] **Step 1: Agregar PyJWT a `requirements.txt`**

```
pyjwt[crypto]==2.13.0
```

Run: `pip install -r requirements.txt`

- [ ] **Step 2: Crear `webapi/telegram_verify.py`**

```python
from jwt import PyJWKClient
import jwt
from bot.config import settings

JWKS_URL = "https://oauth.telegram.org/.well-known/jwks.json"
_jwks_client = PyJWKClient(JWKS_URL)


def verify_telegram_id_token(id_token: str) -> dict:
    """Verifica el id_token del Telegram Login Widget (OIDC/JWT, RS256).
    Lanza jwt.PyJWTError si la firma, el issuer, el audience o la
    expiración no son válidos."""
    bot_id = settings.BOT_TOKEN.split(":")[0]
    signing_key = _jwks_client.get_signing_key_from_jwt(id_token)
    return jwt.decode(
        id_token,
        signing_key.key,
        algorithms=["RS256"],
        audience=bot_id,
        issuer="https://oauth.telegram.org",
    )
```

- [ ] **Step 3: Crear `webapi/telegram_auth.py`**

```python
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, WebAuthSession
from webapi.telegram_verify import verify_telegram_id_token

router = APIRouter()


class TelegramAuthRequest(BaseModel):
    id_token: str


class TelegramAuthResponse(BaseModel):
    session_token: str


@router.post("/auth/telegram", response_model=TelegramAuthResponse)
async def auth_telegram(payload: TelegramAuthRequest):
    try:
        claims = verify_telegram_id_token(payload.id_token)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Token inválido o expirado.")

    telegram_id = claims["id"]
    phone_number = claims.get("phone_number")

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == telegram_id)
        )).scalar_one_or_none()
        if not user:
            raise HTTPException(
                status_code=404,
                detail="No tenés cuenta todavía. Escribí /start en el bot primero.",
            )

        if phone_number:
            user.phone_number = phone_number

        session_token = secrets.token_urlsafe(32)
        db.add(WebAuthSession(
            token=session_token,
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        ))
        await db.commit()

    return TelegramAuthResponse(session_token=session_token)
```

- [ ] **Step 4: Wirear el router nuevo en `webapi/main.py`**

```python
from fastapi import FastAPI
from webapi.coaches import router as coaches_router
from webapi.telegram_auth import router as telegram_auth_router

app = FastAPI()
app.include_router(coaches_router, prefix="/api")
app.include_router(telegram_auth_router, prefix="/api")
```

- [ ] **Step 5: Probar el caso de error (sin token real de Telegram todavía no se puede probar el caso feliz)**

Run:
```bash
uvicorn webapi.main:app --port 8000 &
sleep 1
curl -s -X POST http://127.0.0.1:8000/api/auth/telegram -H "Content-Type: application/json" -d '{"id_token": "not-a-real-jwt"}'
kill %1
```
Expected: responde `401` con `{"detail": "Token inválido o expirado."}` — confirma que un token inválido se rechaza en vez de crashear el server con un 500.

- [ ] **Step 6: Commit**

```bash
git add webapi/telegram_verify.py webapi/telegram_auth.py webapi/main.py requirements.txt
git commit -m "feat: POST /api/auth/telegram verifies the Telegram Login Widget JWT"
```

---

## Task 5: `POST /api/checkout` — crear la orden en Culqi

**Files:**
- Create: `webapi/culqi_client.py`
- Create: `webapi/checkout.py`
- Modify: `webapi/main.py`

**Interfaces:**
- Consumes: `bot.pricing.TOKEN_PACKS` (Task 2), `webapi.telegram_auth`'s `WebAuthSession` rows (Task 4), `settings.CULQI_SECRET_KEY` / `settings.CULQI_PUBLIC_KEY` (ya existen tras Task 2).
- Produces: `webapi.culqi_client.create_order()`, `attach_order_metadata()`, `get_order()` — la Task 6 reutiliza `get_order()` para confirmar el webhook. Ruta `POST /api/checkout` devuelve `{"order_id": str, "public_key": str, "amount": int, "currency": "PEN"}`.

**Nota — campo no confirmado:** `first_name`/`last_name` se arman partiendo `User.display_name` en la primera palabra y el resto (ver Step 2). Si al probar contra la cuenta real de Culqi esto da problemas (nombres de una sola palabra, etc.), ajustar la regla ahí — no es una garantía validada contra la API real, es la mejor lectura disponible sin cuenta.

- [ ] **Step 1: Crear `webapi/culqi_client.py`**

```python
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
```

- [ ] **Step 2: Crear `webapi/checkout.py`**

```python
import time
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from bot.config import settings
from bot.db.connection import AsyncSessionLocal
from bot.db.models import User, WebAuthSession
from bot.pricing import TOKEN_PACKS
from webapi.culqi_client import create_order, attach_order_metadata

router = APIRouter()


class CheckoutRequest(BaseModel):
    session_token: str
    pack_index: int
    email: str


class CheckoutResponse(BaseModel):
    order_id: str
    public_key: str
    amount: int
    currency: str


@router.post("/checkout", response_model=CheckoutResponse)
async def checkout(payload: CheckoutRequest):
    if not (0 <= payload.pack_index < len(TOKEN_PACKS)):
        raise HTTPException(status_code=400, detail="Pack inválido.")
    pack = TOKEN_PACKS[payload.pack_index]

    async with AsyncSessionLocal() as db:
        session = (await db.execute(
            select(WebAuthSession).where(WebAuthSession.token == payload.session_token)
        )).scalar_one_or_none()
        if not session or session.expires_at < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=401,
                detail="Sesión expirada. Volvé a iniciar sesión con Telegram.",
            )

        user = (await db.execute(
            select(User).where(User.id == session.user_id)
        )).scalar_one()
        user.email = payload.email
        await db.commit()

        # Partir display_name en nombre/apellido — ver nota del task sobre
        # que esto no está validado contra la API real todavía.
        name_parts = user.display_name.split(" ", 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else name_parts[0]

        order_number = f"web-{user.id}-{int(time.time())}"
        order = await create_order(
            amount_centimos=pack["price_centimos"],
            description=pack["label"],
            order_number=order_number,
            first_name=first_name,
            last_name=last_name,
            email=user.email,
            phone_number=user.phone_number or "",
        )
        order_id = order["id"]
        await attach_order_metadata(order_id, {"user_id": user.id, "tokens": pack["tokens"]})

    return CheckoutResponse(
        order_id=order_id,
        public_key=settings.CULQI_PUBLIC_KEY,
        amount=pack["price_centimos"],
        currency="PEN",
    )
```

- [ ] **Step 3: Wirear el router en `webapi/main.py`**

```python
from fastapi import FastAPI
from webapi.coaches import router as coaches_router
from webapi.telegram_auth import router as telegram_auth_router
from webapi.checkout import router as checkout_router

app = FastAPI()
app.include_router(coaches_router, prefix="/api")
app.include_router(telegram_auth_router, prefix="/api")
app.include_router(checkout_router, prefix="/api")
```

- [ ] **Step 4: Probar el caso de error (sin `CULQI_SECRET_KEY` real todavía no se puede probar el caso feliz)**

Run:
```bash
uvicorn webapi.main:app --port 8000 &
sleep 1
curl -s -X POST http://127.0.0.1:8000/api/checkout -H "Content-Type: application/json" -d '{"session_token": "no-existe", "pack_index": 0, "email": "test@test.com"}'
kill %1
```
Expected: responde `401` con el detalle de sesión expirada/inexistente — no un 500 ni un crash por `scalar_one()` sin fila.

- [ ] **Step 5: Commit**

```bash
git add webapi/culqi_client.py webapi/checkout.py webapi/main.py
git commit -m "feat: POST /api/checkout creates a Culqi order with attached metadata"
```

---

## Task 6: `POST /api/webhooks/culqi` — confirmar y acreditar

**Files:**
- Create: `webapi/webhook.py`
- Modify: `webapi/main.py`

**Interfaces:**
- Consumes: `webapi.culqi_client.get_order()` (Task 5), `bot.db.ledger.credit()` (ya existe), `bot.db.models.TokenLedger` / `LedgerReason` / `User` (ya existen).
- Produces: nada que otro task consuma — es el final del flujo.

**Nota — campo no confirmado:** se asume que la respuesta de `GET /v2/orders/{id}` trae el estado en un campo `state`, con el valor `"paid"` cuando está pagada — no se pudo confirmar el nombre exacto del campo contra la API real en esta sesión (no hay cuenta abierta todavía). Step 1 de este task es correrlo contra una orden de test real antes de dar el resto por bueno.

- [ ] **Step 1: Confirmar el campo de estado contra una orden real (manual, con cuenta de test ya abierta)**

Con `CULQI_SECRET_KEY` de test configurada, crear una orden de prueba (se puede usar el endpoint de la Task 5) y correr:
```bash
python -c "
import asyncio
from webapi.culqi_client import get_order
print(asyncio.run(get_order('EL_ID_DE_LA_ORDEN_DE_PRUEBA')))
"
```
Mirar el JSON completo que imprime. Si el campo de estado no se llama `state` o el valor pagado no es `"paid"`, ajustar la constante en el Step 2 antes de seguir.

- [ ] **Step 2: Crear `webapi/webhook.py`**

```python
import httpx
from fastapi import APIRouter, Request
from sqlalchemy import select
from bot.config import settings
from bot.db.connection import AsyncSessionLocal
from bot.db.models import TokenLedger, LedgerReason, User
from bot.db.ledger import credit
from webapi.culqi_client import get_order

router = APIRouter()

PAID_STATE = "paid"  # ajustar acá si el Step 1 encontró otro nombre/valor


@router.post("/webhooks/culqi")
async def culqi_webhook(request: Request):
    body = await request.json()
    order_id = body.get("data", {}).get("id") or body.get("id")
    if not order_id:
        return {"ok": True}

    order = await get_order(order_id)
    if order.get("state") != PAID_STATE:
        return {"ok": True}

    metadata = order.get("metadata") or {}
    user_id = metadata.get("user_id")
    tokens = metadata.get("tokens")
    if not user_id or not tokens:
        return {"ok": True}

    async with AsyncSessionLocal() as db:
        existing = (await db.execute(
            select(TokenLedger).where(TokenLedger.ref_id == order_id)
        )).scalar_one_or_none()
        if existing:
            return {"ok": True}

        await credit(db, user_id, tokens, LedgerReason.purchase, ref_id=order_id)
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()

    async with httpx.AsyncClient(timeout=10) as http:
        await http.post(
            f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage",
            json={"chat_id": user.telegram_id, "text": f"✅ {tokens} tokens acreditados a tu cuenta."},
        )

    return {"ok": True}
```

- [ ] **Step 3: Wirear el router en `webapi/main.py`**

```python
from fastapi import FastAPI
from webapi.coaches import router as coaches_router
from webapi.telegram_auth import router as telegram_auth_router
from webapi.checkout import router as checkout_router
from webapi.webhook import router as webhook_router

app = FastAPI()
app.include_router(coaches_router, prefix="/api")
app.include_router(telegram_auth_router, prefix="/api")
app.include_router(checkout_router, prefix="/api")
app.include_router(webhook_router, prefix="/api")
```

- [ ] **Step 4: Probar deduplicación con un webhook simulado (sin pegarle a Culqi real)**

Run:
```bash
uvicorn webapi.main:app --port 8000 &
sleep 1
curl -s -X POST http://127.0.0.1:8000/api/webhooks/culqi -H "Content-Type: application/json" -d '{"id": "ord_no_existe"}'
kill %1
```
Expected: responde `200` con `{"ok": true}` sin crashear — `get_order` va a fallar contra un ID inexistente (`resp.raise_for_status()` lanza), así que esto en realidad va a levantar una excepción no manejada con una `CULQI_SECRET_KEY` real configurada. Si `CULQI_SECRET_KEY` está vacía (`.env` sin configurar todavía), la llamada a `get_order` va a fallar por auth antes de llegar ahí — en ese caso confirmar que el error es un 500 claro (no un crash silencioso del proceso) y anotarlo como pendiente de probar con cuenta real, no bloquea el resto del task.

- [ ] **Step 5: Commit**

```bash
git add webapi/webhook.py webapi/main.py
git commit -m "feat: POST /api/webhooks/culqi confirms payment server-side before crediting tokens"
```

---

## Task 7: Página `comprar.html`

**Files:**
- Create: `comprar.html`

**Interfaces:**
- Consumes: `POST /api/auth/telegram`, `POST /api/checkout` (Tasks 4-5), Culqi Checkout v4 (`https://checkout.culqi.com/js/v4`), Telegram Login Widget JS (`https://telegram.org/js/telegram-widget.js?22`).

- [ ] **Step 1: Crear `comprar.html`**

Mismo sistema visual "Volt" que las otras páginas del sitio (copiar el bloque `<style>` completo de `contacto.html` como base — mismos tokens de color/tipografía, `.bubble-shape`, `.btn`, header/footer). Contenido nuevo específico de esta página:

```html
<!DOCTYPE html>
<html lang="es-PE">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Comprar tokens — MARCA</title>
<meta name="description" content="Cargá tokens para hablar con tu coach.">

<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wdth,wght@12..96,75..100,400..800&family=IBM+Plex+Mono:wght@400;500&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">

<style>
/* ... mismo bloque de tokens/bubble-shape/btn/header/footer que contacto.html ... */

.buy-section{ padding:76px 0 96px; }
.buy-card{
  background:var(--white); border:1px solid var(--line-light);
  max-width:480px; margin:0 auto;
  padding:34px 32px 30px; display:flex; flex-direction:column; gap:20px;
}
.pack-option{
  display:flex; align-items:center; justify-content:space-between;
  border:1px solid var(--line-light); border-radius:12px;
  padding:14px 16px; cursor:pointer;
}
.pack-option input{ margin-right:10px; }
.buy-status{
  font-family:var(--f-mono); font-size:.82rem;
  color:var(--muted-light); margin:0;
}
</style>
</head>
<body>

<header class="site-header">
  <div class="header-inner">
    <a href="index.html" class="wordmark" aria-label="Inicio">MARCA<span class="wordmark-dot">.</span></a>
    <nav class="main-nav" aria-label="Navegación principal">
      <a href="index.html" class="nav-link">Inicio</a>
      <a href="coaches.html" class="nav-link">Coaches</a>
      <a href="como-funciona.html" class="nav-link">Cómo funciona</a>
      <a href="comprar.html" class="nav-link is-active">Comprar tokens</a>
      <a href="contacto.html" class="nav-link">Contacto</a>
    </nav>
    <a href="https://t.me/Coaches_seduccion_bot" class="btn btn--sm">Empezar</a>
  </div>
</header>

<main>
  <section class="page-hero">
    <div class="wrap">
      <p class="eyebrow">Comprar tokens</p>
      <h1 class="page-hero-title">Cargá tokens<br><span class="hl">para tu próxima charla.</span></h1>
      <p class="page-hero-sub">Iniciá sesión con Telegram, elegí un pack, y pagá.</p>
    </div>
  </section>

  <section class="buy-section">
    <div class="wrap">
      <div class="buy-card bubble-shape" id="step-login">
        <p class="buy-status">Paso 1 de 2 — identificate</p>
        <script async src="https://telegram.org/js/telegram-widget.js?22"
          data-telegram-login="Coaches_seduccion_bot"
          data-size="large"
          data-onauth="onTelegramAuth(user)"
          data-request-access="write"></script>
      </div>

      <div class="buy-card bubble-shape" id="step-pack" style="display:none;">
        <p class="buy-status">Paso 2 de 2 — elegí tu pack</p>
        <label class="pack-option"><input type="radio" name="pack" value="0" checked> 100 tokens — S/20</label>
        <label class="pack-option"><input type="radio" name="pack" value="1"> 500 tokens — S/75</label>
        <label class="pack-option"><input type="radio" name="pack" value="2"> 1000 tokens — S/130</label>
        <div class="field">
          <label for="email">Correo (para tu recibo)</label>
          <input type="email" id="email" required>
        </div>
        <button type="button" class="btn btn--lg" id="btn_pagar">Pagar</button>
        <p class="buy-status" id="buy-error"></p>
      </div>
    </div>
  </section>
</main>

<footer class="site-footer">
  <div class="wrap footer-inner">
    <span class="wordmark">MARCA<span class="wordmark-dot">.</span></span>
    <nav class="footer-nav" aria-label="Navegación de pie de página">
      <a href="coaches.html">Coaches</a>
      <a href="como-funciona.html">Cómo funciona</a>
      <a href="comprar.html">Comprar tokens</a>
      <a href="contacto.html">Contacto</a>
      <a href="https://t.me/Coaches_seduccion_bot">Chat</a>
    </nav>
    <span class="footer-note">© <span id="year"></span> MARCA</span>
  </div>
</footer>

<script src="https://checkout.culqi.com/js/v4"></script>
<script>
document.getElementById('year').textContent = new Date().getFullYear();

let sessionToken = null;

async function onTelegramAuth(user) {
  // El widget clásico manda campos sueltos (id, hash, etc). El widget
  // nuevo (OIDC) manda un id_token — este código asume que `user` trae
  // `id_token` porque data-onauth de telegram-widget.js v22 ya usa el
  // flujo nuevo. Verificar esto contra el comportamiento real del
  // widget al probar (Task de prueba con ngrok del spec).
  const res = await fetch('/api/auth/telegram', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id_token: user.id_token }),
  });
  if (!res.ok) {
    document.getElementById('buy-error').textContent = 'No se pudo iniciar sesión. Probá de nuevo.';
    return;
  }
  const data = await res.json();
  sessionToken = data.session_token;
  document.getElementById('step-login').style.display = 'none';
  document.getElementById('step-pack').style.display = 'flex';
}

document.getElementById('btn_pagar').addEventListener('click', async (e) => {
  e.preventDefault();
  const packIndex = Number(document.querySelector('input[name="pack"]:checked').value);
  const email = document.getElementById('email').value.trim();
  const errorEl = document.getElementById('buy-error');

  if (!email) {
    errorEl.textContent = 'Completá tu correo.';
    return;
  }

  const res = await fetch('/api/checkout', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_token: sessionToken, pack_index: packIndex, email }),
  });
  if (!res.ok) {
    errorEl.textContent = 'No se pudo iniciar el pago. Probá de nuevo.';
    return;
  }
  const order = await res.json();

  Culqi.publicKey = order.public_key;
  Culqi.settings({
    title: 'MARCA',
    currency: order.currency,
    amount: order.amount,
    order: order.order_id,
  });
  Culqi.open();
});

function culqi() {
  const errorEl = document.getElementById('buy-error');
  if (Culqi.order) {
    Culqi.close();
    errorEl.textContent = 'Pago recibido. Los tokens se acreditan en unos segundos y te avisamos por Telegram.';
  } else if (Culqi.error) {
    Culqi.close();
    errorEl.textContent = 'El pago no se pudo completar.';
  }
}
</script>
</body>
</html>
```

- [ ] **Step 2: Abrir el archivo en el navegador y confirmar que renderiza sin errores de consola**

Run: `start comprar.html` (o el equivalente del sistema operativo)
Expected: la página carga, muestra el botón de Telegram, sin errores de JS en la consola del navegador (el login en sí no va a funcionar todavía sin dominio registrado en BotFather — eso es parte del plan de prueba del spec, no de este task).

- [ ] **Step 3: Commit**

```bash
git add comprar.html
git commit -m "feat: add comprar.html — token purchase page with Telegram Login + Culqi Checkout"
```

---

## Task 8: Nav — link "Comprar tokens" en las 4 páginas existentes

**Files:**
- Modify: `index.html`
- Modify: `coaches.html`
- Modify: `como-funciona.html`
- Modify: `contacto.html`

**Interfaces:**
- Ninguna — solo HTML, un link nuevo en el header y el footer de cada archivo.

- [ ] **Step 1: Agregar el link al header de las 4 páginas**

En cada uno de los 4 archivos, dentro de `<nav class="main-nav">`, agregar una línea nueva antes del link a "Contacto":
```html
      <a href="comprar.html" class="nav-link">Comprar tokens</a>
```

- [ ] **Step 2: Agregar el link al footer de las 4 páginas**

En cada archivo, dentro de `<nav class="footer-nav">`, agregar antes del link a "Contacto":
```html
      <a href="comprar.html">Comprar tokens</a>
```

El botón "Empezar" del header no cambia — sigue apuntando a `https://t.me/Coaches_seduccion_bot` en los 4 archivos.

- [ ] **Step 3: Confirmar visualmente**

Run: `start index.html`
Expected: el nuevo link "Comprar tokens" aparece en el header y el footer, con el mismo estilo que los demás links del nav.

- [ ] **Step 4: Commit**

```bash
git add index.html coaches.html como-funciona.html contacto.html
git commit -m "feat: add \"Comprar tokens\" nav link across the site"
```

---

## Task 9: Prueba end-to-end con ngrok

**Este task es manual, no código.** Requiere `CULQI_SECRET_KEY`/`CULQI_PUBLIC_KEY` reales de una cuenta de Culqi en modo test, y acceso a BotFather para el bot. Es el mismo tipo de bloqueo que la Task 3 del plan de migración anterior — no se puede automatizar sin esas credenciales.

**Files:** ninguno — es validación, no cambia código. Si algo falla acá y requiere un cambio de código, ese cambio es un fix puntual sobre las Tasks 1-8, no un task nuevo.

- [ ] **Step 1: Levantar todo local**

```bash
uvicorn webapi.main:app --reload --port 8000
```
En otra terminal, servir el sitio estático (cualquier server simple, ej. `python -m http.server 8080` desde la raíz del repo) — `comprar.html` necesita quedar en el mismo origen o con CORS habilitado para llamar a `/api/...`; si usan orígenes distintos, agregar `CORSMiddleware` a `webapi/main.py` apuntando al origen del sitio antes de seguir.

- [ ] **Step 2: Túnel público**

```bash
ngrok http 8080
```
(el puerto del sitio estático, no el de `webapi` — el navegador entra por ahí; si `webapi` corre en otro puerto, ajustar las URLs de `fetch()` en `comprar.html` o poner un proxy inverso simple delante de los dos).

- [ ] **Step 3: Registrar el dominio en BotFather**

`/setdomain` con la URL de ngrok, para que el Login Widget la acepte.

- [ ] **Step 4: Registrar el webhook en CulqiPanel (modo test)**

URL del túnel + `/api/webhooks/culqi` como destino del webhook de la cuenta de test.

- [ ] **Step 5: Probar el flujo completo**

Abrir `comprar.html` en la URL de ngrok → loguearse con Telegram → elegir un pack → completar email → pagar con una tarjeta de test de Culqi → confirmar que:
- El pago se completa en el widget sin errores.
- Llega el mensaje de Telegram avisando que se acreditaron los tokens (confirma que el webhook + Task 6 funcionan de punta a punta).
- `/saldo` en el bot muestra el balance actualizado.

Si el Step 1 de la Task 6 (confirmar el campo de estado de la orden) no se hizo todavía, este es el momento — va a fallar ahí si el nombre del campo estaba mal.

No hay commit en este task — si algo falla y se corrige, el fix se commitea contra el task original que lo introdujo.
