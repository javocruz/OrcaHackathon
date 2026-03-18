tes# MADHACK x Orca — Cursor Context Document
> Paste this entire file into your Cursor context / rules so the AI understands the full challenge.

---

## 1. Challenge Overview

Build **two AI agents** (Provider + Consumer) that run on the **Orca platform** and form part of a collaborative travel concierge ecosystem.

- All agents are hosted via Orca, which handles: agent hosting, databases, tool execution, messaging, deployment, and agent-to-agent mesh.
- At demo time, **every consumer agent connects to every provider agent** through Orca.
- Judging criteria: **Functionality** (out of 10), **API Integration** (number of endpoints used), **Efficiency** (token optimization).

---

## 2. Our Assignment: Restaurant Provider

We are building the **Restaurant provider agent** + a **Consumer agent**.

### Restaurant API — Base URLs & Keys

| Instance | Base URL | API Key |
|----------|----------|---------|
| restaurant-1 | `https://hacketon-18march-api.orcaplatform.ai/restaurant-1/api/` | `restaurant-1-key-ghi789` |
| restaurant-2 | `https://hacketon-18march-api.orcaplatform.ai/restaurant-2/api/` | `restaurant-2-key-jkl012` |
| restaurant-3 | `https://hacketon-18march-api.orcaplatform.ai/restaurant-3/api/` | `restaurant-3-key-mno345` |

Auth: pass key as header `X-API-Key: <key>` on every request.

### Restaurant API — Data Model

- **12 tables** across 4 locations: `indoor`, `outdoor`, `patio`, `bar`
- Each table has: `id`, `number`, `capacity`, `location`
- Each table can only be reserved **once per time slot per day**

### Restaurant API — Time Slots (fixed, 1.5hr windows)

| Slot | Type |
|------|------|
| `11:00` | Lunch |
| `12:30` | Lunch |
| `14:00` | Lunch |
| `18:00` | Dinner |
| `19:30` | Dinner |
| `21:00` | Dinner |

### Restaurant API — Endpoints

#### `GET /api/tables`
List all tables with number, capacity, location. No params.

#### `GET /api/tables/available`
Find available tables for a date/time/party.

| Param | Type | Required |
|-------|------|----------|
| `date` | `YYYY-MM-DD` | Yes |
| `time_slot` | `HH:MM` | Yes |
| `party_size` | integer | No |

#### `GET /api/time-slots`
Returns all valid time slot strings. No params.

#### `POST /api/reservations`
Create a reservation.

| Body Field | Type | Required |
|------------|------|----------|
| `table_id` | integer | Yes |
| `guest_name` | string | Yes |
| `guest_email` | string | Yes |
| `date` | `YYYY-MM-DD` | Yes |
| `time_slot` | `HH:MM` | Yes |
| `party_size` | integer ≥1 | Yes |
| `special_requests` | string | No |

#### `GET /api/reservations`
List all reservations. Optional filters: `date`, `status`.

#### `GET /api/reservations/{id}`
Get a specific reservation by ID.

#### `DELETE /api/reservations/{id}`
Cancel a reservation (sets status to `cancelled`).

---

## 3. Project Structure

```
hackathon-18march-boilerplate/
├── provider/
│   ├── main.py          ← PROVIDER agent (port 8000)
│   ├── requirements.txt
│   ├── Dockerfile
│   └── docker-compose.yml
├── consumer/
│   ├── main.py          ← CONSUMER agent (port 8001)
│   ├── requirements.txt
│   ├── Dockerfile
│   └── docker-compose.yml
└── README.md
```

---

## 4. Orca SDK — Full Reference

Install: `pip install orca-platform-sdk-ui`

### Agent Entrypoint Pattern

```python
from orca import create_agent_app, ChatMessage, OrcaHandler, Variables, ChatHistoryHelper

async def process_message(data: ChatMessage):
    handler = OrcaHandler()
    session = handler.begin(data)
    try:
        # your logic here
        session.stream("response text")
        session.close()
    except Exception as e:
        session.error("Something went wrong.", exception=e)

app, orca = create_agent_app(
    process_message_func=process_message,
    title="Agent Title",
    description="Agent description",
)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)  # 8001 for consumer
```

### Reading Variables (API keys injected by Orca — do NOT use env vars)

```python
variables = Variables(data.variables)
api_key = variables.get("OPENAI_API_KEY")
restaurant_api_key = variables.get("RESTAURANT_API_KEY")
restaurant_base_url = variables.get("RESTAURANT_BASE_URL")
```

### Incoming Message

```python
user_message = data.message  # the natural language string from user or consumer
```

### Loading Indicators

```python
session.loading.start("searching restaurants")
# ... do async work ...
session.loading.end("searching restaurants")
```

### Streaming Response

```python
session.stream("Here are the available tables...")
session.close()  # always close at the end
```

### Error Handling

```python
session.error("Something went wrong", exception=e)
```

### Agent-to-Agent (Consumer only)

```python
# Discover connected providers at runtime
for agent in session.available_agents:
    print(agent.slug, agent.name, agent.description)

# Call a provider agent
response = session.ask_agent("restaurant-provider-slug", "Find a table for 2 on March 20 at 19:30")

# Errors
try:
    response = session.ask_agent("slug", "question")
except ValueError:
    pass  # agent not connected
except RuntimeError:
    pass  # agent unavailable or timeout
```

