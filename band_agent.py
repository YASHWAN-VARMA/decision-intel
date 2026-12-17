#!/usr/bin/env python3
"""A Band agent that answers from Delphic memory.

The hackathon requires the agent to live in Band; this connects one. It runs the SDK's no-model
LangGraph pattern: a single node replies through the `band_send_message` room tool, so no model
provider key is needed inside the agent. The node forwards the question to the local Delphic
backend's memory-chat endpoint and sends back whatever that returns, memory ids intact.

    bash band.sh                 # from the repository root, with agent_config.yaml there
    python band_agent.py --ask "what do we know about the four-day week?"

Every turn ends with a reply, a fallback reply, or band_no_reply. A turn must never end silent:
Band reports that to the room as "the agent ended its turn without replying".
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from collections.abc import Mapping

PRAXIS_BACKEND_URL = os.environ.get("PRAXIS_BACKEND_URL", "http://127.0.0.1:8010").rstrip("/")
ASK_TIMEOUT_S = float(os.environ.get("PRAXIS_ASK_TIMEOUT_S", "90"))

logger = logging.getLogger("band_agent")

# the adapter renders each delivered message as one JSON record per line; older adapters used
# "[Sender Name]: text". Both are handled.
SENDER = re.compile(r"^\[(?P<sender>[^\]]+)\]:\s*(?P<text>.*)$", re.DOTALL)


def parse_input(content: str) -> tuple[str, str | None, str | None]:
    """Pull the text and sender out of whatever the adapter handed the graph.

    Returns (text, sender_id, sender_name). The sender id is what a reply mentions: the platform
    resolves a mention by handle, then display name, then id, and the id is the only one of the
    three that cannot collide with another participant.
    """
    records: list[dict] = []
    for line in content.splitlines():
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and "content" in record:
            records.append(record)
    if records:
        last = records[-1]
        return (str(last.get("content") or ""), last.get("sender_id"), last.get("sender_name"))
    match = SENDER.match(content)
    if match:
        return match.group("text"), None, match.group("sender")
    return content, None, None


async def ask_praxis(question: str) -> str:
    """Ask the local Delphic backend, and always return something a room can read."""
    import httpx

    # the room's exact question and what came back: the two things needed to explain a bad answer
    logger.info("asking %s: %r", PRAXIS_BACKEND_URL, question[:300])
    try:
        async with httpx.AsyncClient(timeout=ASK_TIMEOUT_S) as client:
            response = await client.post(f"{PRAXIS_BACKEND_URL}/api/memory/ask", json={"question": question})
    except httpx.ConnectError:
        return (f"Delphic is not running at {PRAXIS_BACKEND_URL}. Start it with ./scripts/demo.sh "
                f"or the command in the README, then ask me again.")
    except httpx.TimeoutException:
        return f"Delphic did not answer within {ASK_TIMEOUT_S:.0f} seconds, so I have nothing to report."
    except Exception as exc:  # transport errors that are not the two above
        return f"Delphic could not be reached: {str(exc)[:160]}"

    if response.status_code != 200:
        return f"Delphic answered {response.status_code}: {response.text[:200]}"

    try:
        data = response.json()
    except json.JSONDecodeError:
        return f"Delphic returned something that is not JSON: {response.text[:200]}"

    answer = (data.get("answer") or "").strip()
    refs = data.get("refs") or []
    logger.info("answer refs (%d): %s", len(refs),
                [(r.get("memory_id"), (r.get("source") or "")[:60]) for r in refs[:6]])
    if not refs:
        logger.warning("the backend returned no memory refs: recall found nothing for that question")
    if not answer:
        return (data.get("note") or "I have nothing stored about that yet.").strip()
    if refs:
        cited = "; ".join(f"{r.get('memory_id')} ({r.get('source') or 'no source'})" for r in refs[:3])
        answer = f"{answer}\n\nmemory: {cited}"
    return answer


def sent_ok(result: object) -> bool:
    """Whether band_send_message actually posted.

    A successful send serializes to a mapping with success/id. A plain string means the LangChain
    tool caught an exception (a bad mention, a refused blank body) and handed the error text back
    instead of raising, which is the shape that used to end a turn in silence.
    """
    if isinstance(result, Mapping):
        return result.get("ok") is not False and bool(result.get("success", True))
    return False


def graph_factory(band_tools):
    """The SDK's no-model pattern: one node, replying through band_send_message."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, MessagesState, StateGraph
    from band.runtime.formatters import strip_leading_mentions

    by_name = {getattr(t, "name", ""): t for t in band_tools}
    send_message = by_name.get("band_send_message")
    no_reply = by_name.get("band_no_reply")
    get_participants = by_name.get("band_get_participants")
    if send_message is None or no_reply is None:
        raise RuntimeError(f"Band tools are missing band_send_message/band_no_reply: {sorted(by_name)}")

    async def deliver(content: str, mentions: list[str]) -> bool:
        """Call the reply tool and say plainly whether the room got the message."""
        try:
            result = await send_message.ainvoke({"content": content, "mentions": mentions})
        except Exception as exc:  # the tool may raise instead of returning text
            logger.warning("band_send_message raised with mentions %s: %s", mentions, exc)
            return False
        logger.info("band_send_message with mentions %s returned: %s", mentions, str(result)[:400])
        if sent_ok(result):
            logger.info("reply accepted by the platform")
            return True
        logger.warning("band_send_message did NOT post; result was: %s", str(result)[:400])
        return False

    async def room_participants() -> list[str]:
        """Identifiers for everyone in the room, for a last-resort mention."""
        if get_participants is None:
            return []
        try:
            result = await get_participants.ainvoke({})
        except Exception as exc:
            logger.warning("band_get_participants failed: %s", exc)
            return []
        people = result if isinstance(result, list) else (result or {}).get("data", [])
        identifiers = []
        for person in people or []:
            if isinstance(person, Mapping):
                for key in ("id", "handle", "name"):
                    if person.get(key):
                        identifiers.append(str(person[key]))
                        break
        return identifiers

    async def reply(state: MessagesState) -> dict:
        messages = state.get("messages") or []
        text, sender_id, sender_name = ("", None, None)
        if messages:
            text, sender_id, sender_name = parse_input(str(messages[-1].content))
        question = strip_leading_mentions(text or "").strip()
        if question:
            try:
                answer = await ask_praxis(question)
            except Exception as exc:  # nothing may end the turn without a message
                logger.exception("ask_praxis failed")
                answer = f"I could not answer that: {str(exc)[:160]}"
        else:
            answer = "Ask me about a decision, or what Delphic remembers: mention me with a question."

        # the sender's id, then their name, then anyone in the room
        candidates: list[list[str]] = []
        if sender_id:
            candidates.append([str(sender_id)])
        if sender_name:
            candidates.append([str(sender_name)])
        for attempt, mentions in enumerate(candidates, start=1):
            if await deliver(answer, mentions):
                return {"messages": []}
            logger.warning("reply attempt %d with mentions %s failed", attempt, mentions)

        for identifier in await room_participants():
            if await deliver(answer, [identifier]):
                return {"messages": []}

        # last resort: settle the turn so Band never reports a silent one
        logger.error("could not post a reply to the room; declining the turn so it is not silent")
        try:
            await no_reply.ainvoke({"reason": "could not deliver the answer to the room"})
        except Exception:
            logger.exception("band_no_reply failed too")
        return {"messages": []}

    builder = StateGraph(MessagesState)
    builder.add_node("reply", reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)
    return builder.compile(checkpointer=InMemorySaver())


