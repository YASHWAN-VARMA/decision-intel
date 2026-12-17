#!/usr/bin/env python3
"""A Band agent that answers from Praxis memory.

The hackathon requires the agent to live in Band; this connects one. It runs the SDK's no-model
LangGraph pattern: a single node replies through the `band_send_message` room tool, so no model
provider key is needed inside the agent. The node forwards the question, with its leading @mentions
stripped, to the local Praxis backend's memory-chat endpoint and sends back whatever that returns,
memory ids intact.

    # from the repository root, with agent_config.yaml there and a key from app.band.ai.
    # Python 3.11+ is required: band-sdk will not install on 3.10, so use uv, which fetches one.
    uv run --with-requirements requirements-band.txt scripts/band_agent.py

    # without Band, to check the backend call and the parsing this script does
    python scripts/band_agent.py --ask "what do we know about the four-day week?"

Band's SDK is imported only inside the Band path, so the --ask path runs in the app's own
environment with nothing extra installed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys

PRAXIS_BACKEND_URL = os.environ.get("PRAXIS_BACKEND_URL", "http://127.0.0.1:8010").rstrip("/")
ASK_TIMEOUT_S = float(os.environ.get("PRAXIS_ASK_TIMEOUT_S", "90"))

# the adapter hands each message over as "[Sender Name]: content"
SENDER = re.compile(r"^\[(?P<sender>[^\]]+)\]:\s*(?P<text>.*)$", re.DOTALL)


async def ask_praxis(question: str) -> str:
    """Ask the local Praxis backend, and always return something a room can read.

    Every failure mode ends in a sentence: a refused connection, a non-200, a timeout, or an answer
    with nothing behind it. None of them leave the room waiting.
    """
    import httpx

    try:
        async with httpx.AsyncClient(timeout=ASK_TIMEOUT_S) as client:
            response = await client.post(f"{PRAXIS_BACKEND_URL}/api/memory/ask", json={"question": question})
    except httpx.ConnectError:
        return (f"Praxis is not running at {PRAXIS_BACKEND_URL}. Start it with ./scripts/demo.sh "
                f"or the backend command in the README, then ask me again.")
    except httpx.TimeoutException:
        return f"Praxis did not answer within {ASK_TIMEOUT_S:.0f} seconds, so I have nothing to report."
    except Exception as exc:  # transport errors that are not the two above
        return f"Praxis could not be reached: {str(exc)[:160]}"

    if response.status_code != 200:
        return f"Praxis answered {response.status_code}: {response.text[:200]}"

    try:
        data = response.json()
    except json.JSONDecodeError:
        return f"Praxis returned something that is not JSON: {response.text[:200]}"

    answer = (data.get("answer") or "").strip()
    refs = data.get("refs") or []
    if not answer:
        return (data.get("note") or "I have nothing stored about that yet.").strip()
    if refs:
        cited = "; ".join(f"{r.get('memory_id')} ({r.get('source') or 'no source'})" for r in refs[:3])
        answer = f"{answer}\n\nmemory: {cited}"
    return answer


def graph_factory(band_tools):
    """The SDK's no-model pattern: one node, replying through band_send_message."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, MessagesState, StateGraph
    from band.runtime.formatters import strip_leading_mentions

    send_message = next(t for t in band_tools if getattr(t, "name", "") == "band_send_message")
    checkpointer = InMemorySaver()

    async def reply(state: MessagesState) -> dict:
        if not state["messages"]:
            return {"messages": []}
        content = str(state["messages"][-1].content)
        match = SENDER.match(content)
        sender = match.group("sender") if match else "there"
        question = strip_leading_mentions(match.group("text") if match else content).strip()
        if not question:
            answer = "Ask me about a decision, or what Praxis remembers: mention me with a question."
        else:
            answer = await ask_praxis(question)
        await send_message.ainvoke({"content": answer, "mentions": [sender]})
        return {"messages": []}

    builder = StateGraph(MessagesState)
    builder.add_node("reply", reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)
    return builder.compile(checkpointer=checkpointer)


async def run_band(agent_key: str) -> None:
    from band import Agent, configure_logging
    from band.adapters import LangGraphAdapter

    configure_logging(logging.INFO)
    adapter = LangGraphAdapter(graph_factory=graph_factory)
    agent = Agent.from_config(agent_key, adapter=adapter)
    await agent.run()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ask", metavar="QUESTION", help="ask the local Praxis backend and print the answer, no Band needed")
    parser.add_argument("--agent-key", default="praxis_memory", help="the key in agent_config.yaml (default: praxis_memory)")
    args = parser.parse_args()

    if args.ask:
        print(asyncio.run(ask_praxis(args.ask)))
        return 0

    try:
        asyncio.run(run_band(args.agent_key))
    except ModuleNotFoundError as exc:
        print(f"band-sdk is not installed in this environment ({exc.name}). Run:\n"
              f"  uv run --with-requirements requirements-band.txt scripts/band_agent.py", file=sys.stderr)
        return 2
    except FileNotFoundError:
        print("agent_config.yaml is missing. Create it next to this script with:\n"
              f"  {args.agent_key}:\n    agent_id: \"<ID>\"\n    api_key: \"<API Key>\"\n"
              "Both come from app.band.ai under Agents, Connect remote agent. The file is gitignored.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
