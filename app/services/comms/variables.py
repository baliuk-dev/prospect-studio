"""Template variables: {{name}}, {{city}}, {{my_name}}, ...

Rules:
- only the listed variables exist; an unknown one is an error when the template is saved;
- values come only from the lead card and the user's profile. A variable without a value
  is an error of the render (the text is not ready to be sent), never a guess or an
  empty gap in the text;
- the result is plain text (it goes into a messenger, an e-mail or the clipboard): it is
  never inserted into a page as HTML.
"""
import re
from dataclasses import dataclass
from typing import Optional

from app.schemas.comms import MissingValue, Profile, VariableOut

PATTERN = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
BRACES = re.compile(r"\{\{|\}\}")
MARK_OPEN, MARK_CLOSE = "⟨", "⟩"

FIX_CARD = "Заповни в картці ліда: «Дані бізнесу»"
FIX_CONTACTS = "Додай у картці ліда: «Контакти»"
FIX_PROFILE = "Заповни в Налаштування → «Профіль»"


@dataclass(frozen=True)
class Variable:
    key: str
    label: str
    group: str  # lead | profile
    hint: str
    example: str


VARIABLES = (
    Variable("name", "Назва бізнесу", "lead", FIX_CARD, "Кава на Ринку"),
    Variable("category", "Категорія", "lead", FIX_CARD, "Кав'ярні"),
    Variable("city", "Місто", "lead", FIX_CARD, "Львів"),
    Variable("address", "Адреса", "lead", FIX_CARD, "пл. Ринок, 10"),
    Variable("website", "Сайт бізнесу", "lead", FIX_CARD, "https://kava.example"),
    Variable("phone", "Телефон бізнесу", "lead", FIX_CONTACTS, "+380671234567"),
    Variable("email", "E-mail бізнесу", "lead", FIX_CONTACTS, "kava@example.com"),
    Variable("demo_link", "Посилання на демо-сайт", "lead",
             "Створи демо-сайт і опублікуй його для клієнта (Demo Studio → «Клієнту» → "
             "«Опублікувати»)",
             "https://demo.example/d/…/"),
    Variable("my_name", "Ваше ім'я", "profile", FIX_PROFILE, "Олена"),
    Variable("my_company", "Ваша компанія", "profile", FIX_PROFILE, "Studio Web"),
    Variable("my_position", "Ваша посада", "profile", FIX_PROFILE, "веб-дизайнерка"),
    Variable("my_phone", "Ваш телефон", "profile", FIX_PROFILE, "+380 50 321 54 76"),
    Variable("my_email", "Ваш e-mail", "profile", FIX_PROFILE, "olena@example.com"),
    Variable("my_website", "Ваш сайт", "profile", FIX_PROFILE, "https://studio.example"),
    Variable("my_telegram", "Ваш Telegram", "profile", FIX_PROFILE, "@olena_web"),
    Variable("my_signature", "Підпис", "profile", FIX_PROFILE, "Олена, Studio Web"),
)
BY_KEY = {variable.key: variable for variable in VARIABLES}
PROFILE_FIELDS = {"my_name": "name", "my_company": "company", "my_position": "position",
                  "my_phone": "phone", "my_email": "email", "my_website": "website",
                  "my_telegram": "telegram", "my_signature": "signature"}


def catalog() -> list[VariableOut]:
    return [VariableOut(key=v.key, label=v.label, group=v.group, hint=v.hint,
                        example=v.example) for v in VARIABLES]


def used(*texts: Optional[str]) -> list[str]:
    """Variables used by the texts, in the order of first use."""
    keys: list[str] = []
    for text in texts:
        for match in PATTERN.finditer(text or ""):
            if match.group(1) not in keys:
                keys.append(match.group(1))
    return keys


def errors(*texts: Optional[str]) -> list[str]:
    """Problems that make a template invalid: unknown variables, stray braces."""
    problems: list[str] = []
    unknown = [key for key in used(*texts) if key not in BY_KEY]
    if unknown:
        problems.append("Невідомі змінні: " + ", ".join("{{" + key + "}}" for key in unknown)
                        + ". Доступні — у списку змінних")
    for text in texts:
        if BRACES.search(PATTERN.sub("", text or "")):
            problems.append("Незакрита або порожня змінна: змінна пишеться як {{name}}")
            break
    return problems


def profile_values(profile: Profile) -> dict[str, Optional[str]]:
    return {key: (getattr(profile, field) or None) for key, field in PROFILE_FIELDS.items()}


def sample_values() -> dict[str, Optional[str]]:
    return {variable.key: variable.example for variable in VARIABLES}


def render(text: Optional[str], values: dict[str, Optional[str]],
           hints: Optional[dict[str, str]] = None) -> tuple[str, str, list[MissingValue]]:
    """(text, preview, missing): text has every value; preview marks the missing ones.
    hints: what to do for a missing value of this lead (e.g. {{demo_link}}: "publish the
    demo" or "set the public address"); the variable's general hint otherwise."""
    missing: list[MissingValue] = []
    hints = hints or {}

    def full(match: re.Match) -> str:
        value = values.get(match.group(1))
        return value if value else ""

    def marked(match: re.Match) -> str:
        key = match.group(1)
        value = values.get(key)
        if value:
            return value
        variable = BY_KEY.get(key)
        label = variable.label if variable else key
        if variable and all(item.key != key for item in missing):
            missing.append(MissingValue(key=key, label=variable.label,
                                        hint=hints.get(key) or variable.hint))
        return f"{MARK_OPEN}{label}{MARK_CLOSE}"

    source = text or ""
    preview = PATTERN.sub(marked, source)
    return PATTERN.sub(full, source), preview, missing
