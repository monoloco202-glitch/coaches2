import re

# Phone-like: 7+ digits allowing spaces, dashes, dots, parens, leading +
_PHONE = re.compile(r"(?:\+?\d[\s\-\.\(\)]*){7,}")

# @handles (telegram, instagram, etc.)
_HANDLE = re.compile(r"@\w{3,}")

# URLs and domain-like tokens
_URL = re.compile(
    r"(?:https?://|www\.|t\.me/|wa\.me/|\b\w+\.(?:com|net|io|me|pe|org|app|co))",
    re.IGNORECASE,
)

# Emails
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", re.IGNORECASE)

# Contact keywords (with accent-insensitive variants)
_KEYWORDS = re.compile(
    r"\b("
    r"whats?app|wsp|wpp|wasap|guasap|"
    r"telegram|insta(?:gram)?|ig|snap(?:chat)?|signal|tiktok|"
    r"facebook|fb|messenger|"
    r"gmail|hotmail|outlook|correo|e-?mail|"
    r"cel(?:ular)?|telefono|tel[eé]fono|n[uú]mero|numero|"
    r"ll[aá]mame|llamame|escr[ií]beme|escribeme|cont[aá]ctame|contactame"
    r")\b",
    re.IGNORECASE,
)

# Spelled-out digit sequences (evasion): cero uno dos ... 5+ in a row
_NUMBER_WORDS = re.compile(
    r"\b(cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)\b",
    re.IGNORECASE,
)


def contains_contact_info(text: str) -> tuple[bool, str]:
    """
    Detect attempts to exchange contact info / coordinates.
    Returns (blocked, reason_label).
    """
    if _EMAIL.search(text):
        return True, "email"
    if _URL.search(text):
        return True, "url"
    if _HANDLE.search(text):
        return True, "handle"
    if _PHONE.search(text):
        return True, "phone"
    if _KEYWORDS.search(text):
        return True, "keyword"
    # 5+ spelled-out number words = likely a dictated phone number
    if len(_NUMBER_WORDS.findall(text)) >= 5:
        return True, "spelled_number"
    return False, ""
