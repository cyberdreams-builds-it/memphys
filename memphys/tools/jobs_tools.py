"""Tools for the model to manage and use recurring-task priming ("jobs")."""

from memphys import jobs
from memphys.tools.registry import Tool, registry


def list_jobs(args: dict) -> str:
    all_jobs = jobs.load()
    if not all_jobs:
        return "No jobs defined yet."
    return "\n".join(f"{name}: {j['description']} (notes: {', '.join(j['notes'])})" for name, j in all_jobs.items())


def define_job(args: dict) -> str:
    jobs.define_job(args["name"], args["description"], args["notes"])
    return f"Defined job '{args['name']}' — will prime on {len(args['notes'])} note(s)."


def prime_job(args: dict) -> str:
    return jobs.read_job_notes(args["name"])


registry.register(Tool(
    name="list_jobs",
    description="List all defined recurring-task jobs, each with the vault notes it primes on. Use to check what's available before deciding whether a task matches one.",
    input_schema={"type": "object", "properties": {}},
    func=list_jobs,
    safe=True,
))

registry.register(Tool(
    name="define_job",
    description="Teach a new recurring task: a name, a description of when it applies, and the vault note paths (relative to the vault root) to read before doing it. Use when the user teaches you a repeated workflow, e.g. 'before you write a marketing email, always check my copywriting and campaign notes.'",
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Short job name, e.g. 'marketing_email'."},
            "description": {"type": "string", "description": "When this job applies, e.g. 'Writing a marketing email or campaign copy.'"},
            "notes": {"type": "array", "items": {"type": "string"}, "description": "Vault-relative note paths to preload, e.g. ['marketing/content/content.md']."},
        },
        "required": ["name", "description", "notes"],
    },
    func=define_job,
    safe=True,
))

registry.register(Tool(
    name="prime_job",
    description="Read the vault notes associated with a defined job, to prime yourself before doing that kind of task. Call this before starting work that matches a known job (check list_jobs first if unsure).",
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The job name, from list_jobs."},
        },
        "required": ["name"],
    },
    func=prime_job,
    safe=True,
))
