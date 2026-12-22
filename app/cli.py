"""Interactive CLI for testing the IT Ticket Triage Agent locally."""

from __future__ import annotations

import argparse
import asyncio
import json

from app.config import get_settings
from app.observability import configure_logging, configure_tracing
from app.runtime import TicketAgentRuntime


async def _repl(user_id: str, session_id: str | None) -> None:
    settings = get_settings()
    configure_logging(settings)
    configure_tracing(settings)
    runtime = TicketAgentRuntime(settings)
    active_session = session_id

    print(f"IT Ticket Triage Agent CLI (model={settings.gemini_model}, user={user_id})")
    print("Type 'exit' or 'quit' to stop.\n")

    while True:
        try:
            prompt = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break
        if not prompt:
            continue
        if prompt.lower() in {"exit", "quit"}:
            print("Bye!")
            break

        result = await runtime.run_turn(
            message=prompt,
            user_id=user_id,
            session_id=active_session,
        )
        active_session = result["session_id"]
        print(f"\nagent> {result['response']}")
        if result["triage_result"]:
            print(f"\n[triage] {json.dumps(result['triage_result'])}")
        if result["pending_approval"]:
            print(f"[pending_approval] {json.dumps(result['pending_approval'])}")
        print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the IT Ticket Triage Agent CLI.")
    parser.add_argument(
        "--user-id",
        default="alex.rivera@northstargadgets.example",
        help="Fictional requester email / user ID.",
    )
    parser.add_argument("--session-id", default=None, help="Optional session ID to resume.")
    args = parser.parse_args()
    asyncio.run(_repl(user_id=args.user_id, session_id=args.session_id))


if __name__ == "__main__":
    main()
