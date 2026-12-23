"""Fresh JSON schemas for the standalone Hermes memory-provider tools."""

from __future__ import annotations

from .handoff_transcript import JsonValue as Json


def tool_schemas() -> list[dict[str, Json]]:
    title: dict[str, Json] = {"type": "string", "minLength": 1, "maxLength": 200}
    return [
        {
            "name": "birkin_memory_remember",
            "description": "Create a durable local note without overwriting an existing title.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": title,
                    "body": {"type": "string", "minLength": 1, "maxLength": 50000},
                },
                "required": ["title", "body"],
                "additionalProperties": False,
            },
        },
        {
            "name": "birkin_memory_forget",
            "description": "Archive one exact note (never delete); protected notes and the archive cap still apply.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string", "minLength": 1,
                             "description": "Exact key, vault-relative path or stored title; no fuzzy matching."},
                    "reason": {"type": "string", "maxLength": 500, "default": ""},
                    "confirm": {"type": "boolean", "default": False,
                                "description": "False previews; true archives now."},
                },
                "required": ["note"],
                "additionalProperties": False,
            },
        },
        {
            "name": "birkin_memory_restore",
            "description": "Restore one exact archived note to inbox or a complete target zone; preview by default.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note": {"type": "string", "minLength": 1},
                    "zone": {"type": "string", "minLength": 1, "default": "inbox"},
                    "confirm": {"type": "boolean", "default": False,
                                "description": "False previews; true restores now."},
                },
                "required": ["note"],
                "additionalProperties": False,
            },
        },
        {
            "name": "birkin_memory_search",
            "description": "Recall local notes by multilingual lexical keywords.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 500},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                    "labels": {
                        "type": ["array", "null"],
                        "items": {"type": "string", "minLength": 1},
                        "description": "Require every namespace:value label (AND); null or [] leaves recall unfiltered.",
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
        {
            "name": "birkin_memory_index",
            "description": "Read the complete resident INDEX or expand one complete topic.",
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": ["string", "null"]}},
                "additionalProperties": False,
            },
        },
        {
            "name": "birkin_memory_index_register",
            "description": (
                "Add one trigger -> document route to the always-loaded INDEX. "
                "Registration is additive and idempotent; a new note is not routed "
                "automatically. The first registration enables the INDEX when it is "
                "off, and there is no tool to turn it off: from then on automatic "
                "recall returns only documents whose trigger matches the task, and "
                "unrouted notes are found with birkin_memory_search."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "trigger": {"type": "string", "minLength": 1, "maxLength": 200},
                    "document": {
                        "type": "string", "minLength": 1, "maxLength": 500,
                        "description": "Vault-relative path or note slug.",
                    },
                    "max_tokens": {"type": ["integer", "null"], "minimum": 1},
                },
                "required": ["trigger", "document"],
                "additionalProperties": False,
            },
        },
        {
            "name": "birkin_memory_get_note",
            "description": "Read a local note by title/slug, exact indexed vault-relative path or registered INDEX path.",
            "parameters": {
                "type": "object",
                "properties": {"title": {"type": "string", "minLength": 1}},
                "required": ["title"],
                "additionalProperties": False,
            },
        },
    ]
