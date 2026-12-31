from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vision import chatsearch, server


class SearchIntegrationTests(unittest.TestCase):
    def setUp(self):
        chatsearch.saved_rows.cache_clear()

    def test_saved_sessions_all_providers_dedup_and_cache(self):
        open_chat = SimpleNamespace(id="open", provider="codex", session_id="same", title="Open",
                                    project="", updated=20, history=lambda n: [{"role": "user", "text": "fresh needle"}])
        hub = SimpleNamespace(chats={"open": open_chat})
        infos = [SimpleNamespace(provider=p, id=i, title=i, last_active=t) for p, i, t in
                 [("codex", "same", 19), ("claude", "old", 10), ("grok", "g", 9), ("local", "l", 8)]]
        def history(provider, sid, limit=0):
            return [{"role": "user", "text": "needle " + sid}]
        with patch("vision.sessions.list_all_sessions", return_value=infos), \
             patch("vision.sessions.session_history", side_effect=history) as read, \
             patch("vision.turnjournal.session_titles", return_value={}):
            hits = server.Hub.search(hub, "needle")
            self.assertEqual([(h["chat"], h["session_id"]) for h in hits],
                             [("open", ""), ("", "old"), ("", "g"), ("", "l")])
            server.Hub.search(hub, "needle")
            self.assertEqual(read.call_count, 5)  # saved once each, open twice

    def test_model_filter_includes_open_and_saved_before_limit(self):
        chat = SimpleNamespace(id="open", provider="codex", session_id="current", model_id="model-a",
                               title="Open", project="", updated=3,
                               history=lambda n: [{"role": "user", "text": "needle"}])
        infos = [SimpleNamespace(provider="codex", id="saved-a", title="A", last_active=2),
                 SimpleNamespace(provider="claude", id="saved-b", title="B", last_active=1)]
        with patch("vision.sessions.list_all_sessions", return_value=infos), \
             patch("vision.sessions.session_history", return_value=[{"role": "user", "text": "needle"}]), \
             patch("vision.turnjournal.session_titles", return_value={}), \
             patch("vision.turnjournal.session_brains", return_value={"saved-a": ("model-a", ""), "saved-b": ("model-b", "")}), \
             patch("vision.models.model_label", side_effect=lambda model: model):
            hub = SimpleNamespace(chats={"open": chat})
            a = server.Hub.search(hub, "needle", 30, "model-a")
            b = server.Hub.search(hub, "needle", 1, "model-b")
        self.assertEqual([(h["chat"], h["session_id"]) for h in a], [("open", ""), ("", "saved-a")])
        self.assertEqual([(h["session_id"], h["model"]) for h in b], [("saved-b", "model-b")])

    def test_saved_cache_expires_when_provider_metadata_does_not_change(self):
        with patch("vision.chatsearch.time.monotonic", side_effect=[30, 31, 60]), \
             patch("vision.sessions.session_history", side_effect=[[{"text": "old"}], [{"text": "new"}]]) as read:
            self.assertEqual(chatsearch.saved_rows("codex", "s", 1)[0]["text"], "old")
            self.assertEqual(chatsearch.saved_rows("codex", "s", 1)[0]["text"], "old")
            self.assertEqual(chatsearch.saved_rows("codex", "s", 1)[0]["text"], "new")
            self.assertEqual(read.call_count, 2)

    def test_title_still_searchable_when_transcript_fails(self):
        hub = SimpleNamespace(chats={})
        info = SimpleNamespace(provider="codex", id="s", title="Orchard notes", last_active=1)
        with patch("vision.sessions.list_all_sessions", return_value=[info]), \
             patch("vision.turnjournal.session_titles", return_value={}), \
             patch("vision.sessions.session_history", side_effect=OSError("unreadable")):
            hit = server.Hub.search(hub, "orchard")[0]
        self.assertEqual((hit["session_id"], hit["role"]), ("s", "title"))

    def test_open_session_search_includes_earlier_provider_rows(self):
        chat = SimpleNamespace(id="c", provider="codex", session_id="s", title="", project="", updated=1,
                               history=lambda n: [{"role": "user", "text": "new message"}])
        hub = SimpleNamespace(chats={"c": chat})
        with patch("vision.sessions.list_all_sessions", return_value=[]), patch("vision.turnjournal.session_titles", return_value={}), \
             patch("vision.sessions.session_history", return_value=[{"role": "user", "text": "old needle"}]):
            result = server.Hub.search(hub, "needle")
        self.assertEqual(result[0]["chat"], "c")
        self.assertTrue(result[0]["ref"])



