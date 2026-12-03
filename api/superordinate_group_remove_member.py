"""Remove a member from a Group chat and reparent it (default: to root)."""

from __future__ import annotations

import logging

from agent import AgentContext
from helpers.api import ApiHandler, Request, Response
from helpers.persist_chat import save_tmp_chat
from usr.plugins.a0_superordinates.helpers.groups import is_group

log = logging.getLogger("a0.superordinates.group_remove_member")


class SuperordinateGroupRemoveMember(ApiHandler):

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["POST"]

    async def process(self, input: dict, request: Request) -> dict | Response:
        group_id = (input.get("group_id") or "").strip()
        member_id = (input.get("member_id") or "").strip()
        new_parent_id = (input.get("new_parent_id") or "").strip() or None
        if not group_id or not member_id:
            return {"ok": False, "error": "group_id and member_id are required"}

        group_ctx = AgentContext.get(group_id) or self.use_context(group_id, create_if_not_exists=False)
        if not group_ctx or not is_group(group_ctx):
            return {"ok": False, "error": f"'{group_id}' is not a Group"}

        member_ctx = AgentContext.get(member_id) or self.use_context(member_id, create_if_not_exists=False)
        if not member_ctx:
            return {"ok": False, "error": f"Member '{member_id}' not found"}

        cur_parent = str((member_ctx.data or {}).get("sup_parent") or "").strip()
        if cur_parent != group_id:
            return {"ok": False, "error": f"'{member_id}' is not a member of Group '{group_id}'"}

        # Detach from group
        kids = group_ctx.data.get("sup_children") or []
        group_ctx.data["sup_children"] = [c for c in kids if (c.get("ctxid") if isinstance(c, dict) else c) != member_id]
        join_times = group_ctx.data.get("group_member_join_times") or {}
        if isinstance(join_times, dict):
            join_times.pop(member_id, None)
        member_ctx.data.pop("group_member_of", None)
        member_ctx.data.pop("group_joined_at", None)

        # Reparent: to new_parent_id or to root
        if new_parent_id:
            new_parent = AgentContext.get(new_parent_id) or self.use_context(new_parent_id, create_if_not_exists=False)
            if not new_parent:
                return {"ok": False, "error": f"Parent '{new_parent_id}' not found"}
            member_ctx.data["sup_parent"] = new_parent.id
            nkids = new_parent.data.get("sup_children") or []
            nkids = [c for c in nkids if (c.get("ctxid") if isinstance(c, dict) else c) != member_id]
            nkids.append({"ctxid": member_id, "name": member_ctx.name or member_id})
            new_parent.data["sup_children"] = nkids
            save_tmp_chat(new_parent)
        else:
            member_ctx.data.pop("sup_parent", None)

        save_tmp_chat(member_ctx)
        save_tmp_chat(group_ctx)

        from helpers.state_monitor_integration import mark_dirty_all
        mark_dirty_all(reason="superordinate_group_remove_member")

        log.info("[GROUP_REMOVE] group=%s member=%s new_parent=%s", group_id, member_id, new_parent_id)
        return {"ok": True, "group_id": group_id, "member_id": member_id, "new_parent_id": new_parent_id}
