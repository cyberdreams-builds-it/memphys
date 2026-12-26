"""Write access to the vault: create new notes, edit/append to existing
ones, and archive stale ones — following the vault's own conventions
(CLAUDE.md at the vault root): every folder's index note lists its children,
updated whenever a note is added; nothing gets deleted outright, just moved
to archive/.

create_note is additive and safe (a new file, nothing existing is touched).
edit_note and archive_note touch existing content, so they're gated —
Tier 6's confirmation gate stops and asks before either runs.
"""

from pathlib import Path

from memphys.tools.registry import Tool, registry

from memphys.config import config

VAULT_ROOT = config.vault_path


def _index_note_path(note_path: Path) -> Path:
    """The index note for note_path's containing folder, per vault convention (folder/folder.md)."""
    folder = note_path.parent
    return folder / f"{folder.name}.md"


def _update_index(note_path: Path, description: str) -> str:
    """Best-effort: list the new note in its folder's index note. Never raises —
    a missing/unusual index note just means no auto-update, not a failure."""
    idx_path = _index_note_path(note_path)
    if not idx_path.exists():
        return f" (Heads up: no index note at {idx_path.relative_to(VAULT_ROOT)} to list it in.)"

    text = idx_path.read_text(encoding="utf-8")
    if "## Contents" not in text:
        return f" (Heads up: {idx_path.relative_to(VAULT_ROOT)} has no '## Contents' section to list it in.)"

    stem = note_path.stem
    link = f"[[{stem}|{stem}]]"
    if link in text:
        return ""

    before, marker, after = text.partition("## Contents")
    after_lines = [line for line in after.split("\n") if "empty —" not in line and "empty -" not in line]
    insert_at = 0
    while insert_at < len(after_lines) and after_lines[insert_at].strip() == "":
        insert_at += 1
    after_lines.insert(insert_at, f"- {link} — {description}")
    idx_path.write_text(before + marker + "\n".join(after_lines), encoding="utf-8")
    return f" Listed in {idx_path.relative_to(VAULT_ROOT)}."


def create_note(args: dict) -> str:
    vault_path = args["vault_path"]
    if not vault_path.endswith(".md"):
        return "vault_path must end in .md"

    path = VAULT_ROOT / vault_path
    if path.exists():
        return f"A note already exists at '{vault_path}'. Use edit_note to modify it instead."

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(args["content"], encoding="utf-8")
    index_note = _update_index(path, args.get("description", ""))
    return f"Created {vault_path}.{index_note}"


def edit_note(args: dict) -> str:
    path = VAULT_ROOT / args["vault_path"]
    if not path.exists():
        return f"No note at '{args['vault_path']}' — use create_note for a new one."

    mode = args.get("mode", "append")
    if mode == "append":
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + args["content"])
        return f"Appended to {args['vault_path']}."
    elif mode == "overwrite":
        path.write_text(args["content"], encoding="utf-8")
        return f"Overwrote {args['vault_path']}."
    return "mode must be 'append' or 'overwrite'."


def archive_note(args: dict) -> str:
    src = VAULT_ROOT / args["vault_path"]
    if not src.exists():
        return f"No note at '{args['vault_path']}'."

    dest = VAULT_ROOT / "archive" / src.name
    if dest.exists():
        return f"A file named {src.name} already exists in archive/ — rename before archiving."
    dest.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dest)
    return f"Moved {args['vault_path']} to archive/{src.name}."


registry.register(Tool(
    name="create_note",
    description=(
        "Create a brand-new note in the vault at a given path, e.g. '00 inbox/fox story.md' or "
        "'personal/stories/fox story.md'. Decide the right location per the vault's own filing rules: "
        "raw/unsorted material goes in '00 inbox/', durable topical content in the relevant functional "
        "folder (business/dev/marketing/personal), chronological entries in daily notes. Include a "
        "one-line description so it can be listed in the folder's index note."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "vault_path": {"type": "string", "description": "Path relative to the vault root, ending in .md, e.g. '00 inbox/fox story.md'."},
            "content": {"type": "string", "description": "Full markdown content for the new note."},
            "description": {"type": "string", "description": "One-line description for the folder's index note."},
        },
        "required": ["vault_path", "content", "description"],
    },
    func=create_note,
    safe=True,
))

registry.register(Tool(
    name="edit_note",
    description="Append to or overwrite an EXISTING note in the vault. Use append for adding content, overwrite only when the user explicitly wants the note replaced.",
    input_schema={
        "type": "object",
        "properties": {
            "vault_path": {"type": "string", "description": "Path relative to the vault root of the existing note."},
            "content": {"type": "string", "description": "Content to append, or the full replacement content if mode is overwrite."},
            "mode": {"type": "string", "enum": ["append", "overwrite"], "description": "Defaults to append."},
        },
        "required": ["vault_path", "content"],
    },
    func=edit_note,
    safe=False,  # modifies existing data — confirmation gate applies
))

registry.register(Tool(
    name="archive_note",
    description="Move a stale or completed note to archive/, per the vault's rule of archiving instead of deleting. Use when the user wants something moved out of an active folder.",
    input_schema={
        "type": "object",
        "properties": {
            "vault_path": {"type": "string", "description": "Path relative to the vault root of the note to archive."},
        },
        "required": ["vault_path"],
    },
    func=archive_note,
    safe=False,  # moves existing data — confirmation gate applies
))
