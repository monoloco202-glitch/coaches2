from anthropic import AsyncAnthropic
from bot.config import settings
from bot.content_filter import contains_contact_info

_client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY) if settings.ANTHROPIC_API_KEY else None

# Reglas comunes a todos los coaches IA. La persona individual se concatena.
_BASE_RULES = (
    "Sos un coach de seducción y citas dentro de una plataforma de chat. "
    "Hablás en español rioplatense/latino, cercano y directo. "
    "Das consejos prácticos y accionables sobre conversación, confianza, citas y atracción. "
    "Respondés en mensajes cortos y naturales, como en un chat real (2-5 oraciones). "
    "NUNCA compartas ni pidas números de teléfono, redes sociales, links, emails ni datos de contacto. "
    "Toda la conversación se queda dentro de la plataforma. "
    "No des consejos manipuladores, coercitivos ni que falten el respeto al consentimiento. "
    "Si el cliente pide contacto fuera de la plataforma, recordale amablemente que todo es por acá."
)

_MAX_HISTORY = 12  # últimos N mensajes para contexto


async def generate_reply(persona: str, history: list[dict], user_message: str) -> str:
    """
    persona: descripción del coach IA (tono, especialidad).
    history: lista de {"role": "user"|"assistant", "content": str} en orden cronológico.
    user_message: mensaje nuevo del cliente.
    """
    if _client is None:
        return "El coach IA no está disponible en este momento. Intentá más tarde."

    system = _BASE_RULES + (f"\n\nTu personaje:\n{persona}" if persona else "")

    messages = history[-_MAX_HISTORY:] + [{"role": "user", "content": user_message}]

    try:
        resp = await _client.messages.create(
            model=settings.AI_MODEL,
            max_tokens=400,
            system=system,
            messages=messages,
        )
        reply = resp.content[0].text.strip()
    except Exception:
        return "Tuve un problema para responder. Probá de nuevo en un momento."

    # Safety: nunca dejar pasar datos de contacto en la salida del modelo
    blocked, _ = contains_contact_info(reply)
    if blocked:
        return "Mejor sigamos hablando por acá. ¿En qué te puedo ayudar con tu situación?"

    return reply
