"""Tools for recalling past conversations across all prior sessions."""

from memphys import transcript
from memphys.tools.registry import Tool, registry


def search_transcripts(args: dict) -> str:
    return transcript.search(args["query"], max_results=int(args.get("max_results", 6)))


def list_recent_conversations(args: dict) -> str:
    return transcript.list_recent_sessions(limit=int(args.get("limit", 10)))


registry.register(Tool(
    name="search_transcripts",
    description=(
        "Search all past conversation history using keywords — returns full back-and-forth "
        "exchanges with dates/times. Use whenever the user refers to something discussed in an "
        "earlier conversation that isn't already in your recent context."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Keywords or topic to search for in past conversations (e.g. 'Abuja concert', 'shawarma Mabushi')."},
            "max_results": {"type": "integer", "description": "Max matching exchanges to return (default 6)."},
        },
        "required": ["query"],
    },
    func=search_transcripts,
    safe=True,
))

registry.register(Tool(
    name="list_recent_conversations",
    description=(
        "List summaries and timestamps of recent past conversations with the user. "
        "Use when asked 'what have we talked about recently?' or to locate a past session by date."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Number of recent sessions to list (default 10)."},
        },
    },
    func=list_recent_conversations,
    safe=True,
))
