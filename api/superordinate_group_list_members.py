"""List the members of a Group chat."""

from __future__ import annotations

from agent import AgentContext
from helpers.api import ApiHandler, Request, Response
from usr.plugins.a0_superordinates.helpers.groups import is_group, member_ids


class SuperordinateGroupListMembers(ApiHandler):

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["GET", "POST"]

    async def process(self, input: dict, request: Request) -> dict | Response:
        group_id = (input.get("group_id") or "").strip()
        if not group_id:
            return {"ok": False, "error": "group_id is required"}
        group_ctx = AgentContext.get(group_id) or self.use_context(group_id, create_if_not_exists=False)
        if not group_ctx or not is_group(group_ctx):
            return {"ok": False, "error": f"'{group_id}' is not a Group"}
        members = []
        join_times = (group_ctx.data or {}).get("group_member_join_times") or {}
        for mid in member_ids(group_ctx):
            m = AgentContext.get(mid)
            members.append({
                "ctxid": mid,
                "name": (m.name if m else None) or mid,
                "joined_at": join_times.get(mid, ""),
            })
        return {
            "ok": True,
            "group_id": group_id,
            "name": group_ctx.name or group_id,
            "default_addressee_mode": (group_ctx.data or {}).get("group_default_addressee_mode", "explicit"),
            "members": members,
        }
