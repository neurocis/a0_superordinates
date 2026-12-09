"""Close (retire) a Superordinate Group chat.

Follows the same close-chat semantics as ``superordinate_retire``:
- If the Group is a normal (live) chat, it is moved under the configured
  closed-entities folder, created at root if missing. Members are dropped
  from the Group's ``group_members`` reference list, and the Group is also
  removed from each member's ``group_member_of`` back-reference list.
  Members' true hierarchy positions are NEVER touched.
- If the Group is already under the closed-entities folder, it is
  permanently deleted.

Args (via kwargs):
- ``group`` / ``group_id`` / ``group_name``: the Group's context id or name.
  Required.
- ``name``: alternate alias for the group name.
"""

from __future__ import annotations

import logging
from typing import Any

from agent import AgentContext
from helpers.persist_chat import save_tmp_chat
from helpers.state_monitor_integration import mark_dirty_all
from helpers.tool import Tool, Response

from usr.plugins.a0_superordinates.helpers.groups import is_group
from usr.plugins.a0_superordinates.tools.superordinate_retire import (
    SuperordinateRetire,
)

log = logging.getLogger("a0.superordinates.tool_group_close")


def _resolve_group(group_ref: str) -> AgentContext | None:
    """Resolve a Group by ctxid or name. Returns None if not found."""
    ref = (group_ref or "").strip()
    if not ref:
        return None
    ctx = AgentContext.get(ref)
    if ctx and is_group(ctx):
        return ctx
    # Fall back to name lookup.
    for cx in AgentContext.all():
        if cx.name == ref and is_group(cx):
            return cx
    return None


def _detach_members(group_ctx: AgentContext) -> list[str]:
    """Drop membership references for all members of ``group_ctx``.

    Returns the list of detached member ctxids. Does NOT touch any member's
    hierarchy position.
    """
    members = group_ctx.data.get("group_members") or []
    if not isinstance(members, list):
        members = []
    detached: list[str] = []
    for member_id in list(members):
        member_ctx = AgentContext.get(member_id)
        if not member_ctx:
            continue
        back = member_ctx.data.get("group_member_of")
        if isinstance(back, str):
            back = [back] if back else []
        if isinstance(back, list):
            back = [g for g in back if g != group_ctx.id]
            if back:
                member_ctx.data["group_member_of"] = back
            else:
                member_ctx.data.pop("group_member_of", None)
                member_ctx.data.pop("group_joined_at", None)
        save_tmp_chat(member_ctx)
        detached.append(member_id)

    group_ctx.data["group_members"] = []
    join_times = group_ctx.data.get("group_member_join_times")
    if isinstance(join_times, dict):
        group_ctx.data["group_member_join_times"] = {}
    return detached


class SuperordinateGroupClose(Tool):
    async def execute(self, **kwargs):
        ref = (
            kwargs.get("group")
            or kwargs.get("group_id")
            or kwargs.get("group_name")
            or kwargs.get("name")
            or kwargs.get("superordinate_id")
            or ""
        )
        ref = str(ref).strip()
        if not ref:
            return Response(
                message=(
                    "superordinate_group_close requires a 'group' argument "
                    "(the Group's context id or name)."
                ),
                break_loop=False,
            )

        group_ctx = _resolve_group(ref)
        if not group_ctx:
            return Response(
                message=f"No Group found matching '{ref}'.",
                break_loop=False,
            )

        group_id = group_ctx.id
        group_name = group_ctx.name

        # Detach members first so the retire step does not leave dangling
        # back-references on member contexts.
        detached = _detach_members(group_ctx)
        save_tmp_chat(group_ctx)
        mark_dirty_all(reason="tool_superordinate_group_close_detach")

        # Delegate the close/move-to-folder/delete flow to superordinate_retire,
        # which mirrors the sidebar X-button behavior.
        retire = SuperordinateRetire(self.agent, "superordinate_group_close", {}, "", None)
        retire.args = {"superordinate_id": group_id}
        try:
            retire_response = await retire.execute(superordinate_id=group_id)
        except Exception as exc:
            log.exception("Group close delegate retire failed for %s: %s", group_id, exc)
            return Response(
                message=f"Group '{group_name}' ({group_id}) membership detached, "
                        f"but retire failed: {exc}",
                break_loop=False,
            )

        retire_msg = getattr(retire_response, "message", "") or ""
        parts = [f"Closed Group '{group_name}' (`{group_id}`)."]
        if detached:
            parts.append(
                f"Detached {len(detached)} member reference(s): "
                + ", ".join(detached) + "."
            )
        if retire_msg:
            parts.append(retire_msg.strip())

        log.info(
            "[GROUP_CLOSE tool] group=%s name=%s detached=%s",
            group_id, group_name, detached,
        )
        return Response(message="\n".join(parts), break_loop=False)
