"""Set or clear the facilitator for a Group chat.

Passing an empty ``member_id`` clears the facilitator. Passing the current
facilitator's id toggles it off. Passing a different member replaces the
previous facilitator. Exactly one facilitator may exist at a time.
"""

from __future__ import annotations

import logging

from agent import AgentContext
from helpers.api import ApiHandler, Request, Response
from helpers.persist_chat import save_tmp_chat
from usr.plugins.a0_superordinates.helpers.groups import is_group, set_facilitator

log = logging.getLogger("a0.superordinates.group_set_facilitator")


class SuperordinateGroupSetFacilitator(ApiHandler):

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["POST"]

    async def process(self, input: dict, request: Request) -> dict | Response:
        group_id = (input.get("group_id") or "").strip()
        member_id = (input.get("member_id") or "").strip()
        if not group_id:
            return {"ok": False, "error": "group_id is required"}

        group_ctx = AgentContext.get(group_id) or self.use_context(
            group_id, create_if_not_exists=False
        )
        if not group_ctx or not is_group(group_ctx):
            return {"ok": False, "error": f"'{group_id}' is not a Group"}

        try:
            resolved = set_facilitator(group_ctx, member_id)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        save_tmp_chat(group_ctx)

        try:
            from helpers.state_monitor_integration import mark_dirty_all
            mark_dirty_all(reason="superordinate_group_set_facilitator")
        except Exception:
            pass

        log.info(
            "[GROUP_FACILITATOR] group=%s facilitator=%s",
            group_id,
            resolved or "(cleared)",
        )
        return {
            "ok": True,
            "group_id": group_id,
            "facilitator_id": resolved,
        }
