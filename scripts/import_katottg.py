"""Import the KATOTTG dictionary from the command line.

    python -m scripts.import_katottg <file.xlsx|file.csv> [--label TEXT] [--dry-run] [--force]
"""
import argparse
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import setup_logging, shutdown_logging
from app.database.session import dispose_engine, get_session_factory, init_engine
from app.services.geo.importer import analyze_file, apply_import, sha256_of
from app.services.geo.place_types import LEVEL_LABELS


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Імпорт довідника КАТОТТГ")
    parser.add_argument("file", help="Шлях до файла .xlsx або .csv")
    parser.add_argument("--label", default=None, help="Позначка версії довідника")
    parser.add_argument("--dry-run", action="store_true", help="Лише перевірити файл")
    parser.add_argument("--force", action="store_true", help="Дозволити файл, значно менший за базу")
    args = parser.parse_args(argv)

    path = Path(args.file)
    if not path.is_file():
        print(f"Файл не знайдено: {path}")
        return 2

    settings = get_settings()
    settings.ensure_directories()
    setup_logging(settings)
    init_engine(settings.effective_database_url, echo=settings.sql_echo)
    try:
        parsed = analyze_file(path)
        print(f"Прочитано рядків: {parsed.rows_read}, об'єктів у файлі: {len(parsed.records)}")
        for level in range(1, 6):
            count = sum(1 for record in parsed.records.values() if record.level == level)
            print(f"  {LEVEL_LABELS[level]}: {count}")
        for warning in parsed.report_warnings():
            print(f"  ! {warning}")

        if args.dry_run:
            print("Режим перевірки: у базу нічого не записано.")
            return 0

        with get_session_factory()() as db:
            run = apply_import(
                db,
                parsed,
                filename=path.name,
                sha256=sha256_of(path),
                label=args.label,
                force=args.force,
            )
        print(
            f"Готово: створено {run.created_count}, оновлено {run.updated_count}, "
            f"без змін {run.unchanged_count}, вимкнено {run.deactivated_count}, "
            f"повернуто {run.reactivated_count}."
        )
        return 0
    except AppError as exc:
        print(f"Помилка: {exc.message}")
        return 1
    finally:
        dispose_engine()
        shutdown_logging()


if __name__ == "__main__":
    sys.exit(main())

