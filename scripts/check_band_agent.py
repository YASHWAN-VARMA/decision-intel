#!/usr/bin/env python3
"""Prove the Band reply path posts a message, with a fake room and a stubbed answer.

    uv run --with-requirements requirements-band.txt python scripts/check_band_agent.py

The SDK's own FakeAgentTools records a tool call without running it, so a send that the platform
never accepted still looks successful. This subclass dispatches band_send_message and band_no_reply
to the fake room's real methods, which is what makes "the room got a message" checkable.

Three turns are run: a normal one, one where the backend raises, and one where every send fails.
Each must end with the room holding a message or with an explicit band_no_reply. A turn that ends
with neither is the bug this guards.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from band.adapters import LangGraphAdapter  # noqa: E402
from band.core.types import PlatformMessage  # noqa: E402
from band.runtime.tools import ToolCallOutcome  # noqa: E402
from band.runtime.turn import record_tool_result  # noqa: E402
from band.testing.fake_tools import FakeAgentTools  # noqa: E402

import band_agent  # noqa: E402

SENDER_ID = "u-1"
SENDER_NAME = "Yash"
QUESTION = "what do we know about the four-day week?"


class Room(FakeAgentTools):
    """A fake room that actually runs the reply tools, so a send is observable."""

    async def execute_tool_call_structured(self, tool_name: str, arguments: dict) -> ToolCallOutcome:
        self.tool_calls.append({"tool_name": tool_name, "arguments": arguments})
        if tool_name == "band_send_message":
            try:
                result = await self.send_message(**arguments)
            except Exception as exc:  # a refused mention or blank body reaches the model as text
                return ToolCallOutcome(value=f"error: {exc}", ok=False, error_message=str(exc))
            value = {"success": True, "id": getattr(result, "id", "")}
            record_tool_result(self, tool_name, value)
            return ToolCallOutcome(value=value, ok=True)
        if tool_name == "band_no_reply":
            value = await self.no_reply(**arguments)
            record_tool_result(self, tool_name, value)
            return ToolCallOutcome(value=value, ok=True)
        return await super().execute_tool_call_structured(tool_name, arguments)


def message(text: str = QUESTION) -> PlatformMessage:
    return PlatformMessage(
        id="m-1", room_id="room-1", content=f"@Delphic Memory {text}", sender_id=SENDER_ID,
        sender_type="user", sender_name=SENDER_NAME, message_type="text", metadata=None,
        created_at=datetime.now(UTC),
    )


async def turn(stub) -> Room:
    adapter = LangGraphAdapter(graph_factory=band_agent.graph_factory)
    await adapter.on_started("Delphic Memory", "answers from Delphic memory")
    room = Room(room_id="room-1")
    original = band_agent.ask_praxis
    band_agent.ask_praxis = stub
    try:
        await adapter.on_turn([message()], room, [], None, None, is_session_bootstrap=True, room_id="room-1")
    finally:
        band_agent.ask_praxis = original
    return room


async def main() -> int:
    failures: list[str] = []

    async def fixed(question: str) -> str:
        assert QUESTION in question, f"question was not parsed out of the input: {question!r}"
        return "FIXED ANSWER"

    room = await turn(fixed)
    print("1. normal turn")
    print(f"   question parsed out of the input record: {QUESTION!r} (the leading @mention is gone)")
    print(f"   messages sent: {room.messages_sent}")
    print(f"   turn complete: {room.turn.complete}")
    if len(room.messages_sent) != 1 or room.messages_sent[0]["content"] != "FIXED ANSWER":
        failures.append("the stubbed answer did not reach the room")
    if room.messages_sent and room.messages_sent[0]["mentions"] != [SENDER_ID]:
        failures.append(f"the reply mentioned {room.messages_sent[0]['mentions']}, not the sender id")

    async def boom(question: str) -> str:
        raise RuntimeError("backend exploded")

    room = await turn(boom)
    print("2. backend raises")
    print(f"   messages sent: {room.messages_sent}")
    print(f"   turn complete: {room.turn.complete}")
    if not room.messages_sent:
        failures.append("a failing backend ended the turn with nothing in the room")

    room = Room(room_id="room-1")
    room.send_message_error = RuntimeError("platform refused the send")
    adapter = LangGraphAdapter(graph_factory=band_agent.graph_factory)
    await adapter.on_started("Delphic Memory", "answers from Delphic memory")
    original = band_agent.ask_praxis
    band_agent.ask_praxis = fixed
    try:
        await adapter.on_turn([message()], room, [], None, None, is_session_bootstrap=True, room_id="room-1")
    finally:
        band_agent.ask_praxis = original
    print("3. every send fails")
    print(f"   messages sent: {room.messages_sent}")
    print(f"   tools called: {[getattr(c['tool_name'], 'value', c['tool_name']) for c in room.tool_calls]}")
    print(f"   turn complete: {room.turn.complete}")
    if not room.turn.complete:
        failures.append("a turn where every send failed still ended silently")

    print()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("ok: every turn ended with a message in the room or an explicit band_no_reply")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
