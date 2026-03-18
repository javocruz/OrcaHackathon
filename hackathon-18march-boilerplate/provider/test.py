import asyncio
import os
import uuid
from typing import Any, Dict, List, Optional

import httpx


def build_chat_message(*, message: str, variables: List[Dict[str, str]]) -> Dict[str, Any]:
    return {
        "thread_id": "local-test-thread",
        "model": "local-test",
        "message": message,
        "conversation_id": 1,
        "user_id_external": "local",
        "response_uuid": str(uuid.uuid4()),
        "message_uuid": str(uuid.uuid4()),
        "channel": "local-test",
        "variables": variables,
        "url": "http://localhost:8000/api/v1/send_message",
        "response_mode": "sync",
        "stream_mode": False,
    }


async def send_message(client: httpx.AsyncClient, msg: Dict[str, Any]) -> str:
    r = await client.post("http://localhost:8000/api/v1/send_message", json=msg)
    r.raise_for_status()
    # Provider streams raw JSON text via session.stream(); in sync mode this arrives as plain text.
    return r.text.strip()


def env_var(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(f"Missing env var {name}. Set it before running this script.")
    return v


def parse_first_table_id(raw: str) -> Optional[int]:
    # Provider returns JSON (string). Try to parse and find a table id.
    try:
        data = httpx.Response(200, text=raw).json()
    except Exception:
        return None

    if isinstance(data, list) and data:
        first = data[0]
        if isinstance(first, dict):
            tid = first.get("id") or first.get("table_id")
            return int(tid) if tid is not None else None
    if isinstance(data, dict):
        # Some APIs wrap in {"tables": [...]}
        tables = data.get("tables") if isinstance(data.get("tables"), list) else None
        if tables:
            tid = tables[0].get("id") or tables[0].get("table_id")
            return int(tid) if tid is not None else None
    return None


async def main() -> None:
    variables = [
        {"name": "ANTHROPIC_API_KEY", "value": env_var("ANTHROPIC_API_KEY")},
        {"name": "RESTAURANT_API_KEY", "value": env_var("RESTAURANT_API_KEY")},
        {"name": "RESTAURANT_BASE_URL", "value": env_var("RESTAURANT_BASE_URL")},
    ]

    async with httpx.AsyncClient(timeout=60.0) as client:
        print("\n1) List all tables")
        raw1 = await send_message(
            client,
            build_chat_message(
                message="Use tool list_tables with no arguments.",
                variables=variables,
            ),
        )
        print(raw1)

        print("\n2) Check availability (2 people, 2026-03-19 19:30)")
        raw2 = await send_message(
            client,
            build_chat_message(
                message="Use tool check_availability with date=2026-03-19, time_slot=19:30, party_size=2.",
                variables=variables,
            ),
        )
        print(raw2)

        table_id = parse_first_table_id(raw2) or parse_first_table_id(raw1)
        if table_id is None:
            raise RuntimeError("Could not find a table_id from availability/tables response.")

        print("\n3) Create a test reservation for that slot")
        raw3 = await send_message(
            client,
            build_chat_message(
                message=(
                    "Use tool create_reservation with "
                    f"table_id={table_id}, guest_name=Test User, guest_email=test@example.com, "
                    "date=2026-03-19, time_slot=19:30, party_size=2, special_requests=test reservation."
                ),
                variables=variables,
            ),
        )
        print(raw3)


if __name__ == "__main__":
    asyncio.run(main())

