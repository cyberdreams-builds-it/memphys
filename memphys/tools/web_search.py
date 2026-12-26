"""Web research via the Tavily API — free tier, no card required, built for
AI agent tool-calling (returns a synthesized answer plus sources, not raw
search-result HTML to parse)."""

from memphys.config import config
from memphys.tools.registry import Tool, registry

_client = None


def web_search(args: dict) -> str:
    global _client
    if not config.tavily_api_key:
        return "Web search isn't configured yet — TAVILY_API_KEY is missing from .env."

    if _client is None:
        from tavily import TavilyClient
        _client = TavilyClient(api_key=config.tavily_api_key)

    response = _client.search(args["query"], max_results=5, include_answer=True)
    results = response.get("results", [])
    if not results:
        return f"No web results found for '{args['query']}'."

    lines = []
    answer = response.get("answer")
    if answer:
        lines.append(f"Summary: {answer}\n")
    for r in results:
        lines.append(f"- {r.get('title')}: {r.get('url')}\n  {r.get('content', '')[:200]}")
    return "\n".join(lines)


registry.register(Tool(
    name="web_search",
    description="Search the web for current information. Use this for quick lookups, facts, or research the user asks for that isn't in their notes.",
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The search query."},
        },
        "required": ["query"],
    },
    func=web_search,
    safe=True,
))
