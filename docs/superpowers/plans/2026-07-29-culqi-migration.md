# Migración de Stripe a Culqi — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reemplazar Stripe por Culqi (pasarela peruana) para la compra de tokens, y cerrar el hueco de seguridad donde n8n acredita tokens sin verificar que el pago sea real.

**Architecture:** `bot/payments/stripe.py` se borra y se reemplaza por `bot/payments/culqi.py` (mismo shape de función: recibe datos del pack, devuelve una URL de pago). `bot/handlers/client.py` cambia el import y los montos de `TOKEN_PACKS` a soles. El webhook de n8n se reescribe para confirmar cada pago contra la API de Culqi antes de acreditar tokens (Culqi no firma sus webhooks, así que la confirmación server-to-server hace ese trabajo).

**Tech Stack:** Python 3, `httpx` (ya es dependencia — se usa igual que en `bot/tts.py`), n8n (workflow existente).

## Global Constraints

- No agregar el SDK oficial `culqi-python` — una sola llamada REST no justifica la dependencia nueva (decisión del spec).
- Sin tests automatizados para el módulo de pagos — mismo nivel de cobertura que tenía `bot/payments/stripe.py` (cero).
- Producto usa CulqiLink (no la API de "Órdenes"), porque Órdenes exige `client_details` (nombre/apellido/email/teléfono) que el bot no recolecta hoy — decisión tomada en brainstorming.
- Precios en soles (PEN), no dólares: packs de 100/500/1000 tokens a S/20, S/75 y S/130.

---

## Task 1: Config y precios en soles

**Files:**
- Modify: `bot/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `bot/handlers/client.py:10-14` (bloque `TOKEN_PACKS`)

**Interfaces:**
- Produces: `settings.CULQI_SECRET_KEY: str` (reemplaza a `settings.STRIPE_SECRET_KEY` y `settings.STRIPE_WEBHOOK_SECRET`, que se eliminan).

- [ ] **Step 1: Cambiar las variables de Stripe por Culqi en `bot/config.py`**

En `bot/config.py`, dentro de la clase `Settings`, reemplazar:
```python
    STRIPE_SECRET_KEY: str
    STRIPE_WEBHOOK_SECRET: str
```
por:
```python
    CULQI_SECRET_KEY: str = ""
