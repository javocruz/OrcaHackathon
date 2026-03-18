import json
import logging
from typing import Any, Dict, List

import httpx
from anthropic import AsyncAnthropic
from orca import ChatHistoryHelper, ChatMessage, OrcaHandler, Variables, create_agent_app

logger = logging.getLogger(__name__)

MODEL_NAME = "claude-3-5-haiku-latest"


SYSTEM_MESSAGE = (
    "You are a consumer travel assistant. "
    "You MUST output raw JSON only. "
    "If provider agents are available, choose the best one and produce a single JSON object:\n"
    "{\n"
    '  "action": "ask_agent" | "respond",\n'
    '  "agent_slug": "<slug if action=ask_agent>",\n'
    '  "question": "<question for provider if action=ask_agent>",\n'
    '  "response": "<final user response if action=respond>"\n'
    "}\n"
    "Never add extra keys."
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
        recent = history.get_last_n_messages(6)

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

        if plan.get("action") == "ask_agent":
            slug = plan.get("agent_slug")
            question = plan.get("question")
            if not slug or not question:
                session.stream(json.dumps({"action": "respond", "response": "invalid_plan"}))
                session.close()
                return

            session.loading.start("ask_agent")
            try:
                provider_resp = session.ask_agent(slug, question)
            finally:
                session.loading.end("ask_agent")

            session.stream(
                json.dumps(
                    {
                        "action": "provider_result",
                        "agent_slug": slug,
                        "question": question,
                        "provider_response": provider_resp,
                    }
                )
            )
            session.close()
            return

        response_text = plan.get("response") or "ok"
        session.stream(json.dumps({"action": "respond", "response": response_text}))
        session.close()

    except Exception as e:
        logger.exception("Error processing message")
        session.error("Something went wrong.", exception=e)


app, orca = create_agent_app(
    process_message_func=process_message,
    title="Consumer Agent",
    description="Personal travel assistant with agent delegation",
)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
