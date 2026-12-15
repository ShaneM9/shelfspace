"""Unprivileged side of the optional Unix socket protocol."""

import json
import socket

from .update_catalog import UpdateError

SOCKET_NAME = "updater.sock"
MAINTENANCE = "maintenance"
MAX_MESSAGE = 2048
MAX_STATUS = 32 * 1024


def call(directory, operation, **fields):
    if directory is None or not hasattr(socket, "AF_UNIX"):
        raise UpdateError("The host updater is unavailable. Use the manual deployment guide.")
    request = json.dumps({"operation": operation, **fields}).encode() + b"\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(2)
            connection.connect(str(directory / SOCKET_NAME))
            connection.sendall(request)
            with connection.makefile("rb") as reader:
                line = reader.readline(MAX_STATUS + 1)
        if not line.endswith(b"\n") or len(line) > MAX_STATUS:
            raise ValueError
        answer = json.loads(line)
        if not isinstance(answer, dict):
            raise ValueError
        if answer.get("error"):
            raise UpdateError(answer["error"])
        return answer
    except (OSError, ValueError):
        raise UpdateError("The host updater is unavailable. Use the manual deployment guide.") from None
