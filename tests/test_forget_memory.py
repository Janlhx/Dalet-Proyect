import asyncio
import json

from services.nlp.tool_exec import ToolExecMixin


class FakeRepo:
    def __init__(self):
        self.mem = {1: ["juega WoW vanilla", "main en LoL"], 2: ["juega WoW retail"]}

    async def forget_user_memories_about(self, user_id, about):
        before = self.mem.get(user_id, [])
        keep = [m for m in before if about.lower() not in m.lower()]
        self.mem[user_id] = keep
        return len(before) - len(keep)


def _svc():
    svc = ToolExecMixin.__new__(ToolExecMixin)
    svc.repo = FakeRepo()
    svc.osu_service = None
    return svc


def test_forgets_only_the_speakers_memories():
    svc = _svc()
    out = json.loads(asyncio.run(svc._execute_osu_tool("forget_memory", {"about": "wow"}, user_id=1)))
    assert out["deleted"] == 1
    assert svc.repo.mem[1] == ["main en LoL"]
    assert svc.repo.mem[2] == ["juega WoW retail"]


def test_nothing_to_forget_or_no_speaker():
    svc = _svc()
    assert (
        json.loads(asyncio.run(svc._execute_osu_tool("forget_memory", {"about": "minecraft"}, user_id=1)))["deleted"]
        == 0
    )
    assert (
        json.loads(asyncio.run(svc._execute_osu_tool("forget_memory", {"about": "wow"}, user_id=None)))["deleted"] == 0
    )
    assert svc.repo.mem[2] == ["juega WoW retail"]
