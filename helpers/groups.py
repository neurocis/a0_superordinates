"""Group-chat helpers for A0 Superordinates.

A Group is a superordinate context with ``data.node_kind == "group"``.
Members are the Group's direct children. Groups may not be nested: no Group
may have another Group as an ancestor, and no descendant of a Group may itself
be a Group.

These helpers centralize classification, membership lookup, and hierarchy
rule enforcement so other modules (APIs, tools, extensions) can share a
single source of truth.
"""

from __future__ import annotations

from typing import Iterable

from agent import AgentContext


GROUP_KIND = "group"


def is_group(ctx) -> bool:
    """Return True if ``ctx`` is a Group node."""
    if not ctx:
        return False
    try:
        return str((ctx.data or {}).get("node_kind") or "").strip().lower() == GROUP_KIND
    except Exception:
        return False


def group_of(ctx) -> str:
    """Return the Group ctxid this context is a member of, or ``""``.

    Prefers the denormalized ``group_member_of`` link and falls back to the
    direct ``sup_parent`` when that parent is itself a Group node.
    """
    if not ctx:
        return ""
    data = ctx.data or {}
    denorm = str(data.get("group_member_of") or "").strip()
    if denorm:
        parent_ctx = AgentContext.get(denorm)
        if is_group(parent_ctx):
            return denorm
    parent_id = str(data.get("sup_parent") or "").strip()
    if parent_id and is_group(AgentContext.get(parent_id)):
        return parent_id
    return ""


def member_ids(group_ctx) -> list[str]:
    """Return the list of member ctxids for a Group node."""
    if not is_group(group_ctx):
        return []
    out: list[str] = []
    for entry in (group_ctx.data or {}).get("sup_children") or []:
        if isinstance(entry, dict):
            cid = entry.get("ctxid") or entry.get("id")
        else:
            cid = entry
        if cid:
            out.append(str(cid))
    return out


def has_group_ancestor(ctx, max_depth: int = 64) -> bool:
    """Return True if any ancestor of ``ctx`` is a Group node."""
    if not ctx:
        return False
    seen: set[str] = set()
    cur = str((ctx.data or {}).get("sup_parent") or "").strip()
    for _ in range(max_depth):
        if not cur or cur in seen:
            return False
        seen.add(cur)
        parent_ctx = AgentContext.get(cur)
        if not parent_ctx:
            return False
        if is_group(parent_ctx):
            return True
        cur = str((parent_ctx.data or {}).get("sup_parent") or "").strip()
    return False


def has_group_descendant(ctx, max_depth: int = 64) -> bool:
    """Return True if any descendant of ``ctx`` is a Group node."""
    if not ctx:
        return False
    frontier: list[str] = []
    for entry in (ctx.data or {}).get("sup_children") or []:
        cid = entry.get("ctxid") if isinstance(entry, dict) else entry
        if cid:
            frontier.append(str(cid))
    seen: set[str] = set()
    depth = 0
    while frontier and depth < max_depth:
        nxt: list[str] = []
        for cid in frontier:
            if cid in seen:
                continue
            seen.add(cid)
            child_ctx = AgentContext.get(cid)
            if not child_ctx:
                continue
            if is_group(child_ctx):
                return True
            for entry in (child_ctx.data or {}).get("sup_children") or []:
                sub = entry.get("ctxid") if isinstance(entry, dict) else entry
                if sub:
                    nxt.append(str(sub))
        frontier = nxt
        depth += 1
    return False


def reparent_error(child_ctx, new_parent_ctx) -> str:
    """Return an explanatory error string if a reparent violates group rules.

    Returns "" when the move is allowed. Rules enforced:

    * A Group node cannot be placed inside another Group (no nested groups).
    * A Group node cannot be placed under a context that has a Group ancestor.
    * A context with a Group descendant cannot be placed under a Group.
    * A context whose own ancestor-chain already passes through a Group cannot
      be placed under a different Group (one-level membership rule).
    """
    if not new_parent_ctx:
        return ""
    # Rule: no nested groups
    if is_group(child_ctx) and is_group(new_parent_ctx):
        return "Groups cannot be nested inside another Group."
    if is_group(child_ctx) and has_group_ancestor(new_parent_ctx):
        return "A Group cannot be placed inside a Group subtree."
    if has_group_descendant(child_ctx) and is_group(new_parent_ctx):
        return (
            "Cannot move a subtree containing a Group into another Group;"
            " collapse the inner Group first."
        )
    # Rule: a member already inside one Group cannot be re-parented into a
    # different Group (one-level membership rule). Moving a non-member under
    # a Group becomes an "add member" which is handled by the group API path.
    if is_group(new_parent_ctx):
        existing_group = group_of(child_ctx)
        if existing_group and existing_group != new_parent_ctx.id:
            return (
                "Member is already part of another Group; remove it from the"
                " current Group before adding it to a new one."
            )
    return ""
