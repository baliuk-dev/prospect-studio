"""Run the public demo server: python -m app.public_server (run_public.bat on Windows).

uvicorn without access log (paths contain the secret tokens), without the Server header,
with a small concurrency limit and short keep-alive (a home computer behind a tunnel).
"""
import logging
import sys

import uvicorn

from app.public_server.config import ConfigError, load


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load()
    except ConfigError as exc:
        print(f"Помилка налаштувань публічного сервера: {exc}", file=sys.stderr)
        return 2
    from app.public_server.server import create_app

    print(f"Публічний демо-сервер: http://{config.host}:{config.port}/ "
          f"(папка {config.site_dir}). Зупинити — Ctrl+C.")
    uvicorn.run(create_app(config), host=config.host, port=config.port, access_log=False,
                server_header=False, proxy_headers=False, limit_concurrency=64,
                timeout_keep_alive=5, h11_max_incomplete_event_size=16 * 1024,
                log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
