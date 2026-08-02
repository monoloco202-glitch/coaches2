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
