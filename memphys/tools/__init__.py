"""Tool registry package. Import tools here so registration runs on import."""

from memphys.tools.registry import registry
from memphys.tools import (  # noqa: F401  (registers tools)
    app_control,
    board_tools,
    browser_tools,
    calendar_tools,
    daily_note_tools,
    jobs_tools,
    laptop_files,
    memory_tools,
    system_tools,
    tasks,
    transcript_tools,
    vault_search,
    vault_write,
    vision_tools,
    web_search,
)

__all__ = ["registry"]
