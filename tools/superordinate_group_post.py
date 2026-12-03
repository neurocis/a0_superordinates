"""Convenience tool for posting to a Superordinate Group chat.

This is a thin wrapper around ``superordinate_message`` that targets a Group
node and exposes explicit, structured arguments so an agent does not have to
hand-build ``@mention`` syntax in the message body.

Args (via kwargs):
- ``group``: the Group's context id or name (required).
- ``message``: the message body to post (required).
- ``addressees``: optional list of member names/ctxids to PROMPT. When present
  (and non-empty) those members are prompted; all other members receive the
  message as context-only Info.
- ``announce``: optional boolean. When true, forces a pure announcement
  (equivalent to ``@none``): every member receives the message as context,
  nobody is prompted. ``announce`` takes precedence over ``addressees``.

Delivery semantics are identical to posting with ``superordinate_message`` to
a Group: a plain message (no addressees, not announce) follows the Group's
default addressee mode (``explicit`` by default -> announcement).

The underlying Group fan-out, reference-only membership, visible-body
truncation, and no-cascade reply behavior are all inherited unchanged from
``superordinate_message``.
"""

from helpers.tool import Response
from usr.plugins.a0_superordinates.tools.superordinate_message import (
    SuperordinateMessage,
)


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


class SuperordinateGroupPost(SuperordinateMessage):
    async def execute(self, **kwargs):
        kwargs = dict(kwargs)

        group = (
            kwargs.pop("group", None)
            or kwargs.pop("group_id", None)
            or kwargs.pop("group_name", None)
        )
        group = (str(group).strip() if group is not None else "")
        if not group:
            return Response(
                message=(
                    "superordinate_group_post requires a 'group' argument "
                    "(the Group's context id or name)."
                ),
                break_loop=False,
            )

        # Route the group identifier to the base tool. Prefer an exact context
        # id match; otherwise treat it as a name for the base resolver.
        from agent import AgentContext

        if AgentContext.get(group):
            kwargs["superordinate_id"] = group
            kwargs.pop("name", None)
        else:
            kwargs["name"] = group
            kwargs.pop("superordinate_id", None)

        # Announcement override wins over any addressees.
        if _as_bool(kwargs.pop("announce", False)):
            kwargs["_group_announce_only"] = True
            kwargs.pop("addressees", None)
        else:
            addressees = kwargs.get("addressees")
            if isinstance(addressees, str):
                # Allow a comma/space separated string for convenience.
                parts = [p.strip() for p in addressees.replace(",", " ").split()]
                kwargs["addressees"] = [p for p in parts if p]

        # Group posts are shared/announced; replies within the group are
        # handled by the group fan-out itself, so keep default reply semantics.
        return await super().execute(**kwargs)
