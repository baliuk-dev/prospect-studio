"""Run the application: python -m app"""
import uvicorn

from app.core.config import get_settings


def main() -> None:
    settings = get_settings()
    # One process, no auto-reload: the background worker lives inside this process.
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    main()

