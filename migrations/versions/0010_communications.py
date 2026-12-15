"""stage 11.3: communications — interaction channel / direction / outcome, message
templates, sales arguments

Revision ID: 0010
Revises: 0009
Create Date: 2027-03-15

- interactions: three new NULLABLE columns (channel, direction, outcome). Existing rows
  keep NULL ("not specified"): nothing is guessed from the old text;
- message_templates: texts with {{variables}} for calls, messengers and e-mail;
- sales_arguments: selling points and answers to objections, per niche or for all.

Data step: a few starter templates and arguments in Ukrainian (the person can edit or
delete them). Niche arguments are added only for the built-in categories that exist.

Downgrade drops the two tables and the three columns (templates and arguments are user
data: the app makes a backup before every migration).
"""
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TEMPLATES = [
    # (name, channel, subject, body)
    ("Знайомство: немає сайту", "ANY", None,
     "Добрий день! Мене звати {{my_name}}, я з {{my_company}}. Шукав(ла) {{name}} в "
     "інтернеті й не знайшов(ла) вашого сайту, а клієнти в {{city}} здебільшого шукають "
     "саме так. Можу безкоштовно показати, як міг би виглядати сайт саме для вас — без "
     "жодних зобов'язань. Цікаво?"),
    ("Демо-сайт готовий", "ANY", None,
     "Добрий день! Підготував(ла) для {{name}} демо-версію сайту: {{demo_link}}\n"
     "Подивіться, будь ласка. Якщо щось змінити чи додати — скажіть, усе налаштую.\n"
     "{{my_name}}, {{my_phone}}"),
    ("Нагадування після паузи", "ANY", None,
     "Добрий день! Нагадаю про себе щодо сайту для {{name}}. Якщо зараз не на часі — "
     "просто напишіть, і я більше не турбуватиму. {{my_name}}"),
    ("Скрипт дзвінка: перший контакт", "PHONE", None,
     "1. Привітатися: «Добрий день! Це {{my_name}}, {{my_company}}. Я щодо {{name}}. "
     "Маєте дві хвилини?»\n"
     "2. Причина дзвінка: «Я помітив(ла), що у вас немає сайту. Клієнти в {{city}} шукають "
     "послуги в Google — і знаходять конкурентів».\n"
     "3. Пропозиція: «Я можу безкоштовно зробити демо-версію вашого сайту, щоб ви "
     "побачили результат до будь-яких рішень».\n"
     "4. Наступний крок: «Куди зручніше надіслати посилання — Viber чи Telegram?»\n"
     "Якщо незручно говорити — запитати, коли передзвонити, і записати нагадування."),
    ("Лист: сайт для бізнесу", "EMAIL", "Сайт для {{name}}",
     "Добрий день!\n\nМене звати {{my_name}}, я з {{my_company}}. Ми робимо сайти для "
     "малого бізнесу в {{city}}.\n\nЯ можу безкоштовно підготувати демо-версію сайту для "
     "{{name}} — ви побачите готовий результат і вирішите, чи він вам потрібен.\n\n"
     "Якщо цікаво, просто дайте відповідь на цей лист.\n\n{{my_signature}}"),
]

GENERIC_ARGUMENTS = [
    # (kind, title, body)
    ("ARGUMENT", "Клієнти шукають в інтернеті",
     "Перед першим візитом більшість людей шукає бізнес у Google і на картах. Без сайту "
     "клієнт бачить лише конкурентів, у яких сайт є."),
    ("ARGUMENT", "Результат до оплати",
     "Демо-версія сайту готова ще до розмови про гроші: власник бачить свій майбутній сайт "
     "і вирішує без ризику."),
    ("ARGUMENT", "Працює цілодобово",
     "Сайт відповідає на типові питання (ціни, адреса, години роботи) навіть уночі, коли "
     "телефон ніхто не бере."),
    ("OBJECTION", "У нас уже є Instagram",
     "Instagram — чудово, сайт його не замінює, а доповнює: у Google сторінки Instagram "
     "майже не видно, а сайт видно. І на сайті не губляться ціни та контакти серед постів."),
    ("OBJECTION", "Зараз немає часу",
     "Розумію. Від вас потрібно лише кілька хвилин, щоб подивитися демо. Коли буде зручніше "
     "— завтра чи наприкінці тижня?"),
    ("OBJECTION", "Це дорого",
     "Скільки коштує один новий клієнт для вас? Сайт окупається кількома клієнтами, а "
     "демо ви бачите безкоштовно ще до рішення."),
    ("OBJECTION", "Клієнтів і так вистачає",
     "Чудово, що є попит! Сайт допомагає обирати кращих клієнтів і піднімати ціни, а "
     "також тримає позиції, коли конкуренти теж вийдуть в інтернет."),
]

