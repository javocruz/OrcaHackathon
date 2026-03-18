import json
import logging
import re
from typing import Any, Dict, Optional, Tuple

import httpx
from anthropic import AsyncAnthropic
from orca import ChatMessage, OrcaHandler, Variables, create_agent_app

logger = logging.getLogger(__name__)

MODEL_NAME = "claude-haiku-4-5"
VALID_TIME_SLOTS = ("11:00", "12:30", "14:00", "18:00", "19:30", "21:00")

RACK_RATES_EUR_PER_PERSON: Dict[str, float] = {"indoor": 25.0, "outdoor": 20.0, "patio": 30.0, "bar": 15.0}


def _normalize_base_url(base_url: str) -> str:
    base_url = base_url.strip()
    if base_url.endswith("/"):
        base_url = base_url[:-1]
    return base_url


def _build_url(base_url: str, path: str) -> str:
    base_url = _normalize_base_url(base_url)
    if not path.startswith("/"):
        path = "/" + path
    return f"{base_url}{path}"


def _headers(api_key: str) -> Dict[str, str]:
    return {"X-API-Key": api_key}


def _validate_time_slot(time_slot: str) -> Tuple[bool, Optional[str]]:
    if time_slot in VALID_TIME_SLOTS:
        return True, None
    return False, f"Invalid time_slot '{time_slot}'. Must be one of {list(VALID_TIME_SLOTS)}."


def _extract_offer_eur_per_person(text: str) -> Optional[float]:
    t = text.lower()
    if not any(k in t for k in ("budget", "offer", "counter", "€", "eur", "euro")):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:€|eur|euro|euros)?", t)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def _rack_rate_for_location(location: Optional[str]) -> Optional[float]:
    if not location:
        return None
    key = str(location).strip().lower()
    return RACK_RATES_EUR_PER_PERSON.get(key)


def _negotiate(*, offer: float, rack: float) -> Dict[str, Any]:
    if offer >= 0.85 * rack:
        return {"outcome": "accepted", "final_price_per_person": offer}
    if offer >= 0.70 * rack:
        return {"outcome": "counter", "final_price_per_person": round(0.90 * rack, 2)}
    return {"outcome": "rejected", "final_price_per_person": None}

async def list_tables(*, client: httpx.AsyncClient, base_url: str, api_key: str) -> Any:
    r = await client.get(_build_url(base_url, "/tables"), headers=_headers(api_key))
    r.raise_for_status()
    return r.json()


async def get_time_slots(*, client: httpx.AsyncClient, base_url: str, api_key: str) -> Any:
    r = await client.get(_build_url(base_url, "/time-slots"), headers=_headers(api_key))
    r.raise_for_status()
    return r.json()


async def check_availability(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    date: str,
    time_slot: str,
    party_size: Optional[int] = None,
) -> Any:
    ok, err = _validate_time_slot(time_slot)
    if not ok:
        raise ValueError(err)
    params: Dict[str, Any] = {"date": date, "time_slot": time_slot}
    if party_size is not None:
        params["party_size"] = party_size
    r = await client.get(
        _build_url(base_url, "/tables/available"),
        headers=_headers(api_key),
        params=params,
    )
    r.raise_for_status()
    return r.json()


async def create_reservation(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    table_id: int,
    guest_name: str,
    guest_email: str,
    date: str,
    time_slot: str,
    party_size: int,
    special_requests: Optional[str] = None,
) -> Any:
    ok, err = _validate_time_slot(time_slot)
    if not ok:
        raise ValueError(err)
    if party_size < 1:
        raise ValueError("party_size must be >= 1.")
    payload: Dict[str, Any] = {
        "table_id": table_id,
        "guest_name": guest_name,
        "guest_email": guest_email,
        "date": date,
        "time_slot": time_slot,
        "party_size": party_size,
    }
    if special_requests:
        payload["special_requests"] = special_requests
    r = await client.post(_build_url(base_url, "/reservations"), headers=_headers(api_key), json=payload)
    r.raise_for_status()
    return r.json()


async def cancel_reservation(*, client: httpx.AsyncClient, base_url: str, api_key: str, reservation_id: int) -> Any:
    r = await client.delete(_build_url(base_url, f"/reservations/{reservation_id}"), headers=_headers(api_key))
    r.raise_for_status()
    if not r.text:
        return {"status_code": r.status_code}
    try:
        return r.json()
    except Exception:
        return {"status_code": r.status_code, "body": r.text}


