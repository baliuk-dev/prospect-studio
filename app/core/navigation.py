"""Single source of truth for the main navigation and module roadmap.

Stage 12.2: the order and the names follow the daily work — Мій день, Dashboard,
Lead Finder, Перевірка сайтів, Ліди, Demo Studio, Продажі, Звіти, Налаштування.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class NavItem:
    key: str
    label: str
    path: str
    icon: str
    stage: int
    ready: bool
    summary: str
    features: tuple[str, ...] = ()


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem(
        key="today",
        label="Мій день",
        path="/today",
        icon="today",
        stage=11,
        ready=True,
        summary="Що зробити сьогодні: прострочене, нагадування, кроки послідовностей, "
                "відповіді клієнтів і гарячі ліди.",
        features=(
            "Прострочені й сьогоднішні нагадування та кроки послідовностей",
            "Відповіді клієнтів, на які ще не відповіли",
            "Гарячі ліди без запланованого контакту",
            "Сповіщення в браузері",
        ),
    ),
    NavItem(
        key="dashboard",
        label="Dashboard",
        path="/",
        icon="dashboard",
        stage=3,
        ready=True,
        summary="Огляд стану платформи та ключових показників.",
    ),
    NavItem(
        key="lead_finder",
        label="Lead Finder",
        path="/lead-finder",
        icon="search",
        stage=5,
        ready=True,
        summary="Пошук бізнесів по всій Україні за областю, містом і категорією.",
        features=(
            "Каскадний вибір області та населеного пункту",
            "Пошук через OpenStreetMap (Overpass API)",
            "Черга завдань із прогресом, паузою та скасуванням",
            "Відновлення незавершених завдань після перезапуску",
            "Дедуплікація за телефоном, координатами та схожістю назви",
        ),
    ),
    NavItem(
        key="verification",
        label="Перевірка сайтів",
        path="/verification",
        icon="shield",
        stage=6,
        ready=True,
        summary="Багаторівнева перевірка того, чи справді в бізнесу немає власного сайту.",
        features=(
            "Кілька незалежних перевірок із збереженням доказів",
            "Статуси та рівень впевненості для кожного бізнесу",
            "Збір публічних контактів і соцмереж",
            "Ручне підтвердження відсутності сайту",
        ),
    ),
    NavItem(
        key="leads",
        label="Ліди",
        path="/leads",
        icon="users",
        stage=7,
        ready=True,
        summary="База бізнесів і CRM: картки, фільтри, статуси, нотатки та історія.",
        features=(
            "Серверна пагінація, сортування та фільтри",
            "CRM-статуси, пріоритети та нагадування",
            "Детальна картка бізнесу з історією змін",
            "Історія взаємодії та заплановані дії",
        ),
    ),
    NavItem(
        key="demo_studio",
        label="Demo Studio",
        path="/demo-studio",
        icon="layout",
        stage=9,
        ready=True,
        summary="Генератор персональних демо-сайтів для бізнесів без власного сайту.",
        features=(
            "Чотири дизайн-системи: Apple Glass, Premium Dark, Editorial Minimal, Modern Motion",
            "Десять шаблонів під категорії бізнесу, лише реальні дані з бази",
            "Секції: додавання, порядок, видимість, тексти, налаштування й анімації",
            "Попередній перегляд у пісочниці, збереження з контролем версії",
        ),
    ),
    NavItem(
        key="proposals",
        label="Продажі",
        path="/proposals",
        icon="doc",
        stage=11,
        ready=True,
        summary="Комерційні пропозиції, угоди та каталог послуг із цінами.",
        features=(
            "Каталог послуг і пакетів із цінами в гривнях, доларах чи євро",
            "Пропозиції з номером, знижками, податком і друком у PDF",
            "Угоди за етапами з сумами та ймовірністю",
            "Статуси пропозицій оновлюють CRM-статус ліда",
        ),
    ),
    NavItem(
        key="reports",
        label="Звіти",
        path="/reports",
        icon="sheet",
        stage=8,
        ready=True,
        summary="Звіти по базі лідів і експорт в Excel із фільтрами та статистикою.",
        features=(
            "Звіти: воронка CRM, міста, категорії, сайти, контакти, активність",
            "Періоди: сьогодні, 7 / 30 / 90 днів, увесь час, власний",
            "Експорт лідів в Excel: усі, вибрані або за фільтрами",
            "Автофільтри, закріплена шапка, кольорові статуси, посилання",
        ),
    ),
    NavItem(
        key="settings",
        label="Налаштування",
        path="/settings",
        icon="sliders",
        stage=3,
        ready=True,
        summary="Налаштування інтерфейсу та інформація про систему.",
    ),
)