```
(placeholder vacío por defecto porque la cuenta real de Culqi todavía no existe — mismo patrón que hoy usan `ANTHROPIC_API_KEY`/`ELEVENLABS_API_KEY` en el mismo archivo.)

- [ ] **Step 2: Actualizar `.env` y `.env.example`**

En `.env`, reemplazar las líneas:
```
STRIPE_SECRET_KEY=sk_test_fake
STRIPE_WEBHOOK_SECRET=whsec_fake
```
por:
```
CULQI_SECRET_KEY=
```

En `.env.example`, reemplazar:
```
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
```
por:
```
CULQI_SECRET_KEY=sk_test_...
```

- [ ] **Step 3: Cambiar `TOKEN_PACKS` a soles en `bot/handlers/client.py`**

Reemplazar el bloque actual (líneas 10-14):
```python
TOKEN_PACKS = [
    {"label": "100 tokens — $5", "tokens": 100, "price_cents": 500},
    {"label": "500 tokens — $20", "tokens": 500, "price_cents": 2000},
    {"label": "1000 tokens — $35", "tokens": 1000, "price_cents": 3500},
]
```
por:
```python
TOKEN_PACKS = [
    {"label": "100 tokens — S/20", "tokens": 100, "price_centimos": 2000},
    {"label": "500 tokens — S/75", "tokens": 500, "price_centimos": 7500},
    {"label": "1000 tokens — S/130", "tokens": 1000, "price_centimos": 13000},
]
```

Nota: `buy_pack()` (más abajo en el mismo archivo) hoy llama a `create_checkout_session(..., price_cents=pack["price_cents"])` — ese llamado se corrige en el Task 4 (todavía no escrito, ver nota al final de este plan), cuando exista `bot/payments/culqi.py`. No tocar `buy_pack()` en este task.

- [ ] **Step 4: Verificar que el bot sigue arrancando**

Run: `python -c "from bot.config import settings; print(settings.CULQI_SECRET_KEY)"`
Expected: imprime una línea vacía, sin error de validación de pydantic (confirma que `CULQI_SECRET_KEY` con default `""` es válido aunque `.env` todavía no tenga una clave real).

- [ ] **Step 5: Commit**

```bash
git add bot/config.py .env.example bot/handlers/client.py
git commit -m "config: switch payment env vars and token prices from Stripe/USD to Culqi/PEN"
```

(`.env` no se commitea — está en `.gitignore`.)

---

## Task 2: Borrar el código muerto de Stripe

**Files:**
- Delete: `bot/payments/stripe.py`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: nada (este task no depende del Task 1).
- Produces: nada — es limpieza pura.

- [ ] **Step 1: Confirmar que nada más importa desde `bot/payments/stripe.py`**

Run: `grep -rn "payments.stripe\|payments import stripe" bot/ tests/`
Expected: el único resultado es el import en `bot/handlers/client.py` (`from bot.payments.stripe import create_checkout_session`) — se corrige en el Task 4, no acá. Si aparece en algún otro archivo, anotarlo antes de seguir (este task asume que no hay más referencias).

- [ ] **Step 2: Borrar el archivo**

```bash
rm bot/payments/stripe.py
```

- [ ] **Step 3: Quitar `stripe` de `requirements.txt`**

En `requirements.txt`, borrar la línea:
```
stripe==11.1.0
```

- [ ] **Step 4: Verificar que el resto del proyecto sigue important-limpio**

Run: `python -c "import bot.db.ledger, bot.content_filter, bot.ai_coach"`
Expected: sin errores (confirma que ningún módulo no relacionado con pagos quedó roto por el borrado — `bot/handlers/client.py` sí va a fallar en este punto porque todavía importa `bot.payments.stripe`, y eso es esperado hasta el Task 4).

- [ ] **Step 5: Commit**

```bash
git add bot/payments/stripe.py requirements.txt
git commit -m "chore: remove dead Stripe payment code, unused since verify_webhook() had zero callers"
```

---

## Task 3: Confirmar el contrato real de la API de CulqiLink

**Este task es una investigación manual, no código.** Requiere una cuenta real de Culqi (CulqiPanel), que hoy no existe — la abre la persona del equipo con presencia legal en Perú (RUC/DNI). No se puede automatizar ni delegar a un subagente sin esas credenciales.

**Files:**
- Modify: `docs/superpowers/specs/2026-07-29-culqi-migration-design.md` (sección "Notas para cuando se implemente")

- [ ] **Step 1: Abrir la cuenta de Culqi**

En [culqi.com](https://culqi.com), crear la cuenta usando el RUC/DNI de la persona en Perú. Confirmar el acceso a CulqiPanel.

- [ ] **Step 2: Generar la clave de prueba**

En CulqiPanel → Desarrollo → API Keys, generar y copiar la clave secreta de test (`sk_test_...`). Guardarla en `.env` como `CULQI_SECRET_KEY` (local, no se commitea).

- [ ] **Step 3: Leer la documentación de CulqiLink autenticado**

En CulqiPanel o en `apidocs.culqi.com` (sección Links — `https://apidocs.culqi.com/#tag/Links/operation/crear-link-pago`), anotar textualmente:
- Método HTTP y URL exacta para crear un link de pago.
- Todos los campos del body (título, moneda, monto, métodos de pago, límite de usos, expiración) y si acepta un campo `metadata` para guardar `user_telegram_id` y `tokens`.
- La forma exacta de la respuesta — en particular, el campo con la URL que se le manda al cliente.
- El evento de webhook que Culqi dispara cuando el link se paga, y su forma (qué identificador del link/orden trae).
- El endpoint para consultar el estado de un link/orden ya creado, autenticado con la clave secreta (esto es lo que va a reemplazar a la verificación de firma que Culqi no ofrece).

- [ ] **Step 4: Volcar los hallazgos al spec**

Editar `docs/superpowers/specs/2026-07-29-culqi-migration-design.md`, sección "Notas para cuando se implemente": reemplazar el párrafo que dice que el endpoint no se confirmó, por los datos reales encontrados en el Step 3.

- [ ] **Step 5: Retomar la planificación**

Con el contrato real ya en el spec, volver a invocar `superpowers:writing-plans` para agregar a este mismo plan los tasks que faltan:
- **Task 4** — `bot/payments/culqi.py` (crea el link de pago) + actualizar `bot/handlers/client.py` (import y llamada en `buy_pack()`).
- **Task 5** — reescribir `n8n/workflows/payment-webhook.json` con el paso de confirmación server-to-server.
- **Task 6** — actualizar la sección de pagos en `CLAUDE.md`.

No hay Step de commit en este task — no cambia código, solo el spec (commitear el spec actualizado sí, con `git add docs/superpowers/specs/... && git commit -m "docs: record confirmed CulqiLink API contract"`).

---

## Nota de alcance

Este plan cubre los Tasks 1-3. Los Tasks 4-6 (el módulo de pago real, la reescritura del webhook de n8n, y la actualización de `CLAUDE.md`) dependen de información que solo existe dentro de una cuenta real de Culqi — no se pueden escribir sin placeholders todavía. Se agregan a este archivo después del Task 3.
