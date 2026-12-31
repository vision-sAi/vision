"""Scouts' triggers in `vision serve`: Triggers, the Hub's side of events.py. It feeds events in (the checks the watch clock
runs, GitHub, webhook calls), starts the one look that may run at a time, puts its report in the scout's chat and on the
phones, and hands an event to the scout as work when the user says so.

A trigger rests while its scout is paused, retired or on call, and for a minute after Vision starts or the computer wakes:
before the network is up, everything looks down.
"""
from __future__ import annotations

import asyncio
import copy
import time
from collections import deque

from vision import events

GRACE_S = 60          # after a start or a wake
LOW_USAGE = 10        # percent left of the look's subscription: below it the user gets the plain facts
CALLS_A_MINUTE = 60   # webhook calls taken for one trigger
GATHER_CHARS = 20_000
WORK_SETTLES_S = 15  # a turn just asked for may not have begun
WORK_WAITS_S = 3600   # work that starts by itself waits this long for a busy scout


class Triggers:
    def __init__(self, hub):
        self.hub = hub
        self.awake_from = time.time() + GRACE_S
        self.running = ""                       # the record id of the look under way
        self._again: deque[tuple[str, str]] = deque()  # (project, record): looks a restart cut off
        self._calls: dict[str, deque] = {}

    # -- which scouts wake
    @staticmethod
    def why_asleep(project: dict | None) -> str:
        """Why a scout's triggers rest, "" when they don't."""
        from vision.projects import clean_settings

        if project is None or project.get("status") == "archived":
            return "its scout is retired"
        if project.get("status") == "paused":
            return "its scout is paused"
        return "its scout is on call" if clean_settings({}, project.get("settings"))["leash"] == "on_call" else ""

    def held(self, t: dict) -> bool:
        return time.time() < self.awake_from or bool(self.why_asleep(self.hub.projects.get(t["project"])))

    def woke(self) -> None:
        self.awake_from = time.time() + GRACE_S

    def project_saved(self, project: dict, before: dict | None) -> None:
        """A scout was paused (what its triggers held is dropped) or carries on (they look from now)."""
        was, now = bool(before and self.why_asleep(before)), bool(self.why_asleep(project))
        if before is None or was == now:
            return
        for t in self.hub.watches.triggers(project["id"]):
            self.hub.watches.change(t["id"], self._drop if now else events.rebaseline)
        if not now:
            self._say_dropped(project)

    @staticmethod
    def _drop(t: dict) -> None:
        t["dropped"] = int(t.get("dropped") or 0) + int(t.get("pending_count") or 0)
        t.update(pending=[], pending_count=0)

    def _say_dropped(self, project: dict, only: str = "") -> None:
        """What came while it was paused, in one line, once: nothing looks into it."""
        said = []
        for t in self.hub.watches.triggers(project["id"]):
            if t.get("dropped") and only in ("", t["id"]) and t.get("enabled"):
                said.append(f"{t['title']}: {t['dropped']} came while paused")
                self.hub.watches.change(t["id"], lambda w: w.update(dropped=0))
        if said:
            self._line(project["id"], ". ".join(said) + ".")

    # -- the list
    def view(self, t: dict) -> dict:
        return events.view(t, self.why_asleep(self.hub.projects.get(t["project"])))

    def list(self, pid: str) -> list[dict]:
        return [self.view(t) for t in self.hub.watches.triggers(pid)]

    def get(self, pid: str, tid: str) -> dict | None:
        """One of the scout's triggers, by its id or the start of it."""
        found = [t for t in self.hub.watches.triggers(pid) if tid and t["id"].startswith(tid)]
        return found[0] if len(found) == 1 else None

    def _repo(self, project: dict, body: dict) -> dict:
        from vision.pulls import repo_of

        if str(body.get("on") or "") != "github" or body.get("repo"):
            return body
        try:
            return {**body, "repo": repo_of((project.get("workdirs") or [""])[0] or ".") if project.get("workdirs") else ""}
        except OSError:
            return body

    def add(self, project: dict, body: dict) -> dict:
        """A new trigger as the apps see it, with a webhook's `secret` this once. Blocks (git). Raises ValueError."""
        if len(self.hub.watches.triggers(project["id"])) >= events.MAX_TRIGGERS:
            raise ValueError(f"a scout has at most {events.MAX_TRIGGERS} triggers: remove one first")
        t = events.clean(self._repo(project, body), project["id"])
        secret = events.new_secret(t) if t["on"] == "webhook" else ""
        self.hub.watches.put(t)
        self.hub.log(f"project {project['id']}: trigger {t['id']} set ({t['on']})")
        return {**self.view(t), **({"secret": secret} if secret else {})}

    def edit(self, project: dict, tid: str, body: dict) -> dict:
        """Change a trigger, pause it (`enabled` false) or let it carry on. Raises ValueError."""
        old = self.hub.watches.change(tid, copy.deepcopy)
        if old is None:
            raise ValueError("no such trigger")
        fields = {k: v for k, v in body.items() if k not in ("enabled", "id", "project")}
        made = events.clean(self._repo(project, fields) if "repo" in fields else fields, project["id"], old) if fields else None
        on = bool(body["enabled"]) if "enabled" in body else bool(old.get("enabled"))

        def apply(t: dict) -> None:
            if made is not None:
                for gone in ("cmd", "url"):
                    if gone not in made:
                        t.pop(gone, None)
                # What it saw since `old` was read stays, unless the edit starts it afresh.
                t.update({k: v for k, v in made.items() if k not in old or v != old[k]})
            if on and not t.get("enabled"):
                t["enabled"] = True
                events.rebaseline(t)
            elif not on and t.get("enabled"):
                t["enabled"] = False
                self._drop(t)
        self.hub.watches.change(tid, apply)
        if on and not old.get("enabled"):
            self._say_dropped(project, only=tid)
        t = self.get(project["id"], tid)
        if t is None:
            raise ValueError("no such trigger")
        return self.view(t)

    def remove(self, tid: str) -> bool:
        self._calls.pop(tid, None)
        return self.hub.watches.delete(tid)

    def forget(self, pid: str) -> None:
        """A scout was deleted for good."""
        for t in self.hub.watches.triggers(pid):
            self.remove(t["id"])

    def rotate(self, tid: str) -> str:
        """A new webhook secret; the old one stops at once. Raises ValueError."""
        def turn(t: dict) -> str:
            return events.new_secret(t) if t["on"] == "webhook" else ""
        secret = self.hub.watches.change(tid, turn)
        if not secret:
            raise ValueError("only a webhook has a secret")
        return str(secret)

    # -- the daily limits
    def _folder(self, pid: str):
        return self.hub.projects.root / pid

    def limits(self) -> tuple[int, int]:
        brain = self.hub.cfg.brain
        return int(getattr(brain, "events_per_day", 10)), int(getattr(brain, "events_per_day_all", 25))

    def summary(self, pid: str) -> dict:
        """A scout's events as its view carries them: looks spent today of how many, events waiting, a look under way, and
        cards that need a look from the user."""
        recs = events.records(self._folder(pid))
        waiting = sum(len(t.get("pending") or []) for t in self.hub.watches.triggers(pid))
        return {"today": events.looks(recs, time.time()), "limit": self.limits()[0], "waiting": waiting,
                "running": bool(self.running) and any(r["id"] == self.running for r in recs), "needs": sum(events.open_card(r) for r in recs)}

    def _room(self, pid: str, now: float) -> str:
        """"" when a look may be had now, "off" when they are switched off, "scout" or "all": whose day is full."""
        one, everyone = self.limits()
        if one <= 0 or everyone <= 0:
            return "off"
        if events.looks(events.records(self._folder(pid)), now) >= one:
            return "scout"
        total = sum(events.looks(events.records(self._folder(p["id"])), now) for p in self.hub.projects.list(include_archived=True))
        return "all" if total >= everyone else ""

    # -- events in
    async def check(self, watch: dict) -> None:
        """One due check of a trigger (from the watch clock), off the loop, and what it brought."""
        loop = asyncio.get_running_loop()
        tid = watch["id"]
        try:
            found = await loop.run_in_executor(None, self._github if watch["on"] == "github" else self._check, watch)
        except Exception as e:  # noqa: BLE001
            found = []
            self.hub.log(f"trigger {tid}: the check broke: {type(e).__name__}: {e}")
        finally:
            self.hub.watches.checked(tid)
        t = self.hub.watches.get(tid)
        if t is None or not t.get("enabled") or self.held(t):
            return  # removed or paused while it ran
        for ev in found:
            self.feed(t["project"], tid, ev)
        if t.get("errors") == 3 and watch.get("errors") != 3:
            self._line(t["project"], f"{t['title']}: the check has failed 3 times in a row ({events.plain(t.get('last_error'), 160)})", push=True)
        self._changed(t["project"])

    @staticmethod
    def _same(a: dict, b: dict) -> bool:
        return all(a.get(k) == b.get(k) for k in ("enabled", "cmd", "url", "when", "pattern", "repo", "branch", "label", "from"))

    def _check(self, watch: dict) -> list[dict]:
        from vision import watchers

        ok, text, error = watchers.check(watch)
        now = time.time()

        def judge(t: dict) -> dict | None:
            if not self._same(t, watch):
                return None  # edited meanwhile: this was an answer to another question
            told = watchers.judge(t, ok, text, error, now)
            return None if error else events.from_check(t, told, now)
        ev = self.hub.watches.change(watch["id"], judge)
        return [ev] if ev else []

    def _github(self, watch: dict) -> list[dict]:
        from vision import ghevents
        from vision.pulls import Refused

        project = self.hub.projects.get(watch["project"]) or {}
        now, found, change, error = time.time(), [], {}, ""
        try:
            found, change = ghevents.check(watch, ghevents.token((project.get("workdirs") or ["."])[0]), now)
        except (Refused, OSError) as e:
            error = str(e)

        def keep(t: dict) -> bool:
            if not self._same(t, watch):
                return False
            t["last_check"], t["last_error"], t["errors"] = now, error, int(t.get("errors") or 0) + 1 if error else 0
            t.update(change)
            return True
        return found if self.hub.watches.change(watch["id"], keep) else []

    def feed(self, pid: str, tid: str, ev: dict) -> None:
        """Take an event in: repeats and recoveries end here, the rest wait for tick."""
        got = self.hub.watches.change(tid, lambda t: events.accept(t, ev, time.time()))
        if not got:
            return
        what, cards = got
        if what:
            self.hub.log(f"trigger {tid}: {what}")
        for rid, change in cards:
            self._card(pid, rid, **change)

    def call(self, tid: str) -> dict | None:
        return next((t for t in self.hub.watches.triggers() if t["id"] == tid), None)

    def too_many(self, tid: str) -> bool:
        calls, now = self._calls.setdefault(tid, deque()), time.monotonic()
        while calls and now - calls[0] > 60:
            calls.popleft()
        if len(calls) >= CALLS_A_MINUTE:
            return True
        calls.append(now)
        return False

    def called(self, t: dict, raw: bytes, content_type: str) -> None:
        """A webhook call with the right secret."""
        if not t.get("enabled") or self.why_asleep(self.hub.projects.get(t["project"])):
            self.hub.watches.change(t["id"], lambda w: w.update(dropped=int(w.get("dropped") or 0) + 1))
            return
        ev = events.from_call(t, events.read_body(raw, content_type), time.time())
        if ev:
            self.feed(t["project"], t["id"], ev)
            self._changed(t["project"])

    # -- looks
    def restore(self) -> None:
        """At start: a look the last stop cut off runs once more, then the plain facts do."""
        for project in self.hub.projects.list(include_archived=True):
            for rec in events.records(self._folder(project["id"])):
                if rec.get("state") != "looking":
                    continue
                if (t := self.hub.watches.get(rec["trigger"])) and t.get("last_card") != rec["id"] and not rec.get("test"):
                    self.hub.watches.change(t["id"], lambda w, rec=rec: events.take(w, rec["id"], time.time()))  # it stopped between the two writes
                self._again.append((project["id"], rec["id"]))

    def tick(self) -> None:
        """Every few seconds: start the next look, when none runs."""
        now = time.time()
        if now >= self.awake_from:
            self._end_work(now)
        if self.running or now < self.awake_from or self.hub.restarting or getattr(self.hub, "restart_wanted", ""):
            return
        while self._again:
            pid, rid = self._again.popleft()
            project, rec = self.hub.projects.get(pid), next((r for r in events.records(self._folder(pid)) if r["id"] == rid), None)
            if project is None or rec is None:
                continue
            t = self.hub.watches.get(rec["trigger"])
            if t is None or len(rec["slots"]) > 1 or self._room(pid, now):
                self._start(project, t or {}, rec, why="Vision stopped during the look")
            else:
                self._start(project, t, events.keep(self._folder(pid), {**rec, "slots": [*rec["slots"], now]}))
            return
        for t in sorted(self.hub.watches.triggers(), key=lambda t: float(t.get("first_pending") or 0)):
            if not t.get("enabled") or not events.ready(t, now) or self.held(t):
                continue
            project = self.hub.projects.get(t["project"])
            room = self._room(t["project"], now)
            if room in ("scout", "all"):
                self._full(t, room, now)
                continue
            why = "looks are switched off" if room == "off" else self._low_usage(t["project"], now)
            rec = {**events.new_record(t, now), "slots": [] if why else [now]}
            events.keep(self._folder(t["project"]), rec)  # first: from here on it's spent, whatever happens next
            before = float(t.get("looked_at") or 0)
            self.hub.watches.change(t["id"], lambda w, rec=rec: events.take(w, rec["id"], now))
            self._start(project, t, rec, why=why, before=before)
            return
        self._start_waiting_work(now)

    def _start(self, project: dict, t: dict, rec: dict, why: str = "", before: float = 0.0) -> None:
        self.running = rec["id"]
        asyncio.ensure_future(self._look(project, t, rec, why, before))

    def _model(self, pid: str):
        base = self.hub.thread_base(pid)
        settings = (self.hub.projects.get(pid) or {}).get("settings") or {}
        return base, settings.get("thread_model") or base.model

    def _low_usage(self, pid: str, now: float) -> str:
        from vision.failover import provider_quota
        from vision.models import provider_for

        q = provider_quota(provider_for(self._model(pid)[1]))
        try:
            fresh = float((q or {}).get("resets_at") or 0)
        except (TypeError, ValueError):
            fresh = 0.0
        low = bool(q) and q["left"] < LOW_USAGE and (not fresh or fresh > now)
        return "no look: your subscription is nearly used up" if low else ""

    def _full(self, t: dict, room: str, now: float) -> None:
        """The day's looks are spent: said once a day (for the scout, or for all of them); what comes waits as one group."""
        told = max((float(x.get("limit_told") or 0) for x in self.hub.watches.triggers(t["project"] if room == "scout" else "")
                    if room == "scout" or x.get("limit_for") == "all"), default=0.0)
        if now - told < events.DAY:
            return
        self.hub.watches.change(t["id"], lambda w: w.update(limit_told=now, limit_for=room))
        whose = "This scout has" if room == "scout" else "Your scouts have"
        self._line(t["project"], f"{whose} used today's looks ({self.limits()[room == 'all']}). What comes in waits for the next one.", push=True)

    async def _look(self, project: dict, t: dict, rec: dict, why: str, before: float) -> None:
        pid = project["id"]
        report = None
        try:
            self._changed(pid)
            if not why:
                self.hub.log(f"project {pid}: looking into {rec['id']} ({rec['count']} event{'s' * (rec['count'] != 1)})")
                try:
                    report = await asyncio.get_running_loop().run_in_executor(None, self._run, project, t, rec, before)
                except Exception as e:  # noqa: BLE001  look.NoLook, or anything else: the facts still go out
                    why = str(e) or type(e).__name__
                    self.hub.log(f"project {pid}: no report on {rec['id']}: {why}")
            if self.hub.projects.get(pid) is None:
                return  # deleted meanwhile
            now_is = next((r for r in events.records(self._folder(pid)) if r["id"] == rec["id"]), rec)  # it may have recovered during the look
            rec = events.keep(self._folder(pid), events.finish(now_is, report, why))
        except Exception as e:  # noqa: BLE001
            self.hub.log(f"project {pid}: the look {rec['id']} broke: {type(e).__name__}: {e}")
            return
        finally:
            self.running = ""
        try:
            await self._show(pid, t, rec)
        except Exception as e:  # noqa: BLE001
            self.hub.log(f"project {pid}: couldn't show {rec['id']}: {type(e).__name__}: {e}")
        self._changed(pid)

    def _run(self, project: dict, t: dict, rec: dict, before: float) -> dict:
        from vision import ghevents, look, watchers

        gathered = []
        for command in t.get("gather") or []:  # the user's own commands, word for word: nothing from the event goes in
            _, out, error = watchers.check({"cmd": command, "when": "ok"})
            gathered.append({"command": command, "output": (out or error)[-GATHER_CHARS:]})
        folder = (project.get("workdirs") or [""])[0]
        extra = ghevents.details(t, rec, ghevents.token(folder or ".")) if t["on"] == "github" and not rec.get("test") else []
        start = min(before, rec["at"]) if before else rec["at"] - 3600
        asleep = sum(max(0.0, min(b, time.time()) - max(a, start, rec["at"] - 12 * 3600)) for a, b in self.hub.sleep.gaps)
        base, model = self._model(project["id"])
        return look.run(events.prompt(project, t, rec, gathered=gathered, extra=extra, asleep_s=asleep, before=before),
                        cfg=self.hub.cfg, brain=base, model=model, folder=folder)

    def test(self, project: dict, t: dict) -> dict:
        """A real look at a made-up event, now. It counts towards the day. Raises ValueError when none can be had."""
        now = time.time()
        if why := self.why_asleep(project):
            raise ValueError(why)
        if self.running:
            raise ValueError("a look is running: try again in a moment")
        if room := self._room(project["id"], now):
            raise ValueError("looks are switched off (events_per_day)" if room == "off" else "today's looks are used up")
        if why := self._low_usage(project["id"], now):
            raise ValueError(why)
        ev = events._event("test", "new", "you set off a test", {"test": f"A made-up event, to try the trigger {t['title']!r}. Nothing has happened."}, now)
        rec = {**events.new_record({**t, "pending": [ev], "pending_count": 1}, now, test=True), "slots": [now]}
        events.keep(self._folder(project["id"]), rec)
        self._start(project, t, rec)
        return events.card(rec)

    # -- the report
    async def _show(self, pid: str, t: dict, rec: dict) -> None:
        from vision.projects import row_mark

        project = self.hub.projects.get(pid)
        if project is None:
            return
        if t.get("work") and rec.get("looked") and not rec.get("test") and not rec.get("back") and (rec.get("needs_user") or rec.get("suggest") or rec.get("alarm")):
            rec = events.update(self._folder(pid), rec["id"], work="waiting") or rec
        self._push(project, rec)
        chat = await self.hub.open_project_chat(project)
        said = [r for r in await asyncio.to_thread(chat.history, 200) if r.get("role") != "note"]
        rec = events.update(self._folder(pid), rec["id"], after=row_mark(said[-1]) if said else "") or rec
        if not any((r.get("event") or {}).get("id") == rec["id"] for r in chat.history(200)):  # opening the chat may have put it back already
            made = events.row(rec)
            chat.mark(made["text"], event=made["event"])
        self._log(pid, events.words(rec))

    def _log(self, pid: str, text: str) -> None:
        """A line of the scout's activity, as an "event": check-ins are never told those (Hub.checkin_changes)."""
        from vision.projects import log_activity

        try:
            event = log_activity(self._folder(pid), "event", text)
            self.hub.post({"type": "activity", "project": pid, "event": event})
        except OSError:
            pass

    def _push(self, project: dict, rec: dict) -> None:
        notify = (project.get("settings") or {}).get("notify") or "needs_you"
        if notify == "none" or (notify != "all" and rec.get("kind") != "card") or (rec.get("test") and rec.get("kind") != "card"):
            return
        need = rec.get("needs_user") or ""
        body = need or next(iter(rec.get("found") or []), "") or rec["title"]
        self.hub.push(rec["headline"] + (" · needs you" if need else ""), body[:180], project.get("chat") or "", project=project["id"], kind="scout")

    def _line(self, pid: str, text: str, push: bool = False) -> None:
        """One of Vision's own lines in the scout's chat (a broken check, the limit)."""
        project = self.hub.projects.get(pid)
        if project is None:
            return
        self._log(pid, text)
        if chat := self.hub.project_chat(project):
            chat.mark(text)
        if push and ((project.get("settings") or {}).get("notify") or "needs_you") != "none":
            self.hub.push(project["title"], text[:180], project.get("chat") or "", project=pid, kind="scout")

    def _card(self, pid: str, rid: str, **changes) -> dict | None:
        """Change a card where it is kept, in the open chat and in the apps."""
        rec = events.update(self._folder(pid), rid, **changes) if (self._folder(pid) / events.FILE).exists() else None
        if rec is None:
            return None
        project = self.hub.projects.get(pid)
        made = events.row(rec) if rec.get("state") == "done" else None
        chat = self.hub.project_chat(project or {})
        if made and chat is not None:
            chat.remark(rid, made)
        if made:
            self.hub.post({"type": "event", "project": pid, "chat": chat.id if chat is not None else "", "event": made["event"], "text": made["text"]})
        if made and changes.get("back") and project and (project.get("settings") or {}).get("notify") == "all":
            self.hub.push(f"{rec['title']}: back to normal", rec["headline"], project.get("chat") or "", project=pid, kind="scout")
        return rec

    def _changed(self, pid: str) -> None:
        if project := self.hub.projects.get(pid):
            self.hub.post_project(project)

    # -- on to the scout
    def dismiss(self, pid: str, rid: str) -> dict | None:
        rec = self._card(pid, rid, handled="dismissed")
        self._changed(pid)
        return rec

    async def work(self, pid: str, rid: str, *, alone: bool = False) -> str:
        """The scout's turn on a card, under its leash and rules: its chat's id. `alone`: a trigger that starts work itself;
        nothing of that is merged without the user (pinned). Raises ValueError."""
        hub = self.hub
        project = hub.projects.get(pid)
        rec = next((r for r in events.records(self._folder(pid)) if r["id"] == rid and r.get("state") == "done"), None)
        if project is None or rec is None:
            raise ValueError("that event is gone")
        if why := self.why_asleep(project) if alone else "" if project.get("status") == "active" else self.why_asleep(project):
            raise ValueError(why)
        if pid in hub._starting_scouts or hub.scout_running(project):
            raise ValueError("it's already working")
        hub._starting_scouts.add(pid)
        try:
            chat = await hub.open_project_chat(project)
            if hub.scout_running(project):
                raise ValueError("it's already working")
            t = hub.watches.get(rec["trigger"]) or {}
            self._card(pid, rid, handled="working", work="alone" if alone else "asked", work_at=time.time())
            chat._apply_rules()  # merging is the user's from here on, when it starts alone
            if alone:
                chat.auto_steps += 1
            hub.log(f"project {pid}: working on event {rid}{' on its own' if alone else ''}")
            chat.queue(events.work_message(rec, t.get("ask") or "", alone=alone), speak=False, voice=False)
        finally:
            hub._starting_scouts.discard(pid)
        self._changed(pid)
        return chat.id

    def _end_work(self, now: float) -> None:
        """A card says the scout is on it only while it is: once nothing of it runs any more, that is over."""
        for project in self.hub.projects.list():
            for rec in events.records(self._folder(project["id"])):
                if rec.get("handled") == "working" and now - float(rec.get("work_at") or 0) > WORK_SETTLES_S and not self.hub.scout_running(project):
                    self._card(project["id"], rec["id"], handled="worked")

    def _start_waiting_work(self, now: float) -> None:
        for project in self.hub.projects.list():
            for rec in events.records(self._folder(project["id"])):
                if rec.get("work") != "waiting":
                    continue
                t = self.hub.watches.get(rec["trigger"])
                over = rec.get("handled") or rec.get("back") or now - float(rec.get("ended") or 0) > WORK_WAITS_S
                if over or not t or not t.get("work") or not t.get("enabled") or self.why_asleep(project):
                    events.update(self._folder(project["id"]), rec["id"], work="")
                elif not self.hub.scout_running(project) and project["id"] not in self.hub._starting_scouts:
                    asyncio.ensure_future(self._work_alone(project["id"], rec["id"]))
                    return

    async def _work_alone(self, pid: str, rid: str) -> None:
        try:
            await self.work(pid, rid, alone=True)
        except Exception as e:  # noqa: BLE001  busy after all: the next tick tries again
            self.hub.log(f"project {pid}: couldn't start on event {rid}: {e}")

    def pinned(self, pid: str) -> bool:
        """Work an event started by itself is under way or unreviewed: nothing merges without the user."""
        return any(r.get("work") == "alone" for r in events.records(self._folder(pid)))

    def user_spoke(self, pid: str) -> bool:
        """The user is there again. Once no thread from that work is still open, their scout's usual rules hold: a word in the
        chat isn't a yes to merging what's left. True when that changed something."""
        pt = self.hub.threads.get(pid)
        open_since = [float(t.get("created") or 0) for t in pt.list() if t.get("state") != "resolved"] if pt is not None else []
        mine = [r["id"] for r in events.records(self._folder(pid)) if r.get("work") == "alone" and
                not any(at >= float(r.get("work_at") or 0) for at in open_since)]
        for rid in mine:
            events.update(self._folder(pid), rid, work="seen")
        return bool(mine)

    def may_land(self, pid: str) -> bool:
        """Whether the scout itself may merge now: not on its own while pinned. With the user in the chat, the rule asks them."""
        chat = self.hub.project_chat(self.hub.projects.get(pid) or {})
        return not self.pinned(pid) or (chat is not None and chat.busy and not chat.brain.unattended)

    def ruled(self, project: dict | None) -> dict | None:
        """The project with the rules that hold now: its own, but for merging while it is pinned."""
        from vision.projects import effective_rules

        if not project or effective_rules(project)["land"] != "does" or not self.pinned(project["id"]):
            return project
        settings = project.get("settings") or {}
        return {**project, "settings": {**settings, "rules": {**(settings.get("rules") or {}), "land": "asks"}}}
