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


def group_ids_of(ctx) -> list[str]:
    """Return the list of Group ctxids this context is a reference member of.

    Membership is independent of the true hierarchy, so this reads only the
    ``group_member_of`` back-reference (string for legacy data, list now).
    """
    if not ctx:
        return []
    back = (ctx.data or {}).get("group_member_of")
    if isinstance(back, str):
        back = [back] if back.strip() else []
    if not isinstance(back, list):
        return []
    out = []
    for gid in back:
        gid = str(gid or "").strip()
        if gid and is_group(AgentContext.get(gid)):
            out.append(gid)
    return out


def group_of(ctx) -> str:
    """Return the first Group ctxid this context is a member of, or ``""``."""
    ids = group_ids_of(ctx)
    return ids[0] if ids else ""


def member_ids(group_ctx) -> list[str]:
    """Return the member ctxids for a Group node.

    Membership is a reference list stored in ``group_members``. Older Groups
    that predate the reference model may still carry members in ``sup_children``;
    those are included as a best-effort fallback.
    """
    if not is_group(group_ctx):
        return []
    out: list[str] = []
    data = group_ctx.data or {}
    refs = data.get("group_members")
    if isinstance(refs, list):
        for cid in refs:
            if cid:
                out.append(str(cid))
    if not out:
        for entry in data.get("sup_children") or []:
            cid = entry.get("ctxid") if isinstance(entry, dict) else entry
            if cid:
                out.append(str(cid))
    # de-dupe preserving order
    seen = set()
    deduped = []
    for cid in out:
        if cid not in seen:
            seen.add(cid)
            deduped.append(cid)
    return deduped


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
    # Membership is a reference and never reparents, so there is no further
    # restriction on moving an ordinary node in the real hierarchy here.
    return ""


def _member_name_map(group_ctx) -> dict:
    """Return a normalized-name -> ctxid map for a Group's members.

    Includes several keys per member so mentions can match forgivingly:
    - the full normalized name (e.g. ``drakecore`` for "Drake (Core)")
    - the lowercased context id
    - the first name token (e.g. ``drake``) when that token is unique
      among the group's members
    Ambiguous first tokens (shared by more than one member) are omitted so
    we never resolve a mention to the wrong member.
    """
    import re
    out = {}
    first_tokens = {}
    first_token_counts = {}
    for mid in member_ids(group_ctx):
        m = AgentContext.get(mid)
        nm = (m.name if m else "") or ""
        key = "".join(re.findall(r"[a-z0-9]+", nm.lower()))
        if key:
            out[key] = mid
        out[mid.lower()] = mid
        words = re.findall(r"[a-z0-9]+", nm.lower())
        if words:
            ft = words[0]
            first_token_counts[ft] = first_token_counts.get(ft, 0) + 1
            # keep the first-seen mapping; uniqueness enforced below
            first_tokens.setdefault(ft, mid)
    # add unambiguous first-token aliases only (do not clobber full keys)
    for ft, mid in first_tokens.items():
        if first_token_counts.get(ft, 0) == 1 and ft not in out:
            out[ft] = mid
    return out


def parse_mentions(body: str, mention_prefix: str = "@") -> list[str]:
    """Return raw mention tokens found in the body, excluding escaped ones.

    Recognizes ``@all`` and ``@none`` reserved tokens plus ``@Name`` / ``@ctxid``
    word-boundary mentions. A backslash-escaped mention is ignored.
    """
    import re
    if not body:
        return []
    # Remove escaped mentions so they are not treated as addressees.
    cleaned = re.sub(r"\\" + re.escape(mention_prefix), "", body)
    pattern = re.escape(mention_prefix) + r"([A-Za-z0-9_\-]+)"
    return re.findall(pattern, cleaned)


