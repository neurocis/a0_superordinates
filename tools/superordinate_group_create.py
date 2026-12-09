"""Create a Superordinate Group chat.

A Group is a special Superordinate context that lets multiple member agents
share context and address each other with `@mentions`. Membership is a
reference only — adding a member does NOT reparent the member in the
hierarchy.

Args (via kwargs):
- ``name``: optional display name for the Group. If omitted, an auto-generated
  room-style name is used (e.g. 'Watercooler', 'Oak Room', 'Boardroom').
- ``parent_id``: optional ctxid of a non-Group superordinate to nest the
  Group under. If omitted, the Group is created at the root. Groups cannot
  be nested inside other Groups.
- ``initial_members``: optional list of ctxids (or a comma/space separated
  string) to add as initial members. Groups cannot be added as members of
  other Groups.
- ``default_addressee_mode``: optional ``"explicit"`` (default) or ``"all"``.
  Controls how plain messages (no ``@mentions``, no addressees) are
  dispatched. ``"explicit"`` makes them announcement-only; ``"all"`` prompts
  every member.

Returns the new Group's ctxid, name, and any member attachment errors.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from agent import AgentContext
from helpers import guids
from helpers.persist_chat import save_tmp_chat
from helpers.state_monitor_integration import mark_dirty_all
from helpers.tool import Tool, Response

from usr.plugins.a0_superordinates.helpers.groups import (
    GROUP_KIND,
    is_group,
)
from usr.plugins.a0_superordinates.api.superordinate_group_create import (
    _attach_member,
    _now_iso,
)

log = logging.getLogger("a0.superordinates.tool_group_create")

# Reused from the UI's auto-name pool. Kept flat here so we don't take a
# hard dependency on the frontend CSV loader; new names can be added either
# place and the other is unaffected.
_ROOM_NAME_POOL = [
    "Watercooler",
    "Oak Room",
    "Boardroom",
    "Lounge",
    "Atrium",
    "Mezzanine",
    "Garden",
    "Patio",
    "Cabana",
    "Pavilion",
    "Loft",
    "Studio",
    "Workshop",
    "Observatory",
    "Library",
    "Conservatory",
    "Parlor",
    "Salon",
    "Pergola",
    "Belvedere",
]


def _as_list(value: Any) -> list[str]:
    """Accept a list or a comma/space separated string of ctxids."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        parts = [p.strip() for p in value.replace(",", " ").split()]
        return [p for p in parts if p]
    return []


def _auto_name() -> str:
    """Pick the first unused room-pool name; fall back to numbered variant."""
    from usr.plugins.a0_superordinates.helpers.name_registry import name_exists
    for candidate in _ROOM_NAME_POOL:
        if not name_exists(candidate):
            return candidate
    base = _ROOM_NAME_POOL[0]
    n = 2
    while name_exists(f"{base} {n}"):
        n += 1
    return f"{base} {n}"


class SuperordinateGroupCreate(Tool):
    async def execute(self, **kwargs):
        name = str(kwargs.get("name") or "").strip() or _auto_name()
        parent_id = str(kwargs.get("parent_id") or "").strip() or None
        initial_members = _as_list(kwargs.get("initial_members"))
        mode = str(kwargs.get("default_addressee_mode") or "explicit").strip().lower()
        if mode not in {"explicit", "all"}:
            mode = "explicit"

        # Resolve and validate parent
        parent_ctx = None
        if parent_id:
            parent_ctx = AgentContext.get(parent_id)
            if not parent_ctx:
                return Response(
                    message=f"Parent context '{parent_id}' not found.",
                    break_loop=False,
                )
            if is_group(parent_ctx):
                return Response(
                    message=(
                        f"Cannot nest Group under '{parent_ctx.name}' "
                        f"({parent_ctx.id}) — Groups cannot contain Groups."
                    ),
                    break_loop=False,
                )

        # Create the Group context
        new_ctxid = guids.generate_id()
        new_ctx = AgentContext.get_or_create(new_ctxid)
        if not new_ctx:
            return Response(
                message="Failed to create Group context.",
                break_loop=False,
            )

        new_ctx.name = name
        new_ctx.data["chat_rename_manual_lock"] = True
        new_ctx.data["node_kind"] = GROUP_KIND
        new_ctx.data["group_version"] = 1
        new_ctx.data["group_created_at"] = _now_iso()
        new_ctx.data["group_default_addressee_mode"] = mode
        new_ctx.data["group_member_join_times"] = {}
        new_ctx.data["group_members"] = []
        new_ctx.data["sup_children"] = []

        if parent_ctx:
            new_ctx.data["sup_parent"] = parent_ctx.id
            siblings = parent_ctx.data.get("sup_children") or []
            siblings = [
                c for c in siblings
                if (c.get("ctxid") if isinstance(c, dict) else c) != new_ctxid
            ]
            siblings.append({"ctxid": new_ctxid, "name": name})
            parent_ctx.data["sup_children"] = siblings
            save_tmp_chat(parent_ctx)

        save_tmp_chat(new_ctx)

        # Attach any initial members
        added: list[str] = []
        errors: list[dict] = []

        # A minimal shim so _attach_member's handler.use_context fallback works.
        class _Shim:
            def use_context(self, ctxid, create_if_not_exists=False):
                return AgentContext.get(ctxid)

        shim = _Shim()
        for member_id in initial_members:
            err = _attach_member(shim, new_ctx, member_id)
            if err:
                errors.append({"member_id": member_id, "error": err})
            else:
                added.append(member_id)

        save_tmp_chat(new_ctx)
        mark_dirty_all(reason="tool_superordinate_group_create")

        log.info(
            "[GROUP_CREATE tool] group=%s name=%s parent=%s mode=%s members=%s errors=%s",
            new_ctxid, name, parent_id, mode, added, errors,
        )

        parts = [
            f"Created Group '{name}' (`{new_ctxid}`).",
            f"Default addressee mode: `{mode}`.",
        ]
        if parent_id:
            parts.append(f"Nested under parent `{parent_id}`.")
        if added:
            parts.append(f"Members added: {', '.join(added)}.")
        if errors:
            lines = [f"- `{e['member_id']}`: {e['error']}" for e in errors]
            parts.append("Member errors:\n" + "\n".join(lines))

        return Response(message="\n".join(parts), break_loop=False)
