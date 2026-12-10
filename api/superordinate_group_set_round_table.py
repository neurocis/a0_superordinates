"""Enable or disable Round-table mode for a Group chat.

Round-table is mutually exclusive with Facilitator; enabling it clears any
nominated facilitator on the Group. Phase 1 persists only the flag; routing
behavior will be added in a later phase.
"""

from __future__ import annotations

import logging

from agent import AgentContext
from helpers.api import ApiHandler, Request, Response
from helpers.persist_chat import save_tmp_chat
from usr.plugins.a0_superordinates.helpers.groups import (
    facilitator_id,
    is_group,
    round_table_enabled,
    set_round_table,
)

log = logging.getLogger("a0.superordinates.group_set_round_table")


def _coerce_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "enable", "enabled")
    return bool(value)


class SuperordinateGroupSetRoundTable(ApiHandler):

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["POST"]

    async def process(self, input: dict, request: Request) -> dict | Response:
        group_id = (input.get("group_id") or "").strip()
        if not group_id:
            return {"ok": False, "error": "group_id is required"}
        enabled = _coerce_bool(input.get("enabled"))

        group_ctx = AgentContext.get(group_id) or self.use_context(
            group_id, create_if_not_exists=False
        )
        if not group_ctx or not is_group(group_ctx):
            return {"ok": False, "error": f"'{group_id}' is not a Group"}

        try:
            resolved = set_round_table(group_ctx, enabled)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        save_tmp_chat(group_ctx)

        try:
            from helpers.state_monitor_integration import mark_dirty_all
            mark_dirty_all(reason="superordinate_group_set_round_table")
        except Exception:
            pass

        log.info(
            "[GROUP_ROUND_TABLE] group=%s enabled=%s facilitator=%s",
            group_id,
            resolved,
            facilitator_id(group_ctx) or "(none)",
        )
        return {
            "ok": True,
            "group_id": group_id,
            "round_table_enabled": bool(round_table_enabled(group_ctx)),
            "facilitator_id": facilitator_id(group_ctx),
        }
