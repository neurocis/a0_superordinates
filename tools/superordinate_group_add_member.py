"""Add a member to a Superordinate Group chat.

Membership is a reference only — the member's position in the agent
hierarchy (``sup_parent`` / ``sup_children``) is NEVER touched. A member
keeps its real place in the tree while also participating in one or more
Groups. Groups cannot be members of other Groups.

Args (via kwargs):
- ``group`` / ``group_id`` / ``group_name``: the Group's context id or name.
  Required.
- ``member`` / ``member_id`` / ``member_name``: the member's context id or
  name. Required. May also be passed as ``name`` / ``superordinate_id`` when
  only one of the two refs is a group.
"""

from __future__ import annotations

import logging

from agent import AgentContext
from helpers.persist_chat import save_tmp_chat
from helpers.state_monitor_integration import mark_dirty_all
from helpers.tool import Tool, Response

from usr.plugins.a0_superordinates.helpers.groups import is_group
from usr.plugins.a0_superordinates.api.superordinate_group_create import (
    _attach_member,
)

log = logging.getLogger("a0.superordinates.tool_group_add_member")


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


class SuperordinateGroupAddMember(Tool):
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
                    "superordinate_group_add_member requires both 'group' and "
                    "'member' arguments (names or context ids)."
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

        # Idempotency: already a member -> short-circuit success.
        members = group_ctx.data.get("group_members") or []
        if member_ctx.id in members:
            return Response(
                message=(
                    f"'{member_ctx.name}' (`{member_ctx.id}`) is already a "
                    f"member of Group '{group_ctx.name}' (`{group_ctx.id}`)."
                ),
                break_loop=False,
            )

        class _Shim:
            def use_context(self, ctxid, create_if_not_exists=False):
                return AgentContext.get(ctxid)

        shim = _Shim()
        err = _attach_member(shim, group_ctx, member_ctx.id)
        if err:
            return Response(
                message=f"Could not add '{member_ctx.name}' to Group "
                        f"'{group_ctx.name}': {err}",
                break_loop=False,
            )

        save_tmp_chat(group_ctx)
        mark_dirty_all(reason="tool_superordinate_group_add_member")

        log.info(
            "[GROUP_ADD_MEMBER tool] group=%s member=%s",
            group_ctx.id, member_ctx.id,
        )
        return Response(
            message=(
                f"Added '{member_ctx.name}' (`{member_ctx.id}`) to Group "
                f"'{group_ctx.name}' (`{group_ctx.id}`). Membership is a "
                f"reference; hierarchy position unchanged."
            ),
            break_loop=False,
        )