def resolve_addressees(
    group_ctx,
    body: str,
    structured=None,
    default_mode: str = "explicit",
    mention_prefix: str = "@",
) -> tuple[list[str], bool]:
    """Resolve which member ctxids should be prompted for a group turn.

    Resolution precedence:
      1. ``structured`` list (ctxids or names)
      2. reserved ``@all`` / ``@none`` tokens in the body
      3. ``@Name`` / ``@ctxid`` mentions parsed from the body
      4. fallback: ``default_mode`` ("all" -> every member; else none)

    Returns ``(addressee_ctxids, announce_only)`` where ``announce_only`` is
    True when the turn explicitly targets nobody (``@none``) so observers still
    receive context but no member is prompted.
    """
    members = member_ids(group_ctx)
    member_set = set(members)
    name_map = _member_name_map(group_ctx)

    def _to_ctxid(token: str) -> str:
        t = str(token or "").strip()
        if not t:
            return ""
        if t in member_set:
            return t
        import re
        key = "".join(re.findall(r"[a-z0-9]+", t.lower()))
        if key in name_map:
            return name_map[key]
        if t.lower() in name_map:
            return name_map[t.lower()]
        # Unique-prefix fallback: if exactly one member's full normalized name
        # starts with this token (>=2 chars), resolve to that member. This lets
        # "@Drake" match "Drake (Core)" (normalized "drakecore") even when the
        # first-token alias is unavailable due to ambiguity elsewhere.
        if key and len(key) >= 2:
            matches = []
            for mid in members:
                m = AgentContext.get(mid)
                nm = (m.name if m else "") or ""
                full = "".join(re.findall(r"[a-z0-9]+", nm.lower()))
                if full and full.startswith(key) and mid not in matches:
                    matches.append(mid)
            if len(matches) == 1:
                return matches[0]
        return ""

    # 1) structured
    if structured:
        if not isinstance(structured, (list, tuple)):
            structured = [structured]
        resolved = []
        for tok in structured:
            cid = _to_ctxid(tok)
            if cid and cid not in resolved:
                resolved.append(cid)
        return resolved, False

    tokens = [t.lower() for t in parse_mentions(body, mention_prefix)]

    # 2) reserved tokens
    if "none" in tokens:
        return [], True
    if "all" in tokens:
        return list(members), False

    # 3) explicit mentions
    if tokens:
        resolved = []
        for tok in parse_mentions(body, mention_prefix):
            cid = _to_ctxid(tok)
            if cid and cid not in resolved:
                resolved.append(cid)
        if resolved:
            return resolved, False

    # 4) fallback by mode
    if str(default_mode or "explicit").strip().lower() == "all":
        return list(members), False
    return [], False


# ---------------------------------------------------------------------------
# Facilitator and pending-participants helpers
#
# A Group may optionally nominate a SINGLE facilitator (a member ctxid) who
# receives group traffic as a prompt instead of context-only Info — but only
# when the group is otherwise "quiet" (no members are currently processing a
# group prompt from this group). The quiet check is done via a per-Group
# ``group_pending_participants`` dict counter so overlapping turns are handled
# safely and unrelated private-chat processing on member contexts is ignored.
# ---------------------------------------------------------------------------


def facilitator_id(group_ctx) -> str:
    """Return the current facilitator ctxid for a Group, or ``""``.

    The stored value is only honored when the identified context is still a
    member of this Group; otherwise the stale reference is ignored.
    """
    if not is_group(group_ctx):
        return ""
    fid = str((group_ctx.data or {}).get("group_facilitator_id") or "").strip()
    if not fid:
        return ""
    return fid if fid in member_ids(group_ctx) else ""


def set_facilitator(group_ctx, member_id: str) -> str:
    """Set or clear a Group's facilitator.

    * ``member_id`` empty/None/False -> clears any facilitator.
    * ``member_id`` equal to the current facilitator -> clears (toggle-off).
    * ``member_id`` matching a different member -> replaces the previous.
    Returns the facilitator ctxid after the operation (``""`` when cleared).
    Raises ValueError when ``member_id`` is not a member of ``group_ctx``.
    """
    if not is_group(group_ctx):
        raise ValueError("set_facilitator target is not a Group")
    data = group_ctx.data
    current = str(data.get("group_facilitator_id") or "").strip()
    mid = str(member_id or "").strip()
    if not mid or mid == current:
        data.pop("group_facilitator_id", None)
        return ""
    if mid not in member_ids(group_ctx):
        raise ValueError("facilitator must be a member of the group")
    data["group_facilitator_id"] = mid
    # Mutually exclusive with Round-table: nominating a facilitator clears
    # any Round-table flag on the Group.
    data.pop("group_round_table_enabled", None)
    return mid


