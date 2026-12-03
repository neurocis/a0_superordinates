"""Create a Group chat node and optionally seed it with members.

A Group is a superordinate context with ``data.node_kind == "group"``. Members
are its direct children. This endpoint creates the Group node with a name, an
optional non-group parent, and optionally reparents a list of existing
superordinate contexts to become initial members.

Input JSON:
    name                       display name for the new Group
    parent_id                  optional non-Group parent to nest the Group under
    initial_members            optional list of ctxids to add as members
    default_addressee_mode     "explicit" (default) or "all"
"""

from __future__ import annotations

import logging
import time

from agent import AgentContext
from helpers import guids
from helpers.api import ApiHandler, Request, Response
from helpers.persist_chat import save_tmp_chat
from usr.plugins.a0_superordinates.helpers.groups import (
    GROUP_KIND,
    is_group,
    reparent_error as _group_reparent_error,
)

log = logging.getLogger("a0.superordinates.group_create")


class SuperordinateGroupCreate(ApiHandler):

    @classmethod
    def get_methods(cls) -> list[str]:
        return ["POST"]

    async def process(self, input: dict, request: Request) -> dict | Response:
        name = (input.get("name") or "").strip() or "Group"
        parent_id = (input.get("parent_id") or "").strip() or None
        initial_members = input.get("initial_members") or []
        if not isinstance(initial_members, list):
            return {"ok": False, "error": "initial_members must be a list"}
        mode = str(input.get("default_addressee_mode") or "explicit").strip().lower()
        if mode not in {"explicit", "all"}:
            mode = "explicit"

        parent_ctx = None
        if parent_id:
            parent_ctx = AgentContext.get(parent_id)
            if not parent_ctx:
                parent_ctx = self.use_context(parent_id, create_if_not_exists=False)
            if not parent_ctx:
                return {"ok": False, "error": f"Parent context '{parent_id}' not found"}
            if is_group(parent_ctx):
                return {"ok": False, "error": "Groups cannot be nested inside another Group."}

        # Create the Group context
        new_ctxid = guids.generate_id()
        new_ctx = self.use_context(new_ctxid)
        if not new_ctx:
            return {"ok": False, "error": "Failed to create Group context"}

        new_ctx.name = name
        new_ctx.data["chat_rename_manual_lock"] = True
        new_ctx.data["node_kind"] = GROUP_KIND
        new_ctx.data["group_version"] = 1
        new_ctx.data["group_created_at"] = _now_iso()
        new_ctx.data["group_default_addressee_mode"] = mode
        new_ctx.data["group_member_join_times"] = {}
        new_ctx.data["sup_children"] = []

        # Wire into parent if provided
        if parent_ctx:
            new_ctx.data["sup_parent"] = parent_ctx.id
            parent_children = parent_ctx.data.get("sup_children") or []
            parent_children = [c for c in parent_children if (c.get("ctxid") if isinstance(c, dict) else c) != new_ctxid]
            parent_children.append({"ctxid": new_ctxid, "name": name})
            parent_ctx.data["sup_children"] = parent_children
            save_tmp_chat(parent_ctx)

        save_tmp_chat(new_ctx)

        # Add initial members
        added: list[str] = []
        errors: list[dict] = []
        for member_id in initial_members:
            member_id = str(member_id or "").strip()
            if not member_id:
                continue
            err = _attach_member(self, new_ctx, member_id)
            if err:
                errors.append({"member_id": member_id, "error": err})
            else:
                added.append(member_id)

        save_tmp_chat(new_ctx)

        from helpers.state_monitor_integration import mark_dirty_all
        mark_dirty_all(reason="superordinate_group_create")

        log.info("[GROUP_CREATE] group=%s name=%s parent=%s members_added=%s errors=%s",
                 new_ctxid, name, parent_id, added, errors)

        return {
            "ok": True,
            "ctxid": new_ctxid,
            "name": name,
            "parent_id": parent_id,
            "default_addressee_mode": mode,
            "members_added": added,
            "errors": errors,
        }


def _now_iso() -> str:
    import datetime as _dt
    return _dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _attach_member(handler, group_ctx, member_id: str) -> str:
    """Reparent ``member_id`` under ``group_ctx`` and stamp membership.

    Returns an error string on failure, or ``""`` on success.
    """
    if member_id == group_ctx.id:
        return "Cannot add the Group to itself."
    member_ctx = AgentContext.get(member_id)
    if not member_ctx:
        member_ctx = handler.use_context(member_id, create_if_not_exists=False)
    if not member_ctx:
        return f"Member '{member_id}' not found."
    err = _group_reparent_error(member_ctx, group_ctx)
    if err:
        return err

    # Detach from old parent
    old_parent_id = str((member_ctx.data or {}).get("sup_parent") or "").strip()
    if old_parent_id:
        old_parent = AgentContext.get(old_parent_id)
        if old_parent:
            kids = old_parent.data.get("sup_children") or []
            old_parent.data["sup_children"] = [
                c for c in kids
                if (c.get("ctxid") if isinstance(c, dict) else c) != member_id
            ]
            save_tmp_chat(old_parent)

    # Attach to group
    member_ctx.data["sup_parent"] = group_ctx.id
    member_ctx.data["group_member_of"] = group_ctx.id
    member_ctx.data["group_joined_at"] = _now_iso()

    group_kids = group_ctx.data.get("sup_children") or []
    group_kids = [c for c in group_kids if (c.get("ctxid") if isinstance(c, dict) else c) != member_id]
    group_kids.append({"ctxid": member_id, "name": member_ctx.name or member_id})
    group_ctx.data["sup_children"] = group_kids

    join_times = group_ctx.data.setdefault("group_member_join_times", {})
    if isinstance(join_times, dict):
        join_times[member_id] = member_ctx.data["group_joined_at"]

    save_tmp_chat(member_ctx)
    return ""