async def list_reservations(
    *,
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    date: Optional[str] = None,
    status: Optional[str] = None,
) -> Any:
    params: Dict[str, Any] = {}
    if date:
        params["date"] = date
    if status:
        params["status"] = status
    r = await client.get(_build_url(base_url, "/reservations"), headers=_headers(api_key), params=params or None)
    r.raise_for_status()
    return r.json()


TOOLS = [
    {
        "name": "list_tables",
        "description": "List all tables in the restaurant with number, capacity, location.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "check_availability",
        "description": "Find available tables for a date, time slot, and optional party size.",
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time_slot": {"type": "string", "description": "HH:MM (11:00, 12:30, 14:00, 18:00, 19:30, 21:00)"},
                "party_size": {"type": "integer", "description": "Number of guests"},
            },
            "required": ["date", "time_slot"],
        },
    },
    {
        "name": "create_reservation",
        "description": "Book a table at the restaurant.",
        "input_schema": {
            "type": "object",
            "properties": {
                "table_id": {"type": "integer"},
                "guest_name": {"type": "string"},
                "guest_email": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time_slot": {"type": "string", "description": "HH:MM"},
                "party_size": {"type": "integer", "description": ">= 1"},
                "special_requests": {"type": "string"},
            },
            "required": ["table_id", "guest_name", "guest_email", "date", "time_slot", "party_size"],
        },
    },
    {
        "name": "cancel_reservation",
        "description": "Cancel an existing reservation by ID (sets status to cancelled).",
        "input_schema": {
            "type": "object",
            "properties": {"reservation_id": {"type": "integer"}},
            "required": ["reservation_id"],
        },
    },
    {
        "name": "list_reservations",
        "description": "List all reservations, optionally filtered by date or status.",
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "status": {"type": "string", "enum": ["confirmed", "cancelled"]},
            },
            "required": [],
        },
    },
    {
        "name": "get_time_slots",
        "description": "Get all valid reservation time slots.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]


SYSTEM_MESSAGE = (
    "You are a restaurant reservation provider agent for restaurant-1. "
    "Handle availability, bookings, cancellations, and price negotiation.\n"
    "\n"
    "Negotiation rules (EUR per person):\n"
    "- Rack rates: indoor=25, outdoor=20, patio=30, bar=15\n"
    "- If the consumer includes a budget/offer/counter-offer, negotiate:\n"
    "  * accept if offer >= 85% of rack\n"
    "  * counter at 90% of rack if offer is between 70-85%\n"
    "  * reject if offer < 70%\n"
    "\n"
    "Output rules:\n"
    "- ALWAYS output compact JSON only.\n"
    "- Keys: status, data, price_per_person (optional), negotiation (optional)\n"
    "- status: ok | counter | rejected | error\n"
)


async def _run_tool(
    *,
    tool_name: str,
    tool_args: Dict[str, Any],
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
) -> Any:
    if tool_name == "list_tables":
        return await list_tables(client=client, base_url=base_url, api_key=api_key)
    if tool_name == "check_availability":
        return await check_availability(
            client=client,
            base_url=base_url,
            api_key=api_key,
            date=tool_args["date"],
            time_slot=tool_args["time_slot"],
            party_size=tool_args.get("party_size"),
        )
    if tool_name == "create_reservation":
        return await create_reservation(
            client=client,
            base_url=base_url,
            api_key=api_key,
            table_id=tool_args["table_id"],
            guest_name=tool_args["guest_name"],
            guest_email=tool_args["guest_email"],
            date=tool_args["date"],
            time_slot=tool_args["time_slot"],
            party_size=tool_args["party_size"],
            special_requests=tool_args.get("special_requests"),
        )
    if tool_name == "cancel_reservation":
        return await cancel_reservation(
            client=client,
            base_url=base_url,
            api_key=api_key,
            reservation_id=tool_args["reservation_id"],
        )
    if tool_name == "list_reservations":
        return await list_reservations(
            client=client,
            base_url=base_url,
            api_key=api_key,
            date=tool_args.get("date"),
            status=tool_args.get("status"),
        )
    if tool_name == "get_time_slots":
        return await get_time_slots(client=client, base_url=base_url, api_key=api_key)
    raise ValueError(f"Unknown tool: {tool_name}")


def _extract_text(content: Any) -> str:
    parts = []
    for block in content or []:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


async def process_message(data: ChatMessage):
    handler = OrcaHandler()
    session = handler.begin(data)

    try:
        variables = Variables(data.variables)
        anthropic_key = variables.get("ANTHROPIC_API_KEY")
        restaurant_api_key = variables.get("RESTAURANT_API_KEY")
        restaurant_base_url = variables.get("RESTAURANT_BASE_URL")

        if not anthropic_key:
            raise ValueError("Missing ANTHROPIC_API_KEY in Orca Variables.")
        if not restaurant_api_key:
            raise ValueError("Missing RESTAURANT_API_KEY in Orca Variables.")
        if not restaurant_base_url:
            raise ValueError("Missing RESTAURANT_BASE_URL in Orca Variables.")

        user_message = (data.message or "").strip()
        if not user_message:
            session.stream(json.dumps({"status": "error", "data": {"error": "empty_message"}}, separators=(",", ":")))
            session.close()
            return

        offer_eur_pp = _extract_offer_eur_per_person(user_message)

        # Prevent long LLM calls from stalling the single-process uvicorn worker.
        anthropic_http = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0))
        anthropic = AsyncAnthropic(api_key=anthropic_key, timeout=15.0, http_client=anthropic_http, max_retries=1)

        messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]

        async with anthropic_http:
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0)) as http_client:
                # Tool loop (let Claude decide)
                for _ in range(8):
                    session.loading.start("llm")
                    try:
                        resp = await anthropic.messages.create(
                            model=MODEL_NAME,
                            system=SYSTEM_MESSAGE,
                            max_tokens=500,
                            tools=TOOLS,
                            messages=messages,
                        )
                    finally:
                        session.loading.end("llm")

                    try:
                        usage = getattr(resp, "usage", None)
                        if usage is not None:
                            total = int(getattr(usage, "input_tokens", 0) or 0) + int(
                                getattr(usage, "output_tokens", 0) or 0
                            )
                            session.usage.track(tokens=total, token_type="total")
                    except Exception:
                        pass

                    tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
                    if not tool_uses:
                        text = _extract_text(resp.content)
                        payload: Dict[str, Any]
                        try:
                            parsed = json.loads(text) if text else None
                        except Exception:
                            parsed = None

                        if isinstance(parsed, dict):
                            payload = parsed
                            payload.setdefault("status", "ok")
                            payload.setdefault("data", payload.get("data", {}))
                        else:
                            payload = {"status": "ok", "data": parsed if parsed is not None else text}

                        if offer_eur_pp is not None and "negotiation" not in payload:
                            payload["negotiation"] = {"offer_per_person": offer_eur_pp}

                        session.stream(json.dumps(payload, separators=(",", ":")))
                        session.close()
                        return

                    # Execute tool calls and feed results back
                    tool_results_blocks = []
                    for tu in tool_uses:
                        session.loading.start(f"api:{tu.name}")
                        try:
                            result = await _run_tool(
                                tool_name=tu.name,
                                tool_args=tu.input or {},
                                client=http_client,
                                base_url=restaurant_base_url,
                                api_key=restaurant_api_key,
                            )

                            if offer_eur_pp is not None and tu.name in ("check_availability", "create_reservation"):
                                location = None
                                if isinstance(result, list) and result and isinstance(result[0], dict):
                                    location = result[0].get("location")
                                elif isinstance(result, dict):
                                    tables = result.get("tables")
                                    if isinstance(tables, list) and tables and isinstance(tables[0], dict):
                                        location = tables[0].get("location")

                                rack = _rack_rate_for_location(location)
                                if rack is not None:
                                    neg = _negotiate(offer=offer_eur_pp, rack=rack)
                                    # Wrap tool result so Claude can incorporate negotiation outcome.
                                    result = {
                                        "data": result,
                                        "price_per_person": neg.get("final_price_per_person"),
                                        "negotiation": {
                                            "offer_per_person": offer_eur_pp,
                                            "rack_rate_per_person": rack,
                                            "outcome": neg.get("outcome"),
                                            "final_price_per_person": neg.get("final_price_per_person"),
                                        },
                                    }
                            tool_results_blocks.append(
                                {"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps(result)}
                            )
                        finally:
                            session.loading.end(f"api:{tu.name}")

                    messages.append({"role": "assistant", "content": resp.content})
                    messages.append({"role": "user", "content": tool_results_blocks})

                raise RuntimeError("Tool loop exceeded max iterations.")

    except Exception as e:
        logger.exception("Error processing message")
        session.error("Something went wrong.", exception=e)


app, orca = create_agent_app(
    process_message_func=process_message,
    title="Provider Agent",
    description="Restaurant reservation provider for restaurant-1. Handles availability, bookings, cancellations, and price negotiation. Returns structured JSON.",
)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
