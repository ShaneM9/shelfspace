"""Shelfspace SE entry point. The default remains a loopback preview."""

import argparse
import os
import sys

from waitress import create_server

from shelfspace import create_app
from shelfspace.config import data_directory
from shelfspace.editions import LOOPBACK_HOSTS, Edition
from shelfspace.instance import instance_lock


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Run Shelfspace: Server Edition on loopback.")
    parser.add_argument("--host", choices=LOOPBACK_HOSTS, default=os.environ.get("SHELFSPACE_HOST", LOOPBACK_HOSTS[0]))
    parser.add_argument("--port", type=int, default=os.environ.get("SHELFSPACE_PORT", "8766"))
    args = parser.parse_args(argv)
    # argparse does not validate choices for a value supplied as the default.
    if args.host not in LOOPBACK_HOSTS:
        parser.error("SHELFSPACE_HOST must be 127.0.0.1 or ::1.")
    if not 1 <= args.port <= 65535:
        parser.error("Port must be between 1 and 65535.")
    return args


def main():
    args = parse_args()
    data = data_directory(Edition.SERVER).resolve()
    data.mkdir(parents=True, exist_ok=True)
    with instance_lock(data / "instance.lock") as acquired:
        if not acquired:
            raise SystemExit("Another Shelfspace process is using this data directory.")
        app = create_app({"DATA_DIR": data, "PROFILE_LOCK_HELD": True}, edition=Edition.SERVER)
        server = create_server(app, host=args.host, port=args.port, threads=6,
                               max_request_body_size=app.config["MAX_CONTENT_LENGTH"], expose_tracebacks=False)
        host = f"[{args.host}]" if ":" in args.host else args.host
        print(f"Shelfspace: Server Edition is available at http://{host}:{args.port}", flush=True)
        updates = app.extensions["updates"]
        updates.schedule()
        try:
            server.run()
        finally:
            updates.stopped.set()
            server.close()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in {"serve", "init", "reset-password", "healthcheck"}:
        from shelfspace.production import main as production
        raise SystemExit(production(sys.argv[1:]))
    main()
