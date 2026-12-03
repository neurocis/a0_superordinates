"""Add an existing superordinate as a member of a Group chat."""

from __future__ import annotations

import logging

from agent import AgentContext
from helpers.api import ApiHandler, Request, Response
from helpers.persist_chat import save_tmp_chat
from usr.plugins.a0_superordinates.helpers.groups import is_group
from usr.plugins.a0_superordinates.api.superordinate_group_create import _attach_member

log = logging.getLogger("a0.superordinates.group_add_member")


class SuperordinateGroupAddMember(ApiHandler):

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["POST"]

    async def process(self, input: dict, request: Request) -> dict | Response:
        group_id = (input.get("group_id") or "").strip()
        member_id = (input.get("member_id") or "").strip()
        if not group_id or not member_id:
            return {"ok": False, "error": "group_id and member_id are required"}

        group_ctx = AgentContext.get(group_id) or self.use_context(group_id, create_if_not_exists=False)
        if not group_ctx or not is_group(group_ctx):
            return {"ok": False, "error": f"'{group_id}' is not a Group"}

        err = _attach_member(self, group_ctx, member_id)
        if err:
            return {"ok": False, "error": err}

        save_tmp_chat(group_ctx)

        from helpers.state_monitor_integration import mark_dirty_all
        mark_dirty_all(reason="superordinate_group_add_member")

        log.info("[GROUP_ADD] group=%s member=%s", group_id, member_id)
        return {"ok": True, "group_id": group_id, "member_id": member_id}