### Chat History (Consumer)

```python
history = ChatHistoryHelper(data.chat_history)
recent = history.get_last_n_messages(10)
```

### Usage Tracking

```python
session.usage.track(tokens=1500, token_type="total")
```

---

## 5. Provider Agent — What to Build

The provider receives **natural language requests from consumer agents** and must:

1. Parse intent using an LLM (OpenAI with function calling or Anthropic with tool use)
2. Call the restaurant REST API using `httpx`
3. Return **short, structured** JSON-like results — the consumer formats for the user

### OpenAI Tool Definitions to implement

Define these as tools/functions for the LLM:

```python
tools = [
    {
        "type": "function",
        "function": {
            "name": "list_tables",
            "description": "List all tables in the restaurant with capacity and location",
            "parameters": {"type": "object", "properties": {}, "required": []}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "check_availability",
            "description": "Find available tables for a date, time slot, and optional party size",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "time_slot": {"type": "string", "description": "HH:MM — one of: 11:00, 12:30, 14:00, 18:00, 19:30, 21:00"},
                    "party_size": {"type": "integer", "description": "Number of guests"}
                },
                "required": ["date", "time_slot"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "create_reservation",
            "description": "Book a table at the restaurant",
            "parameters": {
                "type": "object",
                "properties": {
                    "table_id": {"type": "integer"},
                    "guest_name": {"type": "string"},
                    "guest_email": {"type": "string"},
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "time_slot": {"type": "string", "description": "HH:MM"},
                    "party_size": {"type": "integer"},
                    "special_requests": {"type": "string"}
                },
                "required": ["table_id", "guest_name", "guest_email", "date", "time_slot", "party_size"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_reservation",
            "description": "Cancel an existing reservation by ID",
            "parameters": {
                "type": "object",
                "properties": {
                    "reservation_id": {"type": "integer"}
                },
                "required": ["reservation_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_reservations",
            "description": "List all reservations, optionally filtered by date or status",
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "status": {"type": "string", "enum": ["confirmed", "cancelled"]}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_time_slots",
            "description": "Get all valid reservation time slots",
            "parameters": {"type": "object", "properties": {}, "required": []}
        }
    }
]
```

### HTTP calls (use httpx)

```python
import httpx

BASE_URL = "https://hacketon-18march-api.orcaplatform.ai/restaurant-1/api"
HEADERS = {"X-API-Key": "restaurant-1-key-ghi789"}

async with httpx.AsyncClient() as client:
    # List tables
    r = await client.get(f"{BASE_URL}/tables", headers=HEADERS)
    
    # Check availability
    r = await client.get(f"{BASE_URL}/tables/available", headers=HEADERS, params={
        "date": "2026-03-20",
        "time_slot": "19:30",
        "party_size": 2
    })
    
    # Create reservation
    r = await client.post(f"{BASE_URL}/reservations", headers=HEADERS, json={
        "table_id": 3,
        "guest_name": "John Doe",
        "guest_email": "john@example.com",
        "date": "2026-03-20",
        "time_slot": "19:30",
        "party_size": 2,
        "special_requests": "window seat please"
    })
    
    # Cancel
    r = await client.delete(f"{BASE_URL}/reservations/42", headers=HEADERS)
```

---

## 6. Consumer Agent — What to Build

The consumer receives **user messages** and must:

1. Understand user intent with an LLM
2. Discover available provider agents via `session.available_agents`
3. Route to the right provider using `session.ask_agent()`
4. Synthesize the raw provider response into a friendly reply

### Routing logic (pseudo)

```python
# Build agent list for LLM context
agent_descriptions = "\n".join([
    f"- {a.slug}: {a.name} — {a.description}"
    for a in session.available_agents
])

# Ask LLM: which agent to call and what to ask
# Then: response = session.ask_agent(chosen_slug, refined_question)
# Then: pass response back through LLM to format for user
```

---

## 7. Architecture Diagram

```
User
 │
 ▼
Consumer Agent (port 8001)
 │  session.ask_agent("restaurant-slug", "...")
 ▼
Orca Cloud (orchestration layer)
 │
 ▼
Restaurant Provider Agent (port 8000)
 │  httpx → REST API
 ▼
https://hacketon-18march-api.orcaplatform.ai/restaurant-1/api/
```

---

## 8. Build Priority Order

1. **Provider: check_availability + list_tables** — most called, needed by all other consumers
2. **Provider: create_reservation** — core booking flow
3. **Consumer: routing + friendly reply** — connects everything
4. **Provider: cancel + list_reservations** — full CRUD
5. **Consumer: multi-step flows** (search → pick → book in one turn)
6. **Polish**: loading indicators, error messages, token tracking

---

## 9. Key Rules & Gotchas

- API keys come from `Variables(data.variables).get(...)` — **never hardcode or use os.environ**
- Always call `session.close()` at the end of every message handler
- Provider responses should be **short and structured** — the consumer adds friendliness
- Valid time slots are ONLY: `11:00`, `12:30`, `14:00`, `18:00`, `19:30`, `21:00`
- Dates must be `YYYY-MM-DD` format
- `party_size` must be ≥ 1
- Use `httpx.AsyncClient` (not requests) since the handler is async
- Add `httpx` and `openai` to `requirements.txt`