def round_table_enabled(group_ctx) -> bool:
    """Return True when Round-table mode is enabled on this Group.

    Round-table is an alternative to Facilitator; enabling it clears any
    facilitator nomination via :func:`set_round_table`. Phase 1 persists only
    the flag; routing behavior will be added in a later phase.
    """
    if not is_group(group_ctx):
        return False
    return bool((group_ctx.data or {}).get("group_round_table_enabled") or False)


def set_round_table(group_ctx, enabled: bool) -> bool:
    """Enable or disable Round-table mode on a Group.

    Mutually exclusive with Facilitator: enabling Round-table clears any
    nominated facilitator; disabling it leaves Facilitator untouched.
    Returns the resolved enabled state after the operation.
    Raises ValueError when ``group_ctx`` is not a Group.
    """
    if not is_group(group_ctx):
        raise ValueError("set_round_table target is not a Group")
    data = group_ctx.data
    flag = bool(enabled)
    if flag:
        data["group_round_table_enabled"] = True
        data.pop("group_facilitator_id", None)
    else:
        data.pop("group_round_table_enabled", None)
    return flag


def _pending_map(group_ctx) -> dict:
    data = group_ctx.data if group_ctx else None
    if not isinstance(data, dict):
        return {}
    pend = data.get("group_pending_participants")
    if not isinstance(pend, dict):
        pend = {}
        data["group_pending_participants"] = pend
    return pend


def pending_increment(group_ctx, member_id: str) -> None:
    """Mark ``member_id`` as having a pending group prompt from this Group."""
    if not is_group(group_ctx):
        return
    mid = str(member_id or "").strip()
    if not mid:
        return
    pend = _pending_map(group_ctx)
    pend[mid] = int(pend.get(mid) or 0) + 1


def pending_decrement(group_ctx, member_id: str) -> None:
    """Clear one pending group prompt for ``member_id``.

    Decrement to zero removes the key; decrement below zero is a no-op so a
    spurious completion never corrupts the counter.
    """
    if not is_group(group_ctx):
        return
    mid = str(member_id or "").strip()
    if not mid:
        return
    pend = _pending_map(group_ctx)
    val = int(pend.get(mid) or 0) - 1
    if val <= 0:
        pend.pop(mid, None)
    else:
        pend[mid] = val


def pending_is_empty(group_ctx) -> bool:
    """Return True when no member has a pending group prompt from this Group."""
    pend = _pending_map(group_ctx)
    return not any(int(v or 0) > 0 for v in pend.values())


# ---------------------------------------------------------------------------
# Round-table active-round state tracking.
#
# When a Group is in Round-table mode AND a prompt-worthy post arrives, the
# dispatcher stores an ``active_round`` dict on ``group_ctx.data`` so later
# reflows can continue the serial rotation. The dict tracks:
#   body: the original prompt body to re-send each member
#   author_id, author_name: original sender for envelope reconstruction
#   members_order: ordered list of member ctxids to prompt in sequence
#   index: next-to-prompt position (0-based); completed = members_order[:index]
#   current_member: the member currently being awaited (for timeout checks)
#   started_at: unix timestamp when round began (debug/observability only)
# The dict is cleared when the rotation completes or the mode is disabled.
# ---------------------------------------------------------------------------


def active_round(group_ctx) -> dict | None:
    """Return the Group's current active Round-table state dict, or ``None``."""
    if not is_group(group_ctx):
        return None
    data = group_ctx.data if group_ctx else None
    if not isinstance(data, dict):
        return None
    rt = data.get("round_table_active_round")
    return rt if isinstance(rt, dict) else None


def set_active_round(group_ctx, round_data: dict | None) -> None:
    """Store ``round_data`` as the current Round-table active round, or clear."""
    if not is_group(group_ctx):
        return
    data = group_ctx.data
    if round_data is None:
        data.pop("round_table_active_round", None)
    else:
        data["round_table_active_round"] = dict(round_data)