class SearchFilterRouteTests(unittest.TestCase):
    def test_search_route_passes_model_and_preserves_authentication(self):
        from fastapi.testclient import TestClient
        from unittest.mock import Mock
        search = Mock(return_value=[])
        hub = SimpleNamespace(authorized=lambda token: token == "tok", search=search,
                              clients=set(), phones=set(), cfg=None, log=lambda _: None)
        client = TestClient(server.create_app(hub))
        self.assertEqual(client.get("/search", params={"q": "needle", "model": "Opus"}).status_code, 401)
        response = client.get("/search", params={"q": "needle", "model": "Opus"}, headers={"Authorization": "Bearer tok"})
        self.assertEqual(response.status_code, 200)
        search.assert_called_once_with("needle", 30, "Opus")


class ContextRouteTests(unittest.TestCase):
    def test_context_returns_older_window_and_requires_auth(self):
        from fastapi.testclient import TestClient
        rows = [{"role": "user", "text": f"message {i}"} for i in range(120)]
        chat = SimpleNamespace(provider="codex", session_id="s", history=lambda n: rows[-n:])
        hub = SimpleNamespace(authorized=lambda t: t == "tok", chat=lambda cid: chat if cid == "c" else None,
                              clients=set(), phones=set(), cfg=None, log=lambda _: None)
        client = TestClient(server.create_app(hub))
        body = {"chat": "c", "ref": chatsearch.row_ref(rows[4])}
        self.assertEqual(client.post("/search/context", json=body).status_code, 401)
        auth = {"Authorization": "Bearer tok"}
        with patch("vision.sessions.session_history", return_value=rows):
            response = client.post("/search/context", headers=auth, json=body)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["rows"][result["target"]]["text"], "message 4")
        self.assertEqual(result["start"], 0)
        with patch("vision.sessions.session_history", return_value=rows):
            self.assertEqual(client.post("/search/context", headers=auth, json={"chat": "c", "ref": "f" * 64}).status_code, 404)
        self.assertEqual(client.post("/search/context", headers=auth, json={"chat": "c", "ref": "bad"}).status_code, 400)

    def test_context_reports_original_position_for_ordering_windows(self):
        from fastapi.testclient import TestClient
        rows = [{"role": "user", "text": f"message {i}"} for i in range(120)]
        chat = SimpleNamespace(provider="codex", session_id="s", history=lambda n: rows[-n:])
        hub = SimpleNamespace(authorized=lambda t: t == "tok", chat=lambda cid: chat, clients=set(), phones=set(), cfg=None, log=lambda _: None)
        with patch("vision.sessions.session_history", return_value=rows):
            response = TestClient(server.create_app(hub)).post("/search/context", headers={"Authorization": "Bearer tok"},
                json={"chat": "c", "ref": chatsearch.row_ref(rows[70])})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["start"], response.json()["target"]), (50, 20))

    def test_reopened_saved_session_context_uses_requested_provider(self):
        from fastapi.testclient import TestClient
        from unittest.mock import AsyncMock
        row = {"role": "user", "text": "original saved message"}
        chat = SimpleNamespace(history=lambda n: [])
        hub = SimpleNamespace(authorized=lambda t: t == "tok", chat=lambda cid: chat, clients=set(), phones=set(), cfg=None, log=lambda _: None,
                              find_session=AsyncMock(return_value=SimpleNamespace(id="saved1", provider="claude")))
        with patch("vision.sessions.session_history", return_value=[row]) as read:
            response = TestClient(server.create_app(hub)).post("/search/context", headers={"Authorization": "Bearer tok"},
                json={"chat": "resumed", "session_id": "saved1", "provider": "claude", "ref": chatsearch.row_ref(row)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rows"], [row])
        read.assert_called_once_with("claude", "saved1", 0)


class FakeSearchTests(unittest.TestCase):
    def test_fake_ranks_and_opens_a_saved_fuzzy_match(self):
        from fastapi.testclient import TestClient
        from ios.fake_server import app
        client = TestClient(app)
        client.post("/_scene", json={"saved_search": [
            {"id": "fuzzy", "provider": "claude", "rows": [{"role": "user", "text": "orchrad lantern"}]},
            {"id": "exact", "provider": "codex", "rows": [{"role": "user", "text": "orchard lantern"}]},
        ]})
        hits = client.get("/search", params={"q": "orchard lantern"}).json()
        self.assertEqual([h["session_id"] for h in hits], ["exact", "fuzzy"])
        context = client.post("/search/context", json={"chat": "resumed-fuzzy", "session_id": "fuzzy",
                                                       "provider": "claude", "ref": hits[1]["ref"]}).json()
        self.assertEqual(context["rows"][context["target"]]["text"], "orchrad lantern")


from test_sessions_search import SessionStoreCase, _write, _claude
import json
import os
import time


class ProviderFixtureTests(SessionStoreCase):
    def test_search_reads_provider_files(self):
        _write(os.path.join(self.claude, "aaaa.jsonl"), _claude("aaaa", ("user", "claude shared needle")))
        sid = "01a0b5b5-c272-75f2-93f0-6d2733f9572f"
        _write(os.path.join(self.codex, f"rollout-2026-09-18T14-09-43-{sid}.jsonl"), [
            {"type": "session_meta", "payload": {"id": sid, "cwd": "/w", "originator": "codex_exec"}},
            {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "You are Vision, a personal AI assistant"}]}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "codex shared needle"}]}},
        ])
        gsid = "g-vision"
        os.makedirs(os.path.join(self.grok, gsid))
        Path(self.grok, gsid, "system_prompt.txt").write_text("You are Vision, a personal AI assistant running locally.")
        Path(self.grok, gsid, "summary.json").write_text(json.dumps({"info": {"id": gsid, "cwd": "/w"}, "generated_title": "Grok", "last_active_at": "2026-09-18T12:00:00Z"}))
        _write(os.path.join(self.grok, gsid, "chat_history.jsonl"), [{"type": "user", "content": [{"type": "text", "text": "<user_query>\ngrok shared needle\n</user_query>"}]}])
        (self.local / "loc1.json").write_text(json.dumps({"at": time.time(), "messages": [{"role": "user", "content": "local shared needle"}]}))
        chatsearch.saved_rows.cache_clear()
        hub = SimpleNamespace(chats={})
        hits = server.Hub.search(hub, "shared needle")
        self.assertEqual({hit["provider"] for hit in hits}, {"claude", "codex", "grok", "local"})


