"""Stage 4 browser checks: the PUBLIC demo server (its own CSP and MIME rules) on the temporary
public folder of a _tools/demo_v1_server.py run (never the real one).
Usage: python -B _tools/public_server_run.py <run-dir>      -> http://127.0.0.1:59179/
"""
import os
import sys
from pathlib import Path

SANDBOX = Path(__file__).resolve().parent.parent
run = Path(sys.argv[1]).resolve()
if SANDBOX / "_tools" / ".tmp-demo-v1" not in run.parents:
    sys.exit("run directory must be inside _tools/.tmp-demo-v1")
os.environ.update({"DATABASE_URL": f"sqlite:///{(run / 'test.db').as_posix()}", "STORAGE_DIR": str(run / "storage"),
                   "LOG_DIR": str(run / "logs"), "PUBLIC_SITE_DIR": ""})
sys.path.insert(0, str(SANDBOX))
os.chdir(SANDBOX)

import uvicorn  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.public_server.config import PublicConfig  # noqa: E402
from app.public_server.server import create_app  # noqa: E402

site = Path(get_settings().effective_public_site_dir).resolve()
assert run in site.parents, site
uvicorn.run(create_app(PublicConfig(site_dir=site, port=59179, main_port=8797)), host="127.0.0.1", port=59179,
            log_level="warning", access_log=False)
