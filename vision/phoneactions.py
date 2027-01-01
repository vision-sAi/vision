"""Things the computer asks the phone app to do (`vision phone …`): play music, set a timer or an alarm, open an
app, a website or a Shortcut. The app has the code for them already (PhoneActions.swift, what Apple's model on the
phone uses); this gets a request to the right phone and its answer back.

A phone says what it can do after `hello` ({type: "phone_can", can: [action…]}; an app sends it only to a server whose
hello has `phone_actions`). One request is a `phone_action {id, action, args}` frame to that phone alone, and the
answer comes over HTTP (POST /phone/result), since opening another app puts Vision in the background, which closes its
socket. Only an app with a live socket can be asked: iOS stops the rest.
"""
from __future__ import annotations

import asyncio
import secrets

ACTIONS = ("play", "music", "timer", "alarm", "open", "shortcut")
ANSWER_S = 25  # under the 30 seconds `vision phone` waits for the server


class PhoneUnavailable(Exception):
    """No phone can do it now; the message is for the model to pass on."""


class PhoneActions:
    def __init__(self):
        self._can: dict = {}  # phone socket → the actions it said it can do, the last one heard from at the end
        self._talking: dict[str, object] = {}  # chat id → the phone that last wrote in it
        self._waiting: dict[str, asyncio.Future] = {}

    def ready(self, ws, can) -> None:
        self._can.pop(ws, None)
        self._can[ws] = {str(a) for a in can} if isinstance(can, list) else set()

    def phones(self) -> list[tuple[object, set[str]]]:
        """Those that are connected and what each can do, the last one heard from at the end."""
        return list(self._can.items())

    def talked(self, ws, chat: str) -> None:
        """`ws` sent chat `chat` a message: what that chat asks for is done there."""
        if ws in self._can:
            self._can[ws] = self._can.pop(ws)
            self._talking[chat] = ws

    def left(self, ws) -> None:
        self._can.pop(ws, None)
        self._talking = {c: w for c, w in self._talking.items() if w is not ws}

    def pick(self, action: str, chat: str = ""):
        """The phone the chat is being held on, else the one heard from last."""
        if not self._can:
            raise PhoneUnavailable("No phone has Vision open, so nothing can be done on it. Vision has to be on screen there (or on a call).")
        order = [self._talking.get(chat), *reversed(self._can)]
        ws = next((w for w in order if w is not None and action in self._can.get(w, ())), None)
        if ws is None:
            raise PhoneUnavailable("The Vision app on the phone can't do that yet: it needs updating.")
        return ws

    async def ask(self, action: str, args: dict, chat: str = "", timeout: float = ANSWER_S) -> str:
        """What the phone said it did. Raises PhoneUnavailable when it couldn't, with why."""
        ws = self.pick(action, chat)
        rid = secrets.token_hex(8)
        answer = self._waiting[rid] = asyncio.get_running_loop().create_future()
        try:
            try:
                await ws.send_json({"type": "phone_action", "id": rid, "action": action, "args": args})
            except Exception:  # noqa: BLE001  (the socket went as we wrote)
                self.left(ws)
                raise PhoneUnavailable("The phone dropped off before it could be asked.") from None
            ok, text = await asyncio.wait_for(answer, timeout)
        except asyncio.TimeoutError:
            raise PhoneUnavailable("The phone didn't answer, so it may or may not have happened. It may be waiting on a permission prompt, or locked.") from None
        finally:
            self._waiting.pop(rid, None)
        if not ok:
            raise PhoneUnavailable(text or "The phone couldn't do it.")
        return text or "Done."

    def answered(self, rid: str, ok: bool, text: str) -> bool:
        waiting = self._waiting.get(rid)
        if waiting is None or waiting.done():
            return False
        waiting.set_result((ok, text))
        return True
