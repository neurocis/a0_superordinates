"""Remove a member from a Superordinate Group chat.

Drops the reference to the member from the Group's ``group_members`` list
and removes the Group from the member's ``group_member_of`` back-reference
list. NEVER touches the member's true hierarchy position.

Args (via kwargs):
- ``group`` / ``group_id`` / ``group_name``: the Group's context id or name.
  Required.
- ``member`` / ``member_id`` / ``member_name``: the member's context id or
  name. Required.
"""

from __future__ import annotations

import logging

from agent import AgentContext
from helpers.persist_chat import save_tmp_chat
from helpers.state_monitor_integration import mark_dirty_all
from helpers.tool import Tool, Response

from usr.plugins.a0_superordinates.helpers.groups import is_group

log = logging.getLogger("a0.superordinates.tool_group_remove_member")


def _resolve(ref: str) -> AgentContext | None:
    ref = (ref or "").strip()
    if not ref:
        return None
    ctx = AgentContext.get(ref)
    if ctx:
        return ctx
    for cx in AgentContext.all():
        if cx.name == ref:
            return cx
    return None


class SuperordinateGroupRemoveMember(Tool):
    async def execute(self, **kwargs):
        group_ref = str(
            kwargs.get("group")
            or kwargs.get("group_id")
            or kwargs.get("group_name")
            or ""
        ).strip()
        member_ref = str(
            kwargs.get("member")
            or kwargs.get("member_id")
            or kwargs.get("member_name")
            or kwargs.get("name")
            or kwargs.get("superordinate_id")
            or ""
        ).strip()

        if not group_ref or not member_ref:
            return Response(
                message=(
                    "superordinate_group_remove_member requires both 'group' "
                    "and 'member' arguments (names or context ids)."
                ),
                break_loop=False,
            )

        group_ctx = _resolve(group_ref)
        if not group_ctx or not is_group(group_ctx):
            return Response(
                message=f"'{group_ref}' is not a Group.",
                break_loop=False,
            )

        member_ctx = _resolve(member_ref)
        if not member_ctx:
            return Response(
                message=f"Member '{member_ref}' not found.",
                break_loop=False,
            )

        members = group_ctx.data.get("group_members")
        if not isinstance(members, list):
            members = []
        if member_ctx.id not in members:
            return Response(
                message=(
                    f"'{member_ctx.name}' (`{member_ctx.id}`) is not a member "
                    f"of Group '{group_ctx.name}' (`{group_ctx.id}`)."
                ),
                break_loop=False,
            )

        # Drop the reference from the group. Never touch sup_parent/sup_children.
        group_ctx.data["group_members"] = [m for m in members if m != member_ctx.id]
        join_times = group_ctx.data.get("group_member_join_times")
        if isinstance(join_times, dict):
            join_times.pop(member_ctx.id, None)

        # Remove this group from the member's back-reference list.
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

        # If the group had a facilitator reference pointing at this member,
        # clear it since the member is no longer eligible.
        if group_ctx.data.get("group_facilitator_id") == member_ctx.id:
            group_ctx.data.pop("group_facilitator_id", None)

        save_tmp_chat(group_ctx)
        save_tmp_chat(member_ctx)
        mark_dirty_all(reason="tool_superordinate_group_remove_member")

        log.info(
            "[GROUP_REMOVE_MEMBER tool] group=%s member=%s",
            group_ctx.id, member_ctx.id,
        )
        return Response(
            message=(
                f"Removed '{member_ctx.name}' (`{member_ctx.id}`) from Group "
                f"'{group_ctx.name}' (`{group_ctx.id}`). Member's hierarchy "
                f"position unchanged."
            ),
            break_loop=False,
        )
