"""Inject prompt content about persistent superordinates into the agent's system prompt."""

from typing import Any
from helpers.extension import Extension
from agent import Agent, LoopData


class SuperordinateAwareness(Extension):

    async def execute(
        self,
        system_prompt: list[str] = [],
        loop_data: LoopData = LoopData(),
        **kwargs: Any,
    ):
        if not self.agent:
            return
        context = self.agent.context

        parts = []

        # If this is a superordinate
        parent_id = context.data.get("sup_parent")
        if parent_id:
            parts.append(
                "## Superordinate Status\n"
                "You are a persistent superordinate agent. Your parent context is `{}`. "
                "You can receive messages from your parent and respond independently. "
                "Users can also chat with you directly in the UI.".format(parent_id)
            )

        # If this has superordinates
        children = context.data.get("sup_children", [])
        if children:
            sub_list = "\n".join(
                "- '{}' (profile: {})".format(c["name"], c["profile"])
                for c in children
            )
            parts.append(
                "## Persistent Superordinates\n"
                "You have {} persistent superordinate(s):\n{}\n"
                "Use `superordinate_message` with the `name` arg to communicate with them by name. "
                "Use `superordinate_list` to check their status.".format(
                    len(children), sub_list
                )
            )

        # If this context is a REFERENCE member of one or more Groups, make it
        # aware of the group(s) and how to participate. Membership never affects
        # the agent's true hierarchy position; it is a reference only.
        try:
            from agent import AgentContext as _AC
            back = context.data.get("group_member_of")
            if isinstance(back, str):
                back = [back] if back.strip() else []
            if not isinstance(back, list):
                back = []
            group_blocks = []
            for gid in back:
                gid = str(gid or "").strip()
                if not gid:
                    continue
                gctx = _AC.get(gid)
                if not gctx:
                    continue
                gname = gctx.name or gid
                members = gctx.data.get("group_members")
                if not isinstance(members, list):
                    members = []
                roster_lines = []
                for mid in members:
                    mid = str(mid or "").strip()
                    if not mid or mid == context.id:
                        continue
                    mctx = _AC.get(mid)
                    mname = (mctx.name if mctx else None) or mid
                    roster_lines.append("- '{}' (`{}`)".format(mname, mid))
                roster = "\n".join(roster_lines) if roster_lines else "- (no other members yet)"
                group_blocks.append(
                    "### Group: '{}' (`{}`)\n".format(gname, gid)
                    + "Other members:\n{}\n".format(roster)
                )
            if group_blocks:
                parts.append(
                    "## Group Membership\n"
                    "You are a member of the following group chat(s). Group membership is a "
                    "reference and does NOT change your position in the hierarchy.\n\n"
                    + "\n".join(group_blocks)
                    + "\n**How to talk to a group:** send `superordinate_message` targeting the "
                    "group's context id (the `(...)` value above) as `superordinate_id` (or its "
                    "name). A plain message is an **announcement** shared with every member as "
                    "context — no one is prompted. To prompt a specific member to respond, "
                    "`@mention` them by name or context id in the message body, or pass an "
                    "`addressees` list. Use `@all` to prompt everyone or `@none` for a pure "
                    "announcement. You may post to your group(s) freely at any time. By default "
                    "you only respond when you are specifically addressed."
                )
        except Exception:
            # Awareness is best-effort; never break prompt assembly.
            pass

        if parts:
            content = "\n\n".join(parts)
            loop_data.extras_persistent["superordinate_awareness"] = {
                "type": "text",
                "text": content,
            }
