"""Import this in any test that can reach push: it keeps the suite off the real phones. With a relay or a key in
the config push is ready, so a Hub in a test would otherwise read the real push_devices.json and
live_activity.json and send through the live relay. The projects store moves too: a Hub loads every real project,
and a live app (create_app) restarts their working threads on the test's stub brain, which then fail and are
marked so in the user's own projects folder. Set for the whole process on first import, and not
with `patch`: any test's `patch.stopall()` would lift that for every test after it;
test_push.py takes the real `send` back from REAL_SEND."""
import os
import tempfile
from pathlib import Path

from vision import conductor, config, crew, liveactivity, projects, push, titles, usageorder

REAL_SEND = push.send
_DIR = tempfile.TemporaryDirectory(prefix="vision-nopush-")

push.DEVICES = Path(_DIR.name) / "push_devices.json"
push.HELD = Path(_DIR.name) / "push_held.json"
push.send = lambda *a, **kw: []
titles.ask = lambda *a, **kw: None  # …and off the real models: no chat here is named by one
liveactivity.TOKENS = Path(_DIR.name) / "live_activity.json"
config.MACHINE_ID_FILE = Path(_DIR.name) / "machine_id"  # hello and push name one
projects.STORE_DIR = Path(_DIR.name) / "projects"  # …and off the real projects and threads
projects.NEW_SCOUTS = True  # no new scout is made any more, but what the ones left do is still tested
usageorder.STORE = Path(_DIR.name) / "usage_order.json"  # …and off the user's own order of plans
crew.CREW_DIR = Path(_DIR.name) / "chat-agents"  # …and off the real chats' agents
conductor.FOLDER = Path(_DIR.name) / "conductor"  # …and off the real Conductor's notebook
os.environ.pop("VISION_CHAT", None)  # …and off the chat whose shell the suite runs in: `vision agent "do it"` started a real one there
