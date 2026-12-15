"""Explicit production launcher, provisioning and readiness commands."""

import argparse
import getpass
import ipaddress
import json
import os
import signal
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from threading import Event, Thread
from urllib.request import ProxyHandler, Request, build_opener

from sqlalchemy.exc import SQLAlchemyError
from waitress import create_server, wasyncore

from . import create_app
from .editions import Edition
from .instance import instance_lock
from .models import db
from .server_policy import (SECURITY_DB, ServerPolicy, install_logging, integer_option, profile_path,
                            require_existing_profile)
from .server_security import OwnerStore, valid_password


def parse_production_args(argv):
    parser = argparse.ArgumentParser(description="Provision or run production Shelfspace: Server Edition.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "healthcheck"):
        command = commands.add_parser(name)
        command.add_argument("--host")
        command.add_argument("--port", type=int)
    for name in ("init", "reset-password"):
        command = commands.add_parser(name)
        command.add_argument("--password-file", type=Path, help="Read a password from a protected local file.")
    return parser.parse_args(argv)


def address_for(args):
    address = ipaddress.ip_address(args.host or os.environ.get("SHELFSPACE_HOST") or "0.0.0.0")
    if address.is_multicast or getattr(address, "scope_id", None):
        raise ValueError("Specify one IPv4 or IPv6 bind address without a scope ID.")
    port = args.port if args.port is not None else integer_option(os.environ, "SHELFSPACE_PORT", 8766, 1, 65535)
    if not 1 <= port <= 65535:
        raise ValueError("The listening port must be from 1 to 65535.")
    return address, port


def read_password(path):
    if path:
        with path.open("rb") as file:
            raw = file.read(1025)
        if len(raw) > 1024:
            raise ValueError("The provisioning password file is too large.")
        password = raw.decode("utf-8").rstrip("\r\n")
    else:
        if not sys.stdin.isatty():
            raise ValueError("Use an interactive terminal or a protected password file to provision the owner.")
        password = getpass.getpass("Choose an owner password: ")
        if password != getpass.getpass("Confirm the owner password: "):
            raise ValueError("The passwords do not match.")
    if not valid_password(password) or "\n" in password or "\r" in password:
        raise ValueError("Use an owner password of 15 to 128 characters on one line.")
    return password


def provision(root, args):
    security = root / SECURITY_DB
    if args.command == "init":
        if security.exists() or security.is_symlink():
            raise ValueError("This profile already has an owner store. Use reset-password for account recovery.")
        password = read_password(args.password_file)
        # Explicit offline initialisation is the only production command that can create a collection.
        app = create_app({"DATA_DIR": root, "PROFILE_LOCK_HELD": True}, edition=Edition.SERVER)
        with app.app_context():
            db.engine.dispose()
        OwnerStore.initialise(security, password)
        print("Shelfspace profile and owner are ready. Start the production service.")
    else:
        require_existing_profile(root)
        store = OwnerStore(security)
        store.signing_key()
        store.reset_password(read_password(args.password_file))
        print("Owner password reset. All previous sessions have been revoked.")


def probe(policy, address, port):
    host = str(address)
    if address.is_unspecified:
        host = "::1" if address.version == 6 else "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    request = Request(f"http://{host}:{port}/health", headers={"Host": policy.authority})
    with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
        return json.load(response).get("status") == "ok"


def serve(app, policy, address, port):
    connections = {}
    server = create_server(app, map=connections, host=str(address), port=port, **policy.waitress_options())
    stopping = False

    def stop(_signum, _frame):
        nonlocal stopping
        stopping = True
        app.extensions["production_stopping"] = True

    handlers = {kind: signal.signal(kind, stop) for kind in (signal.SIGINT, signal.SIGTERM)}
    try:
        app.extensions["updates"].schedule()
        print(f"Shelfspace SE ready at {policy.public_origin}", flush=True)
        while not stopping:
            wasyncore.loop(map=connections, timeout=.5, count=1)

        # Keep servicing network writes while Waitress drains accepted work.
        finished = Event()

        def drain():
            try:
                server.task_dispatcher.shutdown(timeout=85)
            finally:
                finished.set()

        # create_server returns a single listener for the literal IP configured above.
        server.accepting = False
        Thread(target=drain, daemon=True).start()
        deadline = time.monotonic() + 90
        while not finished.is_set() and time.monotonic() < deadline:
            wasyncore.loop(map=connections, timeout=.25, count=1)
        for _ in range(4):
            wasyncore.loop(map=connections, timeout=.1, count=1)
    finally:
        app.extensions["updates"].stopped.set()
        for kind, previous in handlers.items():
            signal.signal(kind, previous)
        wasyncore.close_all(connections, ignore_all=True)
        with app.app_context():
            db.engine.dispose()


def main(argv):
    args = parse_production_args(argv)
    try:
        if args.command == "healthcheck":
            policy = ServerPolicy.from_env()
            address, port = address_for(args)
            return 0 if probe(policy, address, port) else 1
        # New profile files, temporary uploads, and local recovery archives are owner-only.
        os.umask(0o077)
        root = profile_path()
        with instance_lock(root / "instance.lock") as acquired:
            if not acquired:
                raise RuntimeError("Another Shelfspace process owns this profile. Stop it before continuing.")
            if args.command != "serve":
                provision(root, args)
                return 0
            policy = ServerPolicy.from_env()
            address, port = address_for(args)
            install_logging(policy.log_level)
            require_existing_profile(root)
            app = create_app({"DATA_DIR": root, "PROFILE_LOCK_HELD": True, "SERVER_POLICY": policy},
                             edition=Edition.SERVER)
            tempfile.tempdir = str(root / "temporary")
            serve(app, policy, address, port)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, SQLAlchemyError) as error:
        if args.command == "healthcheck":
            return 1
        if isinstance(error, (sqlite3.Error, SQLAlchemyError)):
            message = "Could not open or migrate a profile database. Check storage permissions and recovery data."
        elif isinstance(error, OSError):
            message = "Could not access profile storage or bind the listening socket. Check the mount, permissions and port."
        else:
            message = str(error)
        print(f"Shelfspace SE: {message}", file=sys.stderr)
        return 1
    return 0
