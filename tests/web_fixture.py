"""Real HTTP/WebSocket peers and a disposable gateway for desktop/harness/web.mjs."""
import json
import signal
import tempfile
import threading
from pathlib import Path

from vision.web import create_app
from web_fakes import peer, running

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
signal.signal(signal.SIGINT, lambda *_: stop.set())

with tempfile.TemporaryDirectory(prefix="vision-web-fixture-") as folder:
    with running(peer("First", "first-key")) as first, running(peer("Second", "second-key")) as second:
        app = create_app(key="browser-test-access-key", state=Path(folder) / "web.json")
        with running(app) as gateway:
            print(json.dumps({"url": gateway, "key": "browser-test-access-key", "first": first, "second": second}), flush=True)
            stop.wait()
