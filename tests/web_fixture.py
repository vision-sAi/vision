"""Real HTTP/WebSocket peers and a disposable gateway for desktop/harness/web.mjs."""
import json
import signal
import tempfile
import threading
from pathlib import Path

from vision.web import Gateway, create_app, mount
from web_fakes import peer, running

stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
signal.signal(signal.SIGINT, lambda *_: stop.set())

with tempfile.TemporaryDirectory(prefix="vision-web-fixture-") as folder:
    with running(peer("First", "first-key")) as first, running(peer("Second", "second-key")) as second:
        app = create_app(key="browser-test-access-key", state=Path(folder) / "web.json")
        # And a computer with the website in its own Vision, as `vision serve` has it.
        own = peer("Attic", "attic-key")
        mount(own, Gateway(lambda: "attic-key", state=Path(folder) / "own.json", local=True, name="Attic"))
        own.router.routes.sort(key=lambda route: route.path == "/{path:path}")  # the fake's catch-all after the website's pages
        with running(app) as gateway, running(own) as attic:
            print(json.dumps({"url": gateway, "key": "browser-test-access-key", "first": first, "second": second, "own": attic}), flush=True)
            stop.wait()
