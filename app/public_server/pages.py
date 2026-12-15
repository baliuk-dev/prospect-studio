"""HTML of the public server: the feedback block added to a published page, the 404 page.

The published index.html is the main app's static export (all business texts escaped by
its renderer). The server adds two fixed fragments: a stylesheet link before </head> and
the feedback block after </main> (else before </body>). The only per-request values are
the signed form token (hex and digits) and one of the fixed messages chosen by a short
code: nothing from the request is echoed into a page.
"""
from html import escape
from typing import Optional

FEEDBACK_CSS_PATH = "/_ps/feedback.css"
CSS_LINK = f'<link rel="stylesheet" href="{FEEDBACK_CSS_PATH}">'
MESSAGES = {
    "ok": ("ok", "Дякуємо! Відгук надіслано — автор демо його побачить."),
    "early": ("warn", "Форму надіслано надто швидко. Зачекайте кілька секунд і надішліть ще раз."),
    "expired": ("warn", "Сторінка була відкрита задовго. Оновіть її й надішліть відгук знову."),
    "invalid": ("warn", "Не вдалося прийняти відгук. Оновіть сторінку й спробуйте ще раз."),
    "reaction": ("warn", "Оберіть, будь ласка, реакцію: «Подобається», «Є побажання» або "
                         "«Не цікаво»."),
    "limit": ("warn", "Зараз відгуків забагато. Спробуйте, будь ласка, пізніше."),
}
REACTION_LABELS = (("LIKE", "Подобається"), ("CHANGES", "Є побажання"), ("NO", "Не цікаво"))


def _message(code: Optional[str]) -> str:
    if code not in MESSAGES:
        return ""
    kind, text = MESSAGES[code]
    role = "status" if kind == "ok" else "alert"
    return f'<p class="ps-fb__msg ps-fb__msg--{kind}" role="{role}">{escape(text)}</p>'


def feedback_block(form_token: str, status: Optional[str]) -> str:
    message = _message(status)
    if status == "ok":
        body = message
    else:
        choices = "".join(
            f'<label class="ps-fb__choice"><input type="radio" name="reaction" value="{key}" '
            f'required><span>{escape(label)}</span></label>' for key, label in REACTION_LABELS)
        body = (
            f'{message}<form class="ps-fb__form" method="post" action="feedback" '
            'accept-charset="utf-8" autocomplete="off">'
            f'<input type="hidden" name="t" value="{escape(form_token)}">'
            '<fieldset class="ps-fb__reactions"><legend>Ваша реакція</legend>'
            f'{choices}</fieldset>'
            '<label class="ps-fb__field"><span>Коментар (необов\'язково)</span>'
            '<textarea name="comment" rows="3" maxlength="1000"></textarea></label>'
            '<div class="ps-fb__row">'
            '<label class="ps-fb__field"><span>Ім\'я (необов\'язково)</span>'
            '<input type="text" name="name" maxlength="100"></label>'
            '<label class="ps-fb__field"><span>Телефон або e-mail, якщо чекаєте відповіді'
            '</span><input type="text" name="contact" maxlength="200"></label></div>'
            '<div class="ps-fb__hp" aria-hidden="true"><label>Не заповнюйте це поле '
            '<input type="text" name="website" tabindex="-1" autocomplete="off"></label></div>'
            '<p class="ps-fb__note">Відгук побачить лише автор цього демо. Ми не ставимо '
            'cookies і не збираємо інших даних.</p>'
            '<button type="submit" class="ps-fb__btn">Надіслати відгук</button></form>')
    return (
        '<section class="ps-fb" id="ps-feedback" aria-labelledby="ps-fb-title">'
        '<div class="ps-fb__inner"><h2 class="ps-fb__title" id="ps-fb-title">'
        'Як вам цей демо-сайт?</h2><p class="ps-fb__lead">Це демонстраційна версія сайту. '
        'Скажіть, що думаєте, — це займе пів хвилини.</p>'
        f'{body}</div></section>')


def inject(html: str, block: Optional[str]) -> str:
    """The page with the stylesheet link and the feedback block (None = no block)."""
    if block is None:
        return html
    head, sep, rest = html.partition("</head>")
    if sep:
        html = f"{head}{CSS_LINK}{sep}{rest}"
    for marker, after in (("</main>", True), ("</body>", False)):
        start, sep, end = html.rpartition(marker)
        if sep:
            return f"{start}{sep}{block}{end}" if after else f"{start}{block}{sep}{end}"
    return html + block