class RankingTests(unittest.TestCase):
    def test_relevance_and_typo_matching(self):
        from types import SimpleNamespace
        def chat(cid, text, updated):
            return SimpleNamespace(id=cid, provider="", session_id="", title="", project="", updated=updated,
                                   history=lambda n: [{"role": "user", "text": text}])
        hub = SimpleNamespace(chats={"fuzzy": chat("fuzzy", "orchrad lantern", 30),
                                     "terms": chat("terms", "lantern near orchard", 20),
                                     "phrase": chat("phrase", "orchard lantern", 10)})
        with patch("vision.sessions.list_all_sessions", return_value=[]), patch("vision.turnjournal.session_titles", return_value={}):
            hits = server.Hub.search(hub, "orchard lantern", 2)
        self.assertEqual([hit["chat"] for hit in hits], ["phrase", "terms"])
        self.assertEqual(chatsearch.match("orchrad lantern", "orchard lantern")[0], 2)
        self.assertIsNone(chatsearch.match("go away", "no away"))
        self.assertIsNone(chatsearch.match("unrelated", "orchard lantern"))

    def test_newest_equally_relevant_message_and_excerpt_for_typo(self):
        rows = [{"role": "user", "text": "orchard lantern old"},
                {"role": "assistant", "text": "x " * 100 + "orchrad lantern new"}]
        chat = SimpleNamespace(id="a", provider="", session_id="", title="", project="", updated=1, history=lambda n: rows)
        with patch("vision.sessions.list_all_sessions", return_value=[]), patch("vision.turnjournal.session_titles", return_value={}):
            hit = server.Hub.search(SimpleNamespace(chats={"a": chat}), "orchad lantern")[0]
        self.assertIn("orchrad", hit["snippet"])
        self.assertEqual(hit["ref"], chatsearch.row_ref(rows[1]))
