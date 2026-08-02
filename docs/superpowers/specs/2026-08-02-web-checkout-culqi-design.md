# Checkout de tokens desde la web (Culqi + Telegram Login Widget)

**Fecha:** 2026-08-02
**Estado:** aprobado, pendiente de implementación
**Supersede parcialmente:** `docs/superpowers/specs/2026-07-29-culqi-migration-design.md` — esa spec elegía CulqiLink + confirmación vía n8n. Esta la reemplaza: se usa la API de Órdenes de Culqi (contrato ya confirmado, no depende de abrir la cuenta real primero) y la confirmación del pago pasa de n8n a un backend nuevo. Los Tasks 1-2 de la migración original (config/precios en soles, borrar `bot/payments/stripe.py`) siguen vigentes tal cual — no se tocan.

## Contexto

El plan original asumía que la compra de tokens seguía iniciándose desde el bot (`/comprar` en Telegram). Al diseñar el checkout se decidió moverlo a la web por mejor UX de pago, y eso expuso un problema real: la web es hoy 100% estática, sin backend, y no tiene forma de saber qué usuario de Telegram es el que está comprando — la única identidad que existe en todo el sistema es `telegram_id`, y solo vive dentro del bot.

Se decidió resolver la identidad con el **Login Widget oficial de Telegram** (autenticación firmada criptográficamente, sin que el usuario tipee nada) en vez de intentar matchear por número de teléfono (el bot no tiene el teléfono de nadie hoy, y matchear por teléfono tipeado a mano es frágil por formato/typos).

Una vez que hace falta un backend real para verificar esa firma, tiene sentido que el mismo backend también arme la orden de pago y confirme el webhook de Culqi — evita repartir la lógica de "quién es de fiar con la plata" entre dos sistemas (backend + n8n). n8n sigue usándose para lo que ya hacía (avisos de coach pendiente), pero sale del camino crítico de pagos.

Con email/teléfono ahora justificados por identidad y recibo (no un parche para pasar una validación), se usa la **API de Órdenes de Culqi** en vez de CulqiLink — su contrato está 100% confirmado (se leyó el SDK oficial y sus tests), y no depende de tener la cuenta real de Culqi abierta para poder implementarla.

## Alcance

Dentro de esta spec:
- Servicio nuevo `webapi/` (FastAPI) — Login Widget, checkout, webhook de Culqi, y el endpoint `GET /api/coaches` ya diseñado antes (todas las rutas bajo `/api/`, para coincidir con lo que `coaches.html`/`contacto.html` ya esperan).
- Cambios de esquema: `User.email`, `User.phone_number` (nullable), tabla nueva `WebAuthSession`.
- Página nueva `comprar.html` en el sitio, con el mismo sistema visual "Volt" que las otras 4.
- Nav (header/footer) de las 4 páginas existentes: un link nuevo a "Comprar tokens". El botón "Empezar" no cambia (sigue yendo directo a Telegram).
- Plan de prueba local con ngrok.

Fuera de alcance (specs separadas, no dependen de esta):
- Deploy del bot a un server real.
- Compra/configuración del dominio y su hosting definitivo.
- Cualquier cambio al flujo de compra dentro del bot (`/comprar` sigue existiendo tal cual, sin tocar, como camino alternativo).

## Diseño

### 1. Servicio `webapi/`

FastAPI (necesita rutas HTTP reales, a diferencia del bot que solo hace polling). Carpeta nueva `webapi/` en el mismo repo, mismo patrón que `bot/` y `n8n/` como directorios hermanos. Importa los modelos de `bot/db/models.py` directamente (misma `DATABASE_URL`, mismo esquema — no se duplica nada). Se deploya como servicio propio en Railway, separado del proceso del bot.

Variables de entorno nuevas para este servicio: `BOT_TOKEN` (para verificar la firma del Login Widget — mismo token que ya usa el bot), `CULQI_SECRET_KEY` (mismo que Task 1 ya dejó configurado), `DATABASE_URL` (compartida con el bot).

### 2. Rutas

- **`GET /api/coaches`** — ya diseñada en la spec original de la web: lista coaches aprobados en formato JSON.

