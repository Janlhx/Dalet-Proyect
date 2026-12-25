import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services.memory_service import MemoryService, _is_protected_manual_memory


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class TestMemoryPruning(unittest.IsolatedAsyncioTestCase):
    def test_protected_manual_memories(self):
        self.assertTrue(_is_protected_manual_memory({"topic": "manual", "content": "le gusta el té"}))
        self.assertTrue(
            _is_protected_manual_memory({"topic": "general", "user_message": "recuerda que vivo en Bogotá"})
        )
        self.assertTrue(_is_protected_manual_memory({"topic": "name", "content": "se llama Juan"}))
        self.assertFalse(_is_protected_manual_memory({"topic": "games", "content": "juega LoL seguido"}))

    async def test_shadow_mode_logs_without_deleting(self):
        fake_repo = SimpleNamespace(
            get_user_persona=AsyncMock(return_value=None),
            get_user_memories_with_ids=AsyncMock(
                return_value=[
                    {"memory_id": 10, "topic": "games", "content": "juega LoL", "user_message": "estoy jugando LoL"},
                    {
                        "memory_id": 11,
                        "topic": "manual",
                        "content": "recuerda que tiene gato",
                        "user_message": "recuerda que tengo gato",
                    },
                ]
            ),
            delete_user_memories_by_ids=AsyncMock(return_value=1),
        )
        mem = MemoryService(user_repo=fake_repo)
        sent_prompts = []

        class _FakeHTTP:
            async def post(self, url, **kwargs):
                sent_prompts.append(kwargs["json"]["messages"][-1]["content"])
                return _FakeResponse(
                    200,
                    {
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "save": False,
                                            "obsolete_memories": [
                                                {"id": 10, "reason": "contradiction", "note": "dejó LoL"},
                                                {"id": 11, "reason": "contradiction", "note": "manual"},
                                                {"id": 999, "reason": "expired", "note": "inventado"},
                                            ],
                                        }
                                    )
                                }
                            }
                        ]
                    },
                )

        nlp_stub = SimpleNamespace(
            deepseek_api_key="fake", groq_api_key="", gemini_api_key="", _http_client=_FakeHTTP()
        )

        with patch.dict(os.environ, {"MEMORY_PRUNE_MODE": "shadow"}):
            await mem.analyze_and_record_memory(
                user_id=42,
                user_name="Litxe",
                user_message="ya dejé LoL hace meses, nunca más",
                dalet_reply="milagro del siglo",
                nlp_service=nlp_stub,
            )

        # El recuerdo manual (id=11) ni siquiera se envió como candidato
        self.assertIn("id=10", sent_prompts[0])
        self.assertNotIn("id=11", sent_prompts[0])
        # En shadow mode NO se borra nada
        fake_repo.delete_user_memories_by_ids.assert_not_awaited()

    async def test_live_mode_deletes_valid_ids_and_respects_daily_limit(self):
        fake_repo = SimpleNamespace(delete_user_memories_by_ids=AsyncMock(return_value=2))
        mem = MemoryService(user_repo=fake_repo)
        candidates = {
            1: {"topic": "games", "content": "juega LoL"},
            2: {"topic": "meme", "content": "chiste viejo"},
            3: {"topic": "event", "content": "examen del lunes"},
        }

        with patch.dict(os.environ, {"MEMORY_PRUNE_MODE": "live", "MEMORY_PRUNE_DAILY_LIMIT": "2"}):
            deleted_first = await mem._apply_obsolete_memories(
                user_id=42,
                user_name="Litxe",
                raw_obsolete=[
                    {"id": 1, "reason": "contradiction", "note": "dejó LoL"},
                    {"id": 2, "reason": "dead_joke", "note": "ya no da risa"},
                    {"id": 3, "reason": "expired", "note": "ya pasó"},
                    {"id": 99, "reason": "contradiction", "note": "fuera de lista"},
                ],
                prune_candidates=candidates,
            )
            deleted_second = await mem._apply_obsolete_memories(
                user_id=42,
                user_name="Litxe",
                raw_obsolete=[{"id": 3, "reason": "expired", "note": "ya pasó"}],
                prune_candidates=candidates,
            )

        self.assertEqual([e["id"] for e in deleted_first], [1, 2])
        self.assertEqual(deleted_second, [])
        fake_repo.delete_user_memories_by_ids.assert_awaited_once_with(42, [1, 2])

    async def test_invalid_reasons_ignored(self):
        fake_repo = SimpleNamespace(delete_user_memories_by_ids=AsyncMock(return_value=0))
        mem = MemoryService(user_repo=fake_repo)
        candidates = {1: {"topic": "games", "content": "juega osu"}}

        with patch.dict(os.environ, {"MEMORY_PRUNE_MODE": "live"}):
            res = await mem._apply_obsolete_memories(
                user_id=42,
                user_name="Litxe",
                raw_obsolete=[{"id": 1, "reason": "bored", "note": "no me gusta"}],
                prune_candidates=candidates,
            )

        self.assertEqual(res, [])
        fake_repo.delete_user_memories_by_ids.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
