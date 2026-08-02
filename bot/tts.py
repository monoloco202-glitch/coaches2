import asyncio
import shutil
import httpx
from bot.config import settings

_ELEVEN_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
_MODEL = "eleven_flash_v2_5"  # baja latencia, barato
_DEFAULT_VOICE = "21m00Tcm4TlvDq8ikWAM"  # Rachel (fallback)

_HAS_FFMPEG = shutil.which("ffmpeg") is not None


async def synth(text: str, voice_id: str | None) -> tuple[bytes, bool]:
    """
    Genera audio del texto. Devuelve (audio_bytes, is_ogg_opus).
    is_ogg_opus=True -> enviar con send_voice (voice note real).
    is_ogg_opus=False -> mp3, enviar con send_audio.
    Lanza RuntimeError si no hay API key o falla la request.
    """
    if not settings.ELEVENLABS_API_KEY:
        raise RuntimeError("ELEVENLABS_API_KEY no configurada")

    url = _ELEVEN_URL.format(voice_id=voice_id or _DEFAULT_VOICE)
    async with httpx.AsyncClient(timeout=30) as http:
        resp = await http.post(
            url,
            params={"output_format": "mp3_44100_128"},
            headers={
                "xi-api-key": settings.ELEVENLABS_API_KEY,
                "accept": "audio/mpeg",
                "content-type": "application/json",
            },
            json={"text": text, "model_id": _MODEL},
        )
    if resp.status_code != 200:
        raise RuntimeError(f"ElevenLabs error {resp.status_code}: {resp.text[:200]}")

    mp3 = resp.content
    if not _HAS_FFMPEG:
        return mp3, False

    ogg = await _to_ogg_opus(mp3)
    return (ogg, True) if ogg else (mp3, False)


async def _to_ogg_opus(mp3: bytes) -> bytes | None:
    """Convert mp3 to ogg/opus via ffmpeg. Returns None on failure."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", "pipe:0", "-c:a", "libopus", "-b:a", "32k", "-f", "ogg", "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await proc.communicate(input=mp3)
        if proc.returncode == 0 and out:
            return out
    except Exception:
        pass
    return None
