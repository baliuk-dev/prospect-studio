"""Deep links: open the right app with the contact (and the text where the app allows).

Nothing is sent by the app. Every link only opens the person's own phone / messenger /
mail client; the person checks the text and presses "send" there.

- PHONE: tel:+380...; SMS: sms:+380...?body=...
- Viber: viber://chat?number=%2B380... (Viber has no prefilled text: the UI copies it)
- WhatsApp: https://wa.me/380...?text=...
- Telegram: https://t.me/<username> (a Telegram contact) or https://t.me/+380... (phone)
- Instagram: https://ig.me/m/<username>; Facebook: https://m.me/<page>
- E-mail: mailto:<address>?subject=...&body=...

Links are built only from normalized stored contacts (E.164 phones, validated e-mails,
canonical profile URLs), so no user text can change the scheme or the host.
"""
import re
from typing import Iterable, Optional
from urllib.parse import quote, urlsplit

from app.models.business import ContactType
from app.models.communications import Channel
from app.schemas.comms import LinkOut
from app.schemas.crm import ContactOut

# Longer texts are not put into a link (some apps cut them): the UI copies them instead.
MAX_PREFILL = 1800
HANDLE = re.compile(r"^[A-Za-z0-9_.]{1,100}$")
PHONE = re.compile(r"^\+[1-9][0-9]{6,14}$")
EMAIL = re.compile(r"^[^@\s?&#/:]+@[^@\s?&#/:]+\.[^@\s?&#/:]+$")
ALLOWED_SCHEMES = ("tel:", "sms:", "viber://", "mailto:", "https://")

# Contact type -> channels it opens (in this order).
BY_TYPE = {
    ContactType.PHONE: (Channel.PHONE, Channel.VIBER, Channel.WHATSAPP, Channel.TELEGRAM,
                        Channel.SMS),
    ContactType.TELEGRAM: (Channel.TELEGRAM,),
    ContactType.INSTAGRAM: (Channel.INSTAGRAM,),
    ContactType.FACEBOOK: (Channel.FACEBOOK,),
    ContactType.EMAIL: (Channel.EMAIL,),
}
CHANNEL_ORDER = (Channel.PHONE, Channel.VIBER, Channel.TELEGRAM, Channel.WHATSAPP,
                 Channel.INSTAGRAM, Channel.FACEBOOK, Channel.EMAIL, Channel.SMS)


def _q(text: str) -> str:
    return quote(text, safe="")


def _handle(url: str, hosts: tuple[str, ...]) -> Optional[str]:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in hosts:
        return None
    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) != 1 or not HANDLE.match(segments[0]):
        return None
    return segments[0]


def channels_of(contact: ContactOut) -> tuple[str, ...]:
    channels = BY_TYPE.get(contact.type, ())
    if contact.type == ContactType.PHONE and not PHONE.match(contact.value or ""):
        return ()
    return channels


def available(contacts: Iterable[ContactOut]) -> list[str]:
    found = {channel for contact in contacts for channel in channels_of(contact)}
    return [channel for channel in CHANNEL_ORDER if channel in found]


def _phone_label(value: str) -> str:
    if value.startswith("+380") and len(value) == 13:
        return f"+380 {value[4:6]} {value[6:9]} {value[9:11]} {value[11:]}"
    return value


def link(contact: ContactOut, channel: str, text: Optional[str] = None,
         subject: Optional[str] = None) -> Optional[LinkOut]:
    """One link or None when the contact cannot open this channel."""
    if channel not in channels_of(contact):
        return None
    value = contact.value
    fits = bool(text) and len(text) <= MAX_PREFILL
    href: Optional[str] = None
    prefilled = False
    label_value = value
    if contact.type == ContactType.PHONE:
        label_value = _phone_label(value)
        if channel == Channel.PHONE:
            href = f"tel:{value}"
        elif channel == Channel.SMS:
            href = f"sms:{value}" + (f"?body={_q(text)}" if fits else "")
            prefilled = fits
        elif channel == Channel.VIBER:
            href = f"viber://chat?number={_q(value)}"
        elif channel == Channel.WHATSAPP:
            href = f"https://wa.me/{value[1:]}" + (f"?text={_q(text)}" if fits else "")
            prefilled = fits
        elif channel == Channel.TELEGRAM:
            href = f"https://t.me/{value}"
    elif channel == Channel.TELEGRAM:
        handle = _handle(value, ("t.me", "telegram.me"))
        if handle:
            href, label_value = f"https://t.me/{handle}", f"@{handle}"
    elif channel == Channel.INSTAGRAM:
        handle = _handle(value, ("instagram.com",))
        if handle:
            href, label_value = f"https://ig.me/m/{handle}", f"@{handle}"
    elif channel == Channel.FACEBOOK:
        handle = _handle(value, ("facebook.com",))
        href = f"https://m.me/{handle}" if handle else None
        if href is None and value.startswith("https://www.facebook.com/"):
            href = value  # profile.php?id=...: open the profile, the text is copied
    elif channel == Channel.EMAIL:
        if EMAIL.match(value):
            params = []
            if subject:
                params.append(f"subject={_q(subject)}")
            if fits:
                params.append(f"body={_q(text)}")
                prefilled = True
            href = f"mailto:{value}" + ("?" + "&".join(params) if params else "")
    if not href or not href.startswith(ALLOWED_SCHEMES):
        return None
    return LinkOut(channel=channel, label=f"{Channel.LABELS[channel]} · {label_value}",
                   href=href, prefilled=prefilled, contact_id=contact.id,
                   contact_value=value)


def links_for(contacts: Iterable[ContactOut], channel: Optional[str] = None,
              text: Optional[str] = None, subject: Optional[str] = None) -> list[LinkOut]:
    """Links of every live contact (primary first) for one channel or for all of them."""
    contacts = sorted(contacts, key=lambda c: (not c.is_primary, c.id))
    wanted = [channel] if channel else list(CHANNEL_ORDER)
    result: list[LinkOut] = []
    for current in wanted:
        for contact in contacts:
            item = link(contact, current, text, subject)
            if item is not None:
                result.append(item)
    return result
