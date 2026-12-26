"""Search the user's Obsidian vault for notes matching a query."""

from pathlib import Path

from memphys.tools.registry import Tool, registry

from memphys.config import config

VAULT_ROOT = config.vault_path
MAX_RESULTS = 10
SNIPPET_CHARS = 200


def vault_search(args: dict) -> str:
    query = args["query"].lower()
    matches = []

    for path in VAULT_ROOT.rglob("*.md"):
        if ".venv" in path.parts or "node_modules" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        idx = text.lower().find(query)
        if idx == -1:
            continue
        start = max(0, idx - 60)
        snippet = text[start:idx + SNIPPET_CHARS].replace("\n", " ")
        rel = path.relative_to(VAULT_ROOT)
        matches.append(f"- {rel}: ...{snippet}...")
        if len(matches) >= MAX_RESULTS:
            break

    if not matches:
        return f"No notes found containing '{args['query']}'."
    return "\n".join(matches)


registry.register(Tool(
    name="vault_search",
    description="Search the user's Obsidian vault for notes containing a given text query. Use this to answer questions about the user's notes, business, dev, marketing, or personal records.",
    input_schema={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Text to search for in the vault's notes."},
        },
        "required": ["query"],
    },
    func=vault_search,
    safe=True,
))
