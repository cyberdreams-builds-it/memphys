"""Tools for the model to manage its own long-term memory: remember, list, forget."""

from memphys import memory
from memphys.tools.registry import Tool, registry


def remember_fact(args: dict) -> str:
    memory.add_fact(args["fact"])
    return f"Remembered: {args['fact']}"


def list_facts(args: dict) -> str:
    facts = memory.load()
    if not facts:
        return "No facts remembered yet."
    return "\n".join(f"{i}: {f}" for i, f in enumerate(facts))


def forget_fact(args: dict) -> str:
    if memory.remove_fact(args["index"]):
        return f"Forgot fact {args['index']}."
    return f"No fact at index {args['index']}."


registry.register(Tool(
    name="remember_fact",
    description="Save a durable fact about the user or their preferences for future conversations — e.g. their name, a preference, a decision. Use when the user tells you something worth remembering long-term, not for passing chatter.",
    input_schema={
        "type": "object",
        "properties": {
            "fact": {"type": "string", "description": "A single, plain-statement fact, e.g. 'The user prefers morning meetings.'"},
        },
        "required": ["fact"],
    },
    func=remember_fact,
    safe=True,
))

registry.register(Tool(
    name="list_facts",
    description="List all currently remembered facts about the user, each with its index number. Use to check what's stored, or before forgetting one.",
    input_schema={"type": "object", "properties": {}},
    func=list_facts,
    safe=True,
))

registry.register(Tool(
    name="forget_fact",
    description="Remove a remembered fact by its index (as shown by list_facts). Use when the user says a stored fact is wrong or no longer true.",
    input_schema={
        "type": "object",
        "properties": {
            "index": {"type": "integer", "description": "The index of the fact to remove, from list_facts."},
        },
        "required": ["index"],
    },
    func=forget_fact,
    safe=False,  # permanently deletes data — requires confirmation
))
