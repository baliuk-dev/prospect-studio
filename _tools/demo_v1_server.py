"""Stage 1 browser checks: the sandbox app on a TEMPORARY database and storage.

Never touches storage/prospect.db, storage/ or .env of the sandbox: every path is an
environment variable pointing into _tools/.tmp-demo-v1/<run>/ (env vars win over .env),
background work is off, the port is 127.0.0.1:8797 (not 8000 / 8001 / 8790).
Usage: python -B _tools/demo_v1_server.py <run-dir> [--library-fixture | --library-dir <store>]
"""
import os
import sys
from pathlib import Path

SANDBOX = Path(__file__).resolve().parent.parent
run = Path(sys.argv[1]).resolve()
if SANDBOX / "_tools" / ".tmp-demo-v1" not in run.parents:
    sys.exit("run directory must be inside _tools/.tmp-demo-v1")
run.mkdir(parents=True, exist_ok=True)
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(run / 'test.db').as_posix()}",
    "STORAGE_DIR": str(run / "storage"), "LOG_DIR": str(run / "logs"), "PUBLIC_SITE_DIR": "",
    "WORKER_ENABLED": "false", "SCORING_BACKGROUND": "false", "BACKUP_AUTO": "false",
    "PUBLIC_DEMO_PORT": "59179", "ALLOWED_HOSTS": "", "HOST": "127.0.0.1", "PORT": "8797",
})
os.environ.pop("PUBLIC_DEMO_BASE_URL", None)
sys.path.insert(0, str(SANDBOX))
os.chdir(SANDBOX)

if "--library-fixture" in sys.argv:      # stage 3: a temporary template library (technical fixture)
    from tests.library_fixtures import build_store
    os.environ["TEMPLATE_LIBRARY_DIR"] = str(build_store(run / "library"))
elif "--library-dir" in sys.argv:       # stage 4: a given store (default: the app's real store, read-only use)
    os.environ["TEMPLATE_LIBRARY_DIR"] = str(Path(sys.argv[sys.argv.index("--library-dir") + 1]).resolve())

import uvicorn  # noqa: E402
from alembic import command  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from tests.helpers import make_alembic_config  # noqa: E402

settings = get_settings()
# refuse to start unless the database, storage and public folder are all inside the run directory
assert run.as_posix() in settings.effective_database_url, settings.effective_database_url
for path in (settings.storage_dir, settings.log_dir, settings.effective_public_site_dir):
    assert run in Path(path).resolve().parents, path
settings.ensure_directories()
command.upgrade(make_alembic_config(settings.effective_database_url), "head")

from app.main import create_app  # noqa: E402

uvicorn.run(create_app(), host="127.0.0.1", port=8797, log_level="warning")