NOT_FOUND_HTML = (
    '<!doctype html><html lang="uk"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    '<meta name="robots" content="noindex, nofollow"><title>Сторінка недоступна</title>'
    f'{CSS_LINK}</head><body class="ps-page"><main class="ps-page__box">'
    '<h1>Сторінка недоступна</h1><p>Посилання недійсне або демо вже знято з публікації. '
    'Попросіть нове посилання в того, хто його надіслав.</p></main></body></html>')
LIMIT_HTML = NOT_FOUND_HTML.replace("Сторінка недоступна", "Забагато запитів").replace(
    "Посилання недійсне або демо вже знято з публікації. Попросіть нове посилання в того, хто "
    "його надіслав.", "Спробуйте, будь ласка, пізніше.")

FEEDBACK_CSS = """
.ps-fb{margin:0;padding:40px 16px;background:#eef1f6;color:#1d2233;
  font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.ps-fb *{box-sizing:border-box}
.ps-fb__inner{max-width:640px;margin:0 auto;padding:24px;background:#fff;border-radius:14px;
  border:1px solid #d8dde8;box-shadow:0 6px 24px rgba(20,30,60,.08)}
.ps-fb__title{margin:0 0 6px;font-size:22px;line-height:1.25;color:#1d2233;font-weight:700}
.ps-fb__lead,.ps-fb__note{margin:0 0 16px;color:#4e566b;font-size:15px}
.ps-fb__note{margin:12px 0;font-size:13px}
.ps-fb__form{margin:0}
.ps-fb__reactions{margin:0 0 14px;padding:0;border:0;display:flex;flex-wrap:wrap;gap:8px}
.ps-fb__reactions legend{padding:0;margin:0 0 8px;font-weight:600;font-size:15px;color:#1d2233}
.ps-fb__choice{display:inline-flex;align-items:center;gap:8px;min-height:44px;padding:8px 14px;
  border:1px solid #c5ccda;border-radius:999px;background:#f7f8fb;cursor:pointer;color:#1d2233}
.ps-fb__choice input{margin:0;width:18px;height:18px;accent-color:#2f5bea}
.ps-fb__choice:has(input:checked){border-color:#2f5bea;background:#e9efff}
.ps-fb__field{display:flex;flex-direction:column;gap:4px;margin:0 0 12px;font-size:14px;
  color:#39415a;flex:1 1 220px;min-width:0}
.ps-fb__row{display:flex;flex-wrap:wrap;gap:0 12px}
.ps-fb input[type=text],.ps-fb textarea{width:100%;font:inherit;font-size:16px;color:#1d2233;
  background:#fff;border:1px solid #c5ccda;border-radius:10px;padding:10px 12px;min-height:44px}
.ps-fb textarea{resize:vertical;min-height:88px}
.ps-fb input:focus-visible,.ps-fb textarea:focus-visible,.ps-fb__btn:focus-visible{
  outline:3px solid #8aa6ff;outline-offset:2px}
.ps-fb__btn{display:inline-flex;align-items:center;justify-content:center;min-height:46px;
  padding:10px 22px;border:0;border-radius:10px;background:#2f5bea;color:#fff;font:inherit;
  font-weight:600;cursor:pointer}
.ps-fb__btn:hover{background:#2248c8}
.ps-fb__msg{margin:0 0 14px;padding:12px 14px;border-radius:10px;font-size:15px}
.ps-fb__msg--ok{background:#e5f6ec;color:#155c33;border:1px solid #b5e2c6}
.ps-fb__msg--warn{background:#fff4e0;color:#7a4b00;border:1px solid #f1d39a}
.ps-fb__hp{position:absolute!important;left:-10000px!important;width:1px;height:1px;
  overflow:hidden}
.ps-page{margin:0;min-height:100vh;display:grid;place-items:center;background:#f6f7fb;
  color:#1d2233;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.ps-page__box{max-width:420px;padding:32px;text-align:center}
.ps-page__box h1{font-size:22px;margin:0 0 8px}.ps-page__box p{margin:0;color:#5b6275}
@media (max-width:480px){.ps-fb{padding:24px 10px}.ps-fb__inner{padding:18px}
  .ps-fb__choice{flex:1 1 100%}}
""".strip()