- **`POST /api/auth/telegram`** — recibe el `id_token` (JWT) que manda el Login Widget nuevo (Telegram migró de HMAC a OpenID Connect — confirmado leyendo `core.telegram.org/widgets/login` en esta sesión). Verifica la firma contra las claves públicas de `https://oauth.telegram.org/.well-known/jwks.json` (RS256), y valida `iss == "https://oauth.telegram.org"`, `aud == <bot_id>` (la parte numérica antes de los dos puntos en `BOT_TOKEN`), y que no esté expirado. El JWT trae `id` (telegram_id), `name`, y — pidiendo el scope `phone` al widget — `phone_number` + `phone_number_verified: true`. Busca `User` por `telegram_id == id`; si no existe, devuelve error pidiendo que haga `/start` en el bot primero. Si existe, guarda el `phone_number` verificado directo en el `User` (sin pedírselo de nuevo, sin campo editable — decisión tomada en esta sesión), crea una fila en `WebAuthSession` (token random de 32 bytes, `user_id`, `expires_at = now + 15min`) y devuelve el token al navegador.

- **`POST /api/checkout`** — recibe `{session_token, pack_index, email}` (el teléfono ya se guardó en `/api/auth/telegram`, verificado por Telegram — no se vuelve a pedir). Valida que `WebAuthSession` exista y no haya expirado; si expiró, error pidiendo reloguearse. Guarda `email` en el `User`. Arma el `order_number` como `web-{user_id}-{timestamp_unix}`. Llama a Culqi en dos pasos:
  1. `POST https://api.culqi.com/v2/orders` con `amount` (en céntimos de sol, del pack elegido), `currency_code: "PEN"`, `description`, `order_number`, `client_details: {first_name, last_name, email, phone_number}` (nombre/apellido se completan con `User.display_name` partido en dos, o el mismo valor repetido si no tiene apellido separado — el bot no distingue nombre/apellido hoy), `expiration_date` (ahora + 30 min), `confirm: false`. Auth: `Authorization: Bearer {CULQI_SECRET_KEY}`.
  2. `PATCH https://api.culqi.com/v2/orders/{id}` con `{"metadata": {"user_id": ..., "tokens": ...}}` — la metadata no se puede mandar en la creación, se confirmó leyendo los tests oficiales del SDK (`tests/test_order.py::test_order_update` en `culqi/culqi-python`).

  **Corrección importante (encontrada al escribir el plan):** Culqi no funciona con un link de pago hosteado como Stripe. El pago se completa con el widget **"Culqi Checkout"** embebido en nuestra propia página (`comprar.html`), no con una redirección. `/api/checkout` no devuelve una URL — devuelve `{order_id, public_key, amount, currency}`, y el frontend inicializa el widget con esos datos (`Culqi.settings({..., order: order_id})` + `Culqi.open()`), confirmado contra `docs.culqi.com/es/documentacion/checkout/v4/culqi-checkout/`. Esto requiere una clave pública nueva (`CULQI_PUBLIC_KEY`, no es secreta, se embebe en el JS del navegador — distinta de `CULQI_SECRET_KEY`).

- **`POST /api/webhooks/culqi`** — recibe el evento `order.status.changed` de Culqi. Del body solo usa el `id` de la orden — el resto no es confiable (Culqi no firma sus webhooks). Llama a `GET https://api.culqi.com/v2/orders/{id}` con `CULQI_SECRET_KEY` para confirmar el estado real y leer la `metadata` (`user_id`, `tokens`) que se guardó en el paso anterior. Si el estado confirmado no es pagado, no hace nada. Si está pagado:
  - Chequea si ya existe un `TokenLedger` con `ref_id == order_id` (deduplicación — mismo patrón que usa `bot/proxy.py` para no procesar un mensaje de Telegram dos veces).
  - Si no existe, acredita vía `bot/db/ledger.py:credit()` (reutilizado tal cual, no se duplica lógica de plata).
  - Manda un mensaje al usuario por la API de Telegram (`sendMessage`) avisando que los tokens se acreditaron.

### 3. Esquema de datos