NICHE_ARGUMENTS = {
    "cafe": [("ARGUMENT", "Меню й ціни онлайн",
              "Гості хочуть побачити меню й ціни до візиту. Сторінка меню на сайті — "
              "найчастіше відкривана сторінка закладу.")],
    "restaurant": [("ARGUMENT", "Бронювання столика",
                    "Форма бронювання на сайті — менше дзвінків у години пік і жодного "
                    "втраченого гостя.")],
    "coffee-shop": [("ARGUMENT", "Знайти поруч",
                     "Людина шукає «кава поруч» — сайт з адресою, годинами роботи й фото "
                     "допомагає обрати саме вас.")],
    "beauty-salon": [("ARGUMENT", "Запис онлайн 24/7",
                      "Клієнтки записуються ввечері й у вихідні — сайт приймає запис, "
                      "коли адміністратор не на зв'язку.")],
    "barbershop": [("ARGUMENT", "Портфоліо робіт",
                    "Фото стрижок і майстрів на сайті продають краще за будь-який текст.")],
    "hairdresser": [("ARGUMENT", "Ціни без дзвінка",
                     "Прайс на сайті знімає половину дзвінків «скільки коштує» і приводить "
                     "клієнтів, які вже згодні з ціною.")],
    "dentist": [("ARGUMENT", "Довіра пацієнтів",
                 "Пацієнт обирає клініку за лікарями, ліцензіями й відгуками — сайт "
                 "показує це ще до першого дзвінка.")],
    "medical-center": [("ARGUMENT", "Запис до лікаря",
                        "Розклад лікарів і запис онлайн економлять час реєстратури й "
                        "пацієнтів.")],
    "car-service": [("ARGUMENT", "Ціни на роботи",
                     "Орієнтовні ціни на типові роботи на сайті приводять клієнтів, які "
                     "вже готові приїхати.")],
    "car-wash": [("ARGUMENT", "Без черги",
                  "Години роботи, ціни й запис на час на сайті — менше черг і простоїв.")],
    "hotel": [("ARGUMENT", "Пряме бронювання",
               "Бронювання напряму через сайт — без комісії сервісів бронювання.")],
    "fitness": [("ARGUMENT", "Розклад і абонементи",
                 "Розклад тренувань і ціни абонементів — те, що шукають перед першим "
                 "візитом.")],
    "legal": [("ARGUMENT", "Експертиза й довіра",
               "Сайт з напрямами практики, кейсами й контактами формує довіру до першої "
               "консультації.")],
    "construction": [("ARGUMENT", "Портфоліо об'єктів",
                      "Фото завершених об'єктів — головний аргумент для замовника.")],
    "shop": [("ARGUMENT", "Асортимент онлайн",
              "Покупці перевіряють наявність і ціни до того, як прийти в магазин.")],
}


def upgrade() -> None:
    op.add_column("interactions", sa.Column("channel", sa.String(length=20), nullable=True))
    op.add_column("interactions", sa.Column("direction", sa.String(length=10), nullable=True))
    op.add_column("interactions", sa.Column("outcome", sa.String(length=30), nullable=True))

    templates = op.create_table(
        "message_templates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("usage_count", sa.Integer(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_message_templates_channel", "message_templates", ["channel"])

    arguments = op.create_table(
        "sales_arguments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sales_arguments_category_id_kind", "sales_arguments",
                    ["category_id", "kind"])

    now = datetime.now(timezone.utc)
    op.bulk_insert(templates, [
        {"name": name, "channel": channel, "category_id": None, "subject": subject,
         "body": body, "is_active": True, "position": index, "usage_count": 0,
         "last_used_at": None, "created_at": now, "updated_at": now}
        for index, (name, channel, subject, body) in enumerate(TEMPLATES)
    ])
    rows = [
        {"kind": kind, "category_id": None, "title": title, "body": body, "is_active": True,
         "position": index, "created_at": now, "updated_at": now}
        for index, (kind, title, body) in enumerate(GENERIC_ARGUMENTS)
    ]
    if not context.is_offline_mode():
        categories = dict(op.get_bind().execute(sa.text(
            "SELECT slug, id FROM categories WHERE is_custom = :custom"),
            {"custom": False}).all())
        for slug, items in NICHE_ARGUMENTS.items():
            if slug not in categories:
                continue
            for index, (kind, title, body) in enumerate(items):
                rows.append({"kind": kind, "category_id": categories[slug], "title": title,
                             "body": body, "is_active": True, "position": index,
                             "created_at": now, "updated_at": now})
    op.bulk_insert(arguments, rows)


def downgrade() -> None:
    op.drop_index("ix_sales_arguments_category_id_kind", table_name="sales_arguments")
    op.drop_table("sales_arguments")
    op.drop_index("ix_message_templates_channel", table_name="message_templates")
    op.drop_table("message_templates")
    if context.is_offline_mode():
        # `--sql` cannot reflect the table for a batch copy; SQLite 3.35+ (and every
        # other backend) drops a plain, unindexed column natively.
        for column in ("outcome", "direction", "channel"):
            op.drop_column("interactions", column)
        return
    with op.batch_alter_table("interactions") as batch:
        batch.drop_column("outcome")
        batch.drop_column("direction")
        batch.drop_column("channel")
