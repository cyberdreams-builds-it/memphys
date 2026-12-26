"""Tools for reading and creating Google Calendar events.

Listing is read-only and safe. Creating an event is a binding commitment on
the user's real calendar — gated behind Tier 6's confirmation gate.
"""

import datetime

from memphys import calendar_google
from memphys.tools.registry import Tool, registry


def list_events(args: dict) -> str:
    service = calendar_google.get_service()
    max_results = args.get("max_results", 10)
    now = datetime.datetime.utcnow().isoformat() + "Z"
    events_result = service.events().list(
        calendarId="primary", timeMin=now, maxResults=max_results,
        singleEvents=True, orderBy="startTime",
    ).execute()
    events = events_result.get("items", [])
    if not events:
        return "No upcoming events found."
    lines = []
    for e in events:
        start = e["start"].get("dateTime", e["start"].get("date"))
        lines.append(f"- {e.get('summary', '(no title)')}: {start} (id: {e['id']})")
    return "\n".join(lines)


def create_event(args: dict) -> str:
    service = calendar_google.get_service()
    event = {
        "summary": args["summary"],
        "start": {"dateTime": args["start"], "timeZone": args["timezone"]},
        "end": {"dateTime": args["end"], "timeZone": args["timezone"]},
    }
    if args.get("description"):
        event["description"] = args["description"]
    created = service.events().insert(calendarId="primary", body=event).execute()
    return f"Created event '{args['summary']}' at {args['start']} (id: {created['id']})."


registry.register(Tool(
    name="list_calendar_events",
    description="List the user's upcoming Google Calendar events. Use to check what's scheduled before answering questions about their availability or plans.",
    input_schema={
        "type": "object",
        "properties": {
            "max_results": {"type": "integer", "description": "Max events to return, default 10."},
        },
    },
    func=list_events,
    safe=True,
))

registry.register(Tool(
    name="create_calendar_event",
    description="Create a new event on the user's Google Calendar. Confirm the exact date, time, and timezone with the user before calling this — it's a real, binding commitment on their calendar.",
    input_schema={
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "Event title."},
            "start": {"type": "string", "description": "ISO 8601 start datetime, e.g. '2026-08-25T14:00:00'."},
            "end": {"type": "string", "description": "ISO 8601 end datetime."},
            "timezone": {"type": "string", "description": "IANA timezone, e.g. 'America/New_York'. Ask the user if unknown — never guess."},
            "description": {"type": "string", "description": "Optional event description."},
        },
        "required": ["summary", "start", "end", "timezone"],
    },
    func=create_event,
    safe=False,  # binding calendar commitment — confirmation gate applies
))
