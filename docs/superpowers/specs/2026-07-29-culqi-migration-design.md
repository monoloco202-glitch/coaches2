# Migración de Stripe a Culqi

**Fecha:** 2026-07-29
**Estado:** aprobado, pendiente de implementación

## Contexto

El bot usa Stripe Checkout para vender packs de tokens (`bot/payments/stripe.py`, `bot/handlers/client.py:TOKEN_PACKS`). Una revisión de seguridad encontró dos problemas:

1. Stripe no está en la lista de países soportados para abrir cuenta de comercio en Perú (el mercado objetivo del producto). El usuario vive en Francia — Stripe sí funcionaría registrado ahí — pero el equipo prefiere una cuenta registrada en Perú, donde tienen presencia legal (RUC/DNI disponible).
2. El webhook de confirmación de pago (`n8n/workflows/payment-webhook.json`) no verifica que el aviso venga realmente de Stripe. `bot/payments/stripe.py:verify_webhook()` existe pero nunca se llama — es código muerto. Cualquiera que descubra la URL del webhook de n8n puede mandar un POST falso y acreditarse tokens gratis, sin pagar.

Decisión: migrar de Stripe a **Culqi** (pasarela nativa de Perú, soporta Yape/Plin además de tarjeta, sin mensualidad) y, de paso, cerrar el hueco de seguridad del webhook.

Culqi no documenta ningún mecanismo de firma para sus webhooks (a diferencia de Stripe o Mercado Pago). La mitigación: el webhook de Culqi se trata solo como un aviso de "revisá esta orden" — antes de acreditar tokens, n8n le pregunta directo a la API de Culqi (con la clave secreta) si esa orden está realmente pagada, y usa esa respuesta confirmada (no el body del webhook) para decidir cuánto acreditar y a quién.

## Alcance

Dentro de esta migración:
- `bot/payments/stripe.py` → `bot/payments/culqi.py`
- `bot/config.py`: variables de entorno de Stripe → Culqi
- `bot/handlers/client.py`: `TOKEN_PACKS` de USD a soles (PEN), import del nuevo módulo
- `requirements.txt`: se quita `stripe`
- `n8n/workflows/payment-webhook.json`: se reescribe con el paso de confirmación server-to-server
- `.env`, `.env.example`: variables actualizadas
- `CLAUDE.md`: sección de pagos actualizada

Fuera de alcance:
- El sitio web no muestra precios en dólares en ningún lado (se confirmó por grep) — no requiere cambios.
- Integración directa de Yape/Plin como método separado — ya viene incluido en el checkout hosteado de Culqi, no hace falta código extra.
- Tests automatizados para el nuevo módulo de pagos — `stripe.py` tampoco los tenía, se mantiene el mismo nivel de cobertura del repo.

## Diseño

### 1. Config (`bot/config.py`)

Quitar:
```python
STRIPE_SECRET_KEY: str
STRIPE_WEBHOOK_SECRET: str
```
Agregar:
```python
CULQI_SECRET_KEY: str
```

`.env` y `.env.example` actualizados igual. `requirements.txt` pierde `stripe==11.1.0`.

### 2. Precios (`bot/handlers/client.py`)

```python
TOKEN_PACKS = [
    {"label": "100 tokens — S/20", "tokens": 100, "price_centimos": 2000},
    {"label": "500 tokens — S/75", "tokens": 500, "price_centimos": 7500},
    {"label": "1000 tokens — S/130", "tokens": 1000, "price_centimos": 13000},
]
```
(céntimos de sol, mismo patrón que `price_cents` en centavos de dólar antes)

### 3. Módulo de pago (`bot/payments/culqi.py`)

Reemplaza `bot/payments/stripe.py` completo (se borra el archivo viejo, sin shim).

```python
async def crear_link_de_pago(user_telegram_id: int, tokens: int, monto_centimos: int) -> str:
    """Crea una orden de pago en Culqi y devuelve la URL para el cliente."""
```

- Implementado con `httpx` (ya es dependencia del proyecto, mismo patrón que `bot/tts.py` con ElevenLabs) — no se agrega el SDK oficial `culqi-python`, es una sola llamada REST.
- Usa `CULQI_SECRET_KEY` como Bearer token.
- Manda `user_telegram_id` y `tokens` como metadata de la orden (igual que Stripe hacía con `metadata`).
- `bot/handlers/client.py` cambia el import y la llamada; el resto del handler (`buy_pack`) no cambia de forma.

### 4. Webhook y confirmación (`n8n/workflows/payment-webhook.json`)

Flujo nuevo, con un paso de verificación en el medio:

1. **Webhook** — recibe el evento `order.status.changed` de Culqi. Del body solo se usa el `order_id`; el resto no es confiable.
2. **Confirmar con Culqi** (nodo HTTP Request nuevo) — `GET` a la API de Culqi pidiendo esa orden puntual, con `CULQI_SECRET_KEY` como Bearer token. Esta llamada es la que reemplaza a la verificación de firma que Culqi no ofrece: en vez de creerle al webhook, se le pregunta a Culqi directamente, autenticado con la clave secreta.
3. **IF estado == pagado** — solo sigue si la respuesta confirmada de la API dice que la orden está pagada. Si no, el flujo corta ahí, nadie recibe tokens.
4. **Acreditar tokens en DB** — usa `user_telegram_id`/`tokens` de la respuesta confirmada de la API (no del webhook original).
5. **Notificar por Telegram** — igual que el flujo actual.

### 5. Documentación (`CLAUDE.md`)

Actualizar la sección de pagos para reflejar Culqi en vez de Stripe, y el patrón de confirmación server-to-server (para que quede documentado por qué no se usa firma de webhook).

## Notas para cuando se implemente

- `CULQI_SECRET_KEY` real requiere que la cuenta de Culqi ya esté abierta en el CulqiPanel (Perú) — hasta entonces queda como placeholder en `.env`, igual que estaban `sk_test_fake`/`whsec_fake` para Stripe.
- Verificar en la documentación de Culqi (`docs.culqi.com`) el endpoint exacto de "consultar orden" y el nombre real del campo de estado "pagado" al momento de implementar — no se confirmó el nombre exacto del campo en esta sesión, solo que el endpoint de confirmación existe vía Órdenes de Pago.