async def run_band(agent_key: str) -> None:
    from band import Agent, configure_logging
    from band.adapters import LangGraphAdapter, LangGraphAdapterConfig

    configure_logging(logging.INFO)
    adapter = LangGraphAdapter(
        LangGraphAdapterConfig(
            custom_section=(
                "Every turn must end with a reply or with band_no_reply. Answer from Delphic memory "
                "and cite the memory ids the answer carries."
            ),
            inject_system_prompt=True,
        ),
        graph_factory=graph_factory,
    )
    agent = Agent.from_config(agent_key, adapter=adapter)
    await agent.run()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ask", metavar="QUESTION", help="ask the local Delphic backend and print the answer, no Band needed")
    parser.add_argument("--agent-key", default="delphic_memory", help="the key in agent_config.yaml (default: delphic_memory)")
    args = parser.parse_args()

    if args.ask:
        print(asyncio.run(ask_praxis(args.ask)))
        return 0

    try:
        asyncio.run(run_band(args.agent_key))
    except ModuleNotFoundError as exc:
        print(f"band-sdk is not installed in this environment ({exc.name}). Run:\n"
              f"  bash band.sh", file=sys.stderr)
        return 2
    except FileNotFoundError:
        print("agent_config.yaml is missing. Create it next to this script with:\n"
              f"  {args.agent_key}:\n    agent_id: \"<ID>\"\n    api_key: \"<API Key>\"\n"
              "Both come from app.band.ai under Agents, Connect remote agent. The file is gitignored.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
