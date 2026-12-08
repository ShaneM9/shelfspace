import json
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from contextlib import contextmanager
from urllib.request import ProxyHandler, build_opener

from waitress import create_server

from shelfspace import create_app
from shelfspace.config import data_directory


@contextmanager
def instance_lock(path):
    with path.open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def open_when_ready(state, browser):
    opener = build_opener(ProxyHandler({}))
    for _ in range(100):
        try:
            info = json.loads(state.read_text())
            port = int(info["port"])
            url = f"http://127.0.0.1:{port}"
            with opener.open(f"{url}/health", timeout=.4) as response:
                if json.load(response).get("instance") == info["instance"]:
                    if browser:
                        webbrowser.open(url)
                    return True
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.15)
    return False


def main():
    data = data_directory()
    data.mkdir(parents=True, exist_ok=True)
    state = data / "running.json"
    browser = "--no-browser" not in sys.argv
    with instance_lock(data / "instance.lock") as acquired:
        if not acquired:
            if not open_when_ready(state, browser):
                raise RuntimeError("The existing Shelfspace instance did not become ready.")
            return
        state.unlink(missing_ok=True)
        instance = secrets.token_urlsafe(18)
        app = create_app({"INSTANCE": instance})
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                listener.bind(("127.0.0.1", 8765))
            except OSError:
                listener.bind(("127.0.0.1", 0))
            server = create_server(app, sockets=[listener], threads=6,
                                   max_request_body_size=1024 ** 3, expose_tracebacks=False)
            run_server(app, server, state, instance, browser)


def run_server(app, server, state, instance, browser):
    closing = threading.Lock()

    def shutdown():
        if not closing.acquire(blocking=False):
            return

        def drain():
            time.sleep(.35)
            server.task_dispatcher.shutdown()
            server.close()
        threading.Thread(target=drain, daemon=False).start()

    app.config["SHUTDOWN"] = shutdown
    state.write_text(json.dumps({"port": int(server.effective_port), "instance": instance}))
    if browser:
        threading.Thread(target=open_when_ready, args=(state, True), daemon=True).start()
    try:
        server.run()
    finally:
        state.unlink(missing_ok=True)
        server.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if os.name != "nt" or "--no-browser" in sys.argv:
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(exc), "Shelfspace startup", 0x10)
