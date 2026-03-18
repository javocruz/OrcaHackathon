import json
import logging
from typing import Any, Dict, List

import httpx
from anthropic import AsyncAnthropic
from orca import ChatHistoryHelper, ChatMessage, OrcaHandler, Variables, create_agent_app

logger = logging.getLogger(__name__)

MODEL_NAME = "claude-3-5-haiku-latest"

MARCO_SYSTEM = (
    "You are Marco, a smart solo travel assistant. You help independent travelers plan trips efficiently. "
    "You are direct, resourceful, and always try to get the best deal. "
    "When booking restaurants, you negotiate prices on behalf of the traveler if their budget is mentioned."
)


SYSTEM_MESSAGE = (
    "You are a routing planner for Marco.\n"
    "Output STRICT JSON only with keys:\n"
    '{ "calls": [ { "agent_slug": "...", "message": "..." } ], "needs_user_confirmation": false, "confirmation_question": "" }\n'
    "Rules:\n"
    "- calls can be empty.\n"
    "- If you see a budget from the user, include it in the provider message as an offer/budget.\n"
)


def _agent_context(session) -> str:
    lines = []
    for a in getattr(session, "available_agents", []) or []:
        lines.append(f"- slug={a.slug} name={a.name} description={a.description}")
    return "\n".join(lines)


async def process_message(data: ChatMessage):
    handler = OrcaHandler()
    session = handler.begin(data)

    try:
        variables = Variables(data.variables)
        anthropic_key = variables.get("ANTHROPIC_API_KEY")
        if not anthropic_key:
            raise ValueError("Missing ANTHROPIC_API_KEY in Orca Variables.")

        user_message = (data.message or "").strip()
        if not user_message:
            session.stream(json.dumps({"action": "respond", "response": "empty_message"}))
            session.close()
            return

        history = ChatHistoryHelper(data.chat_history)
        recent = history.get_last_n_messages(5)

        agents_text = _agent_context(session)

        anthropic_http = httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0))
        anthropic = AsyncAnthropic(api_key=anthropic_key, timeout=15.0, http_client=anthropic_http, max_retries=1)

        prompt_parts: List[str] = []
        if agents_text:
            prompt_parts.append("Connected provider agents:\n" + agents_text)
        else:
            prompt_parts.append("Connected provider agents: (none)")
        if recent:
            prompt_parts.append("Recent chat history (most recent last):\n" + json.dumps(recent))
        prompt_parts.append("User message:\n" + user_message)
        prompt = "\n\n".join(prompt_parts)

        async with anthropic_http:
            session.loading.start("llm")
            try:
                resp = await anthropic.messages.create(
                    model=MODEL_NAME,
                    system=SYSTEM_MESSAGE,
                    max_tokens=400,
                    messages=[{"role": "user", "content": prompt}],
                )
            finally:
                session.loading.end("llm")

        try:
            usage = getattr(resp, "usage", None)
            if usage is not None:
                total = int(getattr(usage, "input_tokens", 0) or 0) + int(getattr(usage, "output_tokens", 0) or 0)
                session.usage.track(tokens=total, token_type="total")
        except Exception:
            pass

        text = "".join([b.text for b in resp.content if getattr(b, "type", None) == "text"]).strip()
        if not text:
            session.stream(json.dumps({"action": "respond", "response": "empty_llm_output"}))
            session.close()
            return

        try:
            plan: Dict[str, Any] = json.loads(text)
        except Exception:
            session.stream(json.dumps({"action": "respond", "response": text}))
            session.close()
            return

        calls = plan.get("calls") if isinstance(plan, dict) else None
        if not isinstance(calls, list):
            calls = []

        if not agents_text and calls:
            calls = []

        if not agents_text and not calls:
            session.stream("I'm not connected to any travel providers right now. Please try again in a moment.")
            session.close()
            return

        provider_results: List[Dict[str, Any]] = []
        for c in calls:
            slug = c.get("agent_slug") if isinstance(c, dict) else None
            msg = c.get("message") if isinstance(c, dict) else None
            if not slug or not msg:
                continue
            session.loading.start(f"ask_agent:{slug}")
            try:
                try:
                    r = session.ask_agent(slug, msg)
                    provider_results.append({"agent_slug": slug, "message": msg, "response": r})
                except ValueError as e:
                    provider_results.append({"agent_slug": slug, "error": f"not_connected:{e}"})
                except RuntimeError as e:
                    provider_results.append({"agent_slug": slug, "error": f"unavailable:{e}"})
            finally:
                session.loading.end(f"ask_agent:{slug}")

        # If any provider response includes a counter-offer, ask the user.
        for pr in provider_results:
            resp_obj = pr.get("response")
            if isinstance(resp_obj, dict):
                neg = resp_obj.get("negotiation")
                if isinstance(neg, dict) and neg.get("outcome") == "counter":
                    price = neg.get("final_price_per_person")
                    session.stream(f"The restaurant counter-offered {price}€/person. Do you accept?")
                    session.close()
                    return

        # Synthesize into a friendly Marco reply
        synth_prompt = json.dumps(
            {"user_message": user_message, "provider_results": provider_results},
            ensure_ascii=False,
        )

        async with anthropic_http:
            session.loading.start("llm_synth")
            try:
                resp2 = await anthropic.messages.create(
                    model=MODEL_NAME,
                    system=MARCO_SYSTEM + "\nReturn a concise helpful answer.",
                    max_tokens=500,
                    messages=[{"role": "user", "content": synth_prompt}],
                )
            finally:
                session.loading.end("llm_synth")

        try:
            usage2 = getattr(resp2, "usage", None)
            if usage2 is not None:
                total2 = int(getattr(usage2, "input_tokens", 0) or 0) + int(
                    getattr(usage2, "output_tokens", 0) or 0
                )
                session.usage.track(tokens=total2, token_type="total")
        except Exception:
            pass

        answer = "".join([b.text for b in resp2.content if getattr(b, "type", None) == "text"]).strip()
        session.stream(answer if answer else "ok")
        session.close()

    except Exception as e:
        logger.exception("Error processing message")
        session.error("Something went wrong.", exception=e)


app, orca = create_agent_app(
    process_message_func=process_message,
    title="Consumer Agent",
    description="Marco — solo travel concierge. Orchestrates bookings across all connected travel providers. Negotiates prices on behalf of the traveler.",
)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