`bot/db/models.py`, modelo `User`: agregar
```python
email = Column(String, nullable=True)
phone_number = Column(String, nullable=True)
```

Tabla nueva:
```python
class WebAuthSession(Base):
    __tablename__ = "web_auth_sessions"
    id = Column(Integer, primary_key=True)
    token = Column(String, unique=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
```

### 4. Sitio web

**Página nueva `comprar.html`** — mismo sistema visual "Volt" que las otras 4 (mismos tokens de color/tipografía, `.bubble-shape`, `.btn`, misma estructura de header/footer). Contenido: botón oficial de Telegram (Login Widget nuevo, `Telegram.Login.auth` con `scope: ['profile', 'phone']`, manda el `id_token` a `POST /api/auth/telegram`), selector de pack (100/500/1000 tokens, mismos precios en soles que ya quedaron en `bot/pricing.py:TOKEN_PACKS`), campo de email (el teléfono no se pide — ya viene verificado de Telegram). Botón "Pagar" llama a `POST /api/checkout`, que devuelve `{order_id, public_key, amount, currency}`; el frontend carga el script de Culqi Checkout (`https://checkout.culqi.com/js/v4`), llama `Culqi.settings({title, currency, amount, order: order_id})` y `Culqi.open()` — el pago se completa en un modal sobre la misma página, no hay redirección. El resultado llega al callback global `culqi()` que expone la librería.

**Nav de las 4 páginas existentes** (`index.html`, `coaches.html`, `como-funciona.html`, `contacto.html`): un link nuevo "Comprar tokens" → `comprar.html`, en el header y el footer, mismo estilo que los links existentes. El botón "Empezar" del header no cambia — sigue yendo directo a `https://t.me/Coaches_seduccion_bot`.

### 5. Plan de prueba (local, con ngrok)

1. Levantar `webapi` local: `uvicorn webapi.main:app --reload`.
2. `ngrok http <puerto>` → URL pública HTTPS temporal.
3. BotFather → `/setdomain` con esa URL (necesario para que el Login Widget la acepte — Telegram valida el dominio contra el que está registrado).
4. CulqiPanel, en modo test (`sk_test_...`): registrar esa misma URL + `/api/webhooks/culqi` como destino del webhook de la cuenta.
5. Probar el flujo completo con una tarjeta de test de Culqi — no cobra plata real.
6. Al deployar a un dominio real, repetir el registro (BotFather + CulqiPanel) apuntando a la URL definitiva.

Costo de esto: gratis (ngrok tier básico, Culqi en modo test, sin cargos reales). La molestia conocida es que ngrok gratis cambia de URL cada reinicio, así que hay que re-registrar el dominio en BotFather cada vez que se reinicia el túnel.

## Notas para cuando se implemente

- Nombre/apellido para `client_details`: el bot solo guarda `display_name` (un campo libre, no separado en nombre/apellido). Al implementar, decidir cómo partirlo (ej. primera palabra = `first_name`, resto = `last_name`, o repetir el mismo valor en ambos si no tiene espacio) — no se definió una regla exacta en esta sesión.
- Culqi Checkout: se usa la v4 (`https://checkout.culqi.com/js/v4`), documentada y funcional, aunque `docs.culqi.com` la marca como deprecada a favor de "Checkout Custom" (que exige armar la UI de pago a mano — CSS/layout propios). Se eligió v4 por ser mucho más simple de integrar ahora (un `Culqi.settings()` + `Culqi.open()`, sin UI propia) — si Culqi la da de baja en el futuro, hay que migrar a Checkout Custom. `CULQI_PUBLIC_KEY` es una variable de entorno nueva, no secreta (se embebe en el JS del navegador), distinta de `CULQI_SECRET_KEY`.
- Verificación del Login Widget: usar `PyJWT[crypto]` (nueva dependencia) con `PyJWKClient` apuntando a `https://oauth.telegram.org/.well-known/jwks.json` para validar el `id_token` (RS256). `aud` esperado es la parte numérica de `BOT_TOKEN` antes de los `:` (el bot ID). Confirmado leyendo `core.telegram.org/widgets/login` en esta sesión — Telegram migró de HMAC a este flujo OIDC.
