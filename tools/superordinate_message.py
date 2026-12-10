"""Send a message to a related persistent superordinate context.

Allowed targets, relative to the calling context:
- descendant: any superordinate spawned beneath this context (children, grandchildren, ...)
- ancestor:   the parent context, grandparent, etc.
- sibling:    a context that shares the same immediate `sup_parent`
"""

from helpers.tool import Tool, Response
from agent import AgentContext, UserMessage
from helpers import message_queue
import uuid


def _is_descendant(target_ctxid: str, root_ctxid: str, max_depth: int = 64) -> bool:
    """True if target_ctxid is reachable by walking sup_children from root_ctxid."""
    if not target_ctxid or not root_ctxid or target_ctxid == root_ctxid:
        return False
    seen = set()
    frontier = [root_ctxid]
    depth = 0
    while frontier and depth < max_depth:
        next_frontier = []
        for cid in frontier:
            if cid in seen:
                continue
            seen.add(cid)
            ctx = AgentContext.get(cid)
            if not ctx:
                continue
            children = ctx.data.get("sup_children") or []
            for entry in children:
                child_id = (entry.get("ctxid") or entry.get("id")) if isinstance(entry, dict) else entry
                if not child_id:
                    continue
                if child_id == target_ctxid:
                    return True
                next_frontier.append(child_id)
        frontier = next_frontier
        depth += 1
    return False


def _is_ancestor(target_ctxid: str, start_ctxid: str, max_depth: int = 64) -> bool:
    """True if target_ctxid is reached by walking sup_parent up from start_ctxid."""
    if not target_ctxid or not start_ctxid or target_ctxid == start_ctxid:
        return False
    cur = start_ctxid
    seen = set()
    for _ in range(max_depth):
        if cur in seen:
            return False
        seen.add(cur)
        ctx = AgentContext.get(cur)
        if not ctx:
            return False
        parent = ctx.data.get("sup_parent")
        if not parent:
            return False
        if parent == target_ctxid:
            return True
        cur = parent
    return False


def _is_sibling(target_ctx, self_ctx) -> bool:
    """True if the target shares the same immediate `sup_parent` as the caller.

    Both must have a non-empty `sup_parent` for the relationship to exist; root
    contexts are never considered siblings of each other.
    """
    if not target_ctx or not self_ctx or target_ctx.id == self_ctx.id:
        return False
    self_parent = self_ctx.data.get("sup_parent")
    target_parent = target_ctx.data.get("sup_parent")
    if not self_parent or not target_parent:
        return False
    return self_parent == target_parent


def _classify_relationship(target_ctx, self_ctx) -> str:
    """Return one of 'descendant', 'ancestor', 'sibling', or '' if unrelated."""
    if not target_ctx or not self_ctx:
        return ""
    target_id = target_ctx.id
    self_id = self_ctx.id
    if _is_descendant(target_id, self_id):
        return "descendant"
    if _is_ancestor(target_id, self_id):
        return "ancestor"
    if _is_sibling(target_ctx, self_ctx):
        return "sibling"
    return ""


def _get_config(agent) -> dict:
    """Read a0_superordinates config, falling back safely to defaults."""
    try:
        from helpers import plugins
        config = plugins.get_plugin_config("a0_superordinates", agent=agent) or {}
        return config if isinstance(config, dict) else {}
    except Exception:
        return {}


def _setting_enabled(config: dict, key: str, default: bool = True) -> bool:
    """Return boolean config value with permissive string handling."""
    value = config.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "enabled"}
    return bool(value)


def _normalize_display_text(value: object, *, limit: int = 80) -> str:
    """Return compact single-line display text for names/handles."""
    return " ".join(str(value or "").strip().split())[:limit]


def _resolve_message_body(kwargs: dict, tool_message: object = "") -> str:
    """Return the intended routed message body from tool/API inputs.

    The normal contract is ``tool_args.message``. This helper is intentionally
    defensive for Hero/root and other model-generated tool calls that may place
    the body under a near-synonym or in the Tool constructor message. It only
    returns non-empty string values and preserves the original body text except
    for trimming leading/trailing whitespace.
    """
    for key in ("message", "body", "text", "content"):
        value = kwargs.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    if isinstance(tool_message, str) and tool_message.strip():
        return tool_message.strip()
    return ""


def _normalize_hero_id(value: object) -> str:
    text = str(value or "Disabled").strip()
    if not text or text.lower() == "disabled":
        return ""
    return text


def _hero_handler_name(config: dict) -> str:
    """Configured human/operator handle for Hero Mode display and aliases."""
    return _normalize_display_text(config.get("hero_handler_name"))


def _hero_context_id(config: dict) -> str:
    """Configured Hero ContextID, never resolved from display name."""
    return _normalize_hero_id(config.get("hero_mode_designated_hero"))


def _normalized_lookup_text(value: object) -> str:
    """Case/spacing/punctuation tolerant text key for alias comparisons."""
    import re
    return "".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _resolve_handler_alias(name: str, config: dict) -> str:
    """Resolve Hero Handler name/handle as a synonym for the configured Hero.

    This is intentionally limited to the configured Hero ContextID: the handler
    name is display/alias metadata and must not become a routing identity for
    arbitrary contexts.
    """
    if not name:
        return ""
    handler = _hero_handler_name(config)
    hero_id = _hero_context_id(config)
    if not handler or not hero_id:
        return ""
    if _normalized_lookup_text(name) == _normalized_lookup_text(handler):
        return hero_id
    return ""


def _source_display_name(ctx, config: dict, *, target_id: str = "") -> str:
    """Display name for routed envelopes.

    Always use the source context's own name (e.g. the Hero's stored chat name)
    so recipients and observer copies consistently see where the message came
    from. The Hero Handler name/handle is reserved for alias-based lookups via
    ``_resolve_handler_alias`` and must not override the visible sender name on
    outbound envelopes.
    """
    ctxid = getattr(ctx, "id", "") or ""
    return getattr(ctx, "name", "") or f"Chat {ctxid[:6]}"



def _direct_parent_id(ctx) -> str:
    """Return the immediate parent ctxid for a context, or an empty string."""
    if not ctx:
        return ""
    return ctx.data.get("sup_parent") or ""


def _parent_notification_message(ctxid: str) -> str:
    """Exact lightweight notification allowed when parent messaging is disabled."""
    return f"{ctxid} has sent you a message"


def _display_inbound_message(target_context, message: str, *, source: str = " (from superordinate_message)") -> str:
    """Log an inbound superordinate_message in the recipient chat UI.

    ``AgentContext.communicate()`` starts processing but, unlike the normal UI/API
    message path, it does not create the visible user-log row that appears in the
    recipient chat immediately. Mirror the framework's message_queue/API pattern:
    log the user message to the target context first, then pass the same id into
    ``UserMessage`` so history/log correlation remains stable.
    """
    msg_id = str(uuid.uuid4())
    message_queue.log_user_message(
        target_context,
        message or "",
        [],
        message_id=msg_id,
        source=source,
    )
    return msg_id


def _add_context_message_without_prompt(
    target_context,
    message: str,
    message_id: str,
    *,
    update_last_message: bool = True,
) -> bool:
    """Append visible non-prompt superordinate context to the memory channel.

    This is used for anything that must be visible/logged but must not be
    treated as a direct user prompt: source/intermediate observer copies and
    final ``To`` deliveries when ``Type``/``Reply`` is ``Info``. The visible chat
    row is created separately by ``_display_inbound_message``; this helper stores
    the context in history under the ``memory`` channel without calling
    ``AgentContext.communicate()``.

    When ``update_last_message`` is False, the appended history entry is NOT
    assigned to ``agent.last_user_message``. This matters for group fan-out:
    an announce-only Info delivered to a member that is still processing its
    own prompt would otherwise clobber that member's ``last_user_message``
    and misroute its ``process_chain_end`` reply.
    """
    try:
        agent = target_context.get_agent()
        agent.history.new_topic()
        entry = agent.hist_add_message(
            False,
            content={"memory": message or ""},
            id=message_id,
        )
        if update_last_message:
            agent.last_user_message = entry
        return True
    except Exception:
        return False


def _remember_pending_reply_route(
    target_context,
    *,
    inbound_message_id: str,
    source_id: str,
    source_name: str,
    target_id: str,
    target_name: str,
    reply: str,
) -> None:
    """Persist reverse-route metadata for the prompted target context.

    The completion hook should not have to parse rendered history to determine
    where a routed prompt came from. Store the route against the exact inbound
    message id used for ``communicate()`` so process_chain_end can route the
    completed response back deterministically.
    """
    if not target_context or not inbound_message_id:
        return
    routes = target_context.data.setdefault("_superordinate_pending_reply_routes", {})
    if not isinstance(routes, dict):
        routes = {}
        target_context.data["_superordinate_pending_reply_routes"] = routes
    routes[inbound_message_id] = {
        "from_id": source_id,
        "from_name": source_name,
        "to_id": target_id,
        "to_name": target_name,
        "reply": reply or "Info",
    }


def _normalize_message_type(value: object) -> str:
    """Return a safe non-empty envelope Type label, defaulting to Prompt."""
    text = str(value or "Prompt").strip()
    if not text:
        return "Prompt"
    # Keep the envelope header single-line and compact.
    return " ".join(text.split())


def _reply_fragment(message_type: str) -> str:
    """Return compact Reply fragment, omitting Info."""
    reply_label = _normalize_message_type(message_type)
    return "" if reply_label.lower() == "info" else f", Reply: {reply_label}"


def _prompt_envelope(
    from_name: str,
    from_id: str,
    message: str,
    message_type: str = "Prompt",
) -> str:
    """Return the final recipient-facing routed-message envelope."""
    reply_fragment = _reply_fragment(message_type)
    return f'{{From: "{from_name}" ({from_id}){reply_fragment}}}\n\n{message or ""}'


def _inform_envelope(
    from_name: str,
    from_id: str,
    to_name: str,
    to_id: str,
    message: str,
    message_type: str = "Info",
) -> str:
    """Return the non-prompt informational envelope for hierarchy intermediates."""
    reply_fragment = _reply_fragment(message_type)
    return (
        f'{{From: "{from_name}" ({from_id}), To: "{to_name}" ({to_id}){reply_fragment}}}'
        f"\n\n{message or ''}"
    )


def _source_inform_envelope(
    to_name: str,
    to_id: str,
    message: str,
    message_type: str = "Info",
) -> str:
    """Return the non-prompt informational envelope for the source/From agent."""
    reply_fragment = _reply_fragment(message_type)
    return f'{{To: "{to_name}" ({to_id}){reply_fragment}}}\n\n{message or ""}'

def _visible_truncate_size(config: dict, default: int = 1000) -> int:
    """Return non-negative visible message body truncate size, 0 disables."""
    value = config.get("visible_message_body_truncate_size", default)
    try:
        size = int(value)
    except (TypeError, ValueError):
        size = default
    return size if size >= 0 else default


def _truncate_body_in_envelope(envelope: str, limit: int) -> str:
    """Return envelope with body truncated for visible display.

    Visible routed-envelope rows are rendered through the WebUI's
    ``drawMessageUser`` handler, which wraps content in a ``<pre>`` and
    HTML-escapes it. HTML injected here (``<span>``, ``<details>``, etc.)
    is therefore shown as literal escaped text, not rendered as formatting.
    This helper intentionally emits **plain text only**: when the body
    exceeds ``limit`` characters, it is cut with a ``… [truncated for
    display]`` marker. ``limit <= 0`` disables truncation entirely and
    returns the envelope unchanged.

    Richer in-bubble formatting (monospace header, expand/collapse, inline
    Markdown) requires a dedicated plugin-owned WebUI renderer that bypasses
    the user-message HTML escape, not injection into this text stream.

    Full memory/context/prompt payloads are never routed through this helper;
    only the visible row builder calls it.
    """
    if not envelope or limit <= 0:
        return envelope or ""
    separator = "\n\n"
    idx = envelope.find(separator)
    if idx < 0:
        return envelope
    header = envelope[: idx + len(separator)]
    body = envelope[idx + len(separator):]
    if len(body) <= limit:
        return envelope
    return header + body[:limit] + "… [truncated for display]"


def _group_prompt_envelope(
    from_name: str,
    from_id: str,
    group_name: str,
    group_id: str,
    to_name: str,
    to_id: str,
    message: str,
    message_type: str = "Prompt",
) -> str:
    """Final recipient-facing group prompt envelope including the Group field."""
    reply_fragment = _reply_fragment(message_type)
    return (
        f'{{From: "{from_name}" ({from_id}), Group: "{group_name}" ({group_id}), '
        f'To: "{to_name}" ({to_id}){reply_fragment}}}'
        f"\n\n{message or ''}"
    )


def _group_info_envelope(
    from_name: str,
    from_id: str,
    group_name: str,
    group_id: str,
    to_name: str,
    to_id: str,
    message: str,
) -> str:
    """Observer/context-only group envelope (no Reply field)."""
    return (
        f'{{From: "{from_name}" ({from_id}), Group: "{group_name}" ({group_id}), '
        f'To: "{to_name}" ({to_id})}}'
        f"\n\n{message or ''}"
    )


def _ancestor_chain(ctxid: str, max_depth: int = 64) -> list[str]:
    """Return ctxid followed by its parents up to the root/known boundary."""
    chain: list[str] = []
    cur = ctxid
    seen: set[str] = set()
    for _ in range(max_depth):
        if not cur or cur in seen:
            break
        seen.add(cur)
        chain.append(cur)
        ctx = AgentContext.get(cur)
        if not ctx:
            break
        cur = ctx.data.get("sup_parent") or ""
    return chain


def _hierarchy_path_between(source_id: str, target_id: str) -> list[str]:
    """Return hierarchy path nodes strictly between source and target.

    Uses authoritative parent links to find the source→target path for ancestor,
    descendant, and sibling/cousin relationships. If there is no common loaded
    ancestor, there are no hierarchy intermediates to inform.
    """
    if not source_id or not target_id or source_id == target_id:
        return []

    source_chain = _ancestor_chain(source_id)
    target_chain = _ancestor_chain(target_id)
    if not source_chain or not target_chain:
        return []

    source_index = {ctxid: idx for idx, ctxid in enumerate(source_chain)}
    lca = ""
    target_lca_index = -1
    for idx, ctxid in enumerate(target_chain):
        if ctxid in source_index:
            lca = ctxid
            target_lca_index = idx
            break
    if not lca:
        return []

    up_from_source = source_chain[:source_index[lca] + 1]
    down_to_target = list(reversed(target_chain[:target_lca_index]))
    full_path = up_from_source + down_to_target
    return full_path[1:-1]


def _inform_hierarchy_intermediates(
    source_id: str,
    source_name: str,
    target_id: str,
    target_name: str,
    message: str,
    message_type: str = "Info",
    include_intermediaries: bool = True,
    source_observer_message: str | None = None,
    visible_truncate_size: int = 0,
) -> list[str]:
    """Log observer messages to source/intermediates without prompting.

    The source always needs awareness/context for the routed message. Hierarchy
    intermediaries are included only when ``keep_everybody_in_the_loop`` is
    enabled. None of these observers are the addressed ``To`` agent, so they must
    not start processing this as a prompt.
    """
    informed: list[str] = []
    intermediate_envelope = _inform_envelope(
        source_name,
        source_id,
        target_name,
        target_id,
        message,
        message_type,
    )
    source_message = message if source_observer_message is None else source_observer_message
    source_envelope = _source_inform_envelope(target_name, target_id, source_message, message_type)
    observer_ids = [source_id]
    if include_intermediaries:
        observer_ids.extend(_hierarchy_path_between(source_id, target_id))
    seen: set[str] = set()
    for ctxid in observer_ids:
        if not ctxid or ctxid in seen or ctxid == target_id:
            continue
        seen.add(ctxid)
        ctx = AgentContext.get(ctxid)
        if not ctx:
            continue
        envelope = source_envelope if ctxid == source_id else intermediate_envelope
        # Visible row is allowed to be truncated for readability; the memory
        # channel always receives the full envelope content untouched.
        visible_envelope = _truncate_body_in_envelope(envelope, visible_truncate_size)
        msg_id = _display_inbound_message(ctx, visible_envelope)
        if not _add_context_message_without_prompt(ctx, envelope, msg_id):
            # Visible logging is the critical behavior; history/context append is
            # best-effort so an observer notification cannot break delivery to
            # the final target.
            pass
        informed.append(ctxid)
    return informed


def _is_ancestor_notification_fallback(relationship: str, agent, target_ctx) -> bool:
    """True when disabled parent messaging should become notify-ancestor/local-output.

    When `allow_parent_messaging` is false, a descendant may still *attempt* to
    report completion to any ancestor/addressee in its hierarchy. The full
    message is not sent upward; `execute()` sends only a lightweight notifier
    to the addressed ancestor and returns the full message locally to the
    sender's context.

    This intentionally supports arbitrary ancestor depth, not only direct
    parent relationships, while still relying on the already-classified
    relationship so unrelated contexts cannot receive fallback notifications.
    """
    caller_ctx = getattr(agent, "context", None)
    caller_id = getattr(caller_ctx, "id", "") or ""
    target_id = getattr(target_ctx, "id", "") or ""

    if relationship != "ancestor":
        return False
    if not caller_id or not target_id:
        return False
    return _is_ancestor(target_id, caller_id)


def _relationship_allowed(
    relationship: str,
    agent,
    target_ctx=None,
    message: str = "",
    *,
    verified_reply: bool = False,
) -> tuple[bool, str, bool]:
    """Return whether the classified relationship is enabled by settings.

    Returns ``(allowed, denial_reason, parent_notification_fallback)``.

    Descendant messaging is the original/core behavior and remains always
    enabled. Ancestor and sibling messaging are optional features exposed in
    the plugin settings UI. When parent/ancestor or sibling messaging is
    disabled, ordinary sends across that disabled relationship are allowed only
    as context-only ``Info`` delivery. Verified reverse replies are allowed
    normally so reply routing can complete without being downgraded by the
    relationship setting.
    """
    if relationship == "descendant":
        return True, "", False

    config = _get_config(agent)

    if relationship == "ancestor" and not _setting_enabled(config, "allow_parent_messaging", False):
        if verified_reply:
            return True, "", False
        if _is_ancestor_notification_fallback(relationship, agent, target_ctx):
            return True, "", True
        return False, (
            "Parent / ancestor messaging is disabled in the a0_superordinates settings. "
            "Only ancestor informational fallback is allowed for descendants "
            "inside the same hierarchy."
        ), False

    if relationship == "sibling" and not _setting_enabled(config, "allow_sibling_messaging", False):
        if verified_reply:
            return True, "", False
        return True, "", True

    return True, "", False


class SuperordinateMessage(Tool):

    async def execute(self, **kwargs):
        superordinate_id = kwargs.get("superordinate_id", "")
        name = kwargs.get("name", "")
        message = _resolve_message_body(kwargs, self.message)
        delivery_type = _normalize_message_type(kwargs.get("Type", "Prompt"))
        message_type = _normalize_message_type(kwargs.get("reply", "Prompt"))
        if delivery_type.lower() == "info":
            message_type = "Info"

        config = _get_config(self.agent)

        # Resolve name to ctxid if name provided. Treat the configured Hero
        # Handler name/handle as a synonym for the designated Hero ContextID.
        if name and not superordinate_id:
            resolved = _resolve_handler_alias(name, config)
            if not resolved:
                from usr.plugins.a0_superordinates.helpers.name_registry import lookup_by_name
                resolved = lookup_by_name(name)
            if not resolved:
                return Response(
                    message="No SuperOrdinate found with name '{}'. Use superordinate_list to see available names.".format(name),
                    break_loop=False,
                )
            superordinate_id = resolved

        if not superordinate_id:
            return Response(
                message="Provide either 'superordinate_id' or 'name' to identify the target context.",
                break_loop=False,
            )

        # Get target context
        target_context = AgentContext.get(superordinate_id)
        if not target_context:
            return Response(
                message="Context '{}' not found. It may have been closed.".format(superordinate_id),
                break_loop=False,
            )

        # Verify the target is related (descendant, ancestor, or sibling)
        if target_context.id == self.agent.context.id:
            return Response(
                message="Cannot send a superordinate_message to yourself.",
                break_loop=False,
            )

        # Group fan-out branch: when the target is a Group node and groups are
        # enabled, dispatch a group turn instead of the normal 1:1 routing.
        try:
            from usr.plugins.a0_superordinates.helpers.groups import is_group as _is_group
            _groups_enabled = _setting_enabled(config, "groups_enabled", True)
        except Exception:
            _is_group = None
            _groups_enabled = False
        if _groups_enabled and _is_group and _is_group(target_context):
            return await self._dispatch_group_turn(
                group_ctx=target_context,
                body=message or "",
                config=config,
                kwargs=kwargs,
            )

        relationship = _classify_relationship(target_context, self.agent.context)
        if not relationship:
            if kwargs.get("_allow_unrelated_route"):
                relationship = "routed"
            else:
                return Response(
                    message=(
                        "Context '{}' is not related to this context. Allowed targets are descendants, "
                        "ancestors (parent, grandparent, ...), or siblings sharing the same parent."
                    ).format(superordinate_id),
                    break_loop=False,
                )

        verified_reply = bool(kwargs.get("_verified_superordinate_reply"))
        relationship_allowed, relationship_denial, parent_notification_fallback = _relationship_allowed(
            relationship,
            self.agent,
            target_context,
            message,
            verified_reply=verified_reply,
        )
        if not relationship_allowed:
            return Response(
                message=(
                    "Cannot send superordinate_message to {} '{}': {}"
                ).format(relationship, target_context.name or superordinate_id, relationship_denial),
                break_loop=False,
            )

        caller_ctxid = self.agent.context.id
        target_label = target_context.name or superordinate_id
        target_display_override = _normalize_display_text(kwargs.get("_target_display_name_override"))
        if verified_reply and target_display_override:
            target_label = target_display_override
        caller_name = _source_display_name(self.agent.context, config, target_id=superordinate_id)

        # Disabled relationship fallback: send the full message as context-only
        # Info instead of prompting the target or sending a lightweight "has sent
        # you a message" notification. Verified reverse replies bypass this
        # fallback and keep their original Reply/Type.
        if parent_notification_fallback:
            delivery_type = "Info"
            message_type = "Info"

        keep_everybody_in_the_loop = _setting_enabled(
            config,
            "keep_everybody_in_the_loop",
            True,
        )
        visible_truncate_size = _visible_truncate_size(config)
        hidden_delivery = bool(kwargs.get("_hidden"))
        if hidden_delivery:
            # Hidden delivery: send ONLY to the final recipient. Skip source/
            # intermediate observer copies entirely so the reverse-reply stub
            # does not double-post to chats that already received the full
            # Info delivery in the preceding step.
            informed_intermediates: list[str] = []
        else:
            source_observer_message = "Monologue details sent." if verified_reply else None
            informed_intermediates = _inform_hierarchy_intermediates(
                caller_ctxid,
                caller_name,
                superordinate_id,
                target_label,
                message or "",
                message_type,
                include_intermediaries=keep_everybody_in_the_loop,
                source_observer_message=source_observer_message,
                visible_truncate_size=visible_truncate_size,
            )

        forwarded_message = _prompt_envelope(
            caller_name,
            caller_ctxid,
            message or "",
            message_type,
        )

        if hidden_delivery:
            # Generate a stable inbound id locally so communicate() / pending
            # route metadata still correlate, without creating a visible chat
            # row in the recipient via _display_inbound_message.
            inbound_message_id = str(uuid.uuid4())
        else:
            # Visible recipient row may be truncated for readability when the
            # delivery is a non-Info prompt. Info final recipient visible rows
            # are left unchanged so the memory + visible content stay aligned
            # for context-only deliveries. The full forwarded_message is still
            # used for communicate() so the prompt the recipient processes is
            # never truncated.
            if delivery_type.lower() == "info":
                visible_forwarded_message = forwarded_message
            else:
                visible_forwarded_message = _truncate_body_in_envelope(
                    forwarded_message, visible_truncate_size
                )
            inbound_message_id = _display_inbound_message(target_context, visible_forwarded_message)

        # Type=Info is context-only delivery even for the final To agent: show it
        # and add it to history/context, but do not trigger processing.
        if delivery_type.lower() == "info":
            history_added = _add_context_message_without_prompt(
                target_context,
                forwarded_message,
                inbound_message_id,
            )
            return Response(
                message="Info delivered to {} '{}' without prompting.".format(relationship, target_label),
                break_loop=False,
                additional={
                    "superordinate_id": superordinate_id,
                    "relationship": relationship,
                    "parent_notification_fallback": parent_notification_fallback,
                    "informed_intermediates": informed_intermediates,
                    "keep_everybody_in_the_loop": keep_everybody_in_the_loop,
                    "delivery_type": delivery_type,
                    "reply": message_type,
                    "prompted_target": False,
                    "target_history_added": history_added,
                },
            )

        skip_reverse_route = bool(kwargs.get("_skip_reverse_route"))
        if not skip_reverse_route:
            _remember_pending_reply_route(
                target_context,
                inbound_message_id=inbound_message_id,
                source_id=caller_ctxid,
                source_name=caller_name,
                target_id=superordinate_id,
                target_name=target_label,
                reply=message_type,
            )

        # communicate() handles both cases:
        # - If target is idle: starts a new task and returns it
        # - If target is running: sets intervention message on the running agent
        target_context.communicate(UserMessage(message=forwarded_message, id=inbound_message_id))

        # Do not wait here. The target's process_chain_end hook will route its
        # final response back to the original From agent according to the stored
        # route metadata / inbound envelope's Reply value.
        return Response(
            message=(
                "Message delivered to {} '{}'. Reply routing will occur when "
                "the target finishes its monologue."
            ).format(relationship, target_label),
            break_loop=False,
            additional={
                "superordinate_id": superordinate_id,
                "relationship": relationship,
                "parent_notification_fallback": parent_notification_fallback,
                "informed_intermediates": informed_intermediates,
                "keep_everybody_in_the_loop": keep_everybody_in_the_loop,
                "delivery_type": delivery_type,
                "reply": message_type,
                "prompted_target": True,
                "skip_reverse_route": skip_reverse_route,
                "hidden_delivery": hidden_delivery,
                "visible_truncate_size": visible_truncate_size,
            },
        )

    async def _dispatch_group_turn(self, *, group_ctx, body, config, kwargs):
        """Fan out a single group turn to the Group's members.

        The author is the calling context. Members explicitly addressed are
        prompted (full body); all other members receive a context-only Info
        observer copy. The Group node's own transcript records the author row.
        Visible rows honor visible_message_body_truncate_size; memory/context
        and prompt payloads are always full.
        """
        from usr.plugins.a0_superordinates.helpers.groups import (
            member_ids as _member_ids,
            resolve_addressees as _resolve_addressees,
            facilitator_id as _facilitator_id,
            pending_increment as _pending_increment,
            pending_decrement as _pending_decrement,
            pending_is_empty as _pending_is_empty,
            round_table_enabled as _round_table_enabled,
            active_round as _active_round,
            set_active_round as _set_active_round,
        )

        author_ctx = self.agent.context
        author_id = author_ctx.id
        author_name = _source_display_name(author_ctx, config, target_id=group_ctx.id)
        group_id = group_ctx.id
        group_name = group_ctx.name or group_id
        visible_truncate_size = _visible_truncate_size(config)
        default_mode = str(
            (group_ctx.data or {}).get("group_default_addressee_mode")
            or config.get("group_default_addressee_mode")
            or "explicit"
        ).strip().lower()

        force_announce = bool(kwargs.get("_group_announce_only")) or bool(
            kwargs.get("_verified_superordinate_reply")
        )
        if force_announce:
            # Reflowed member replies (and explicit announce-only turns) never
            # re-prompt members. This prevents cascading fan-out loops: the
            # reply is posted to the group transcript and shared with members
            # as context-only Info, consistent with the hidden-stub/no-cascade
            # contract used elsewhere in this plugin.
            addressees, announce_only = [], True
        else:
            structured = kwargs.get("addressees")
            addressees, announce_only = _resolve_addressees(
                group_ctx, body, structured=structured, default_mode=default_mode
            )
        addressee_set = set(addressees)

        members = [m for m in _member_ids(group_ctx) if m != author_id]

        # Round-table initial-post trigger. If round-table is enabled on this
        # Group AND the current post is a real prompt (not announce-only) AND
        # the computed rotation contains >= 2 members, serialize the fan-out:
        # start a new active round, prompt only the first member, and record
        # the state so later reflows advance the rotation. Specific @mention
        # subsets of a single member still bypass the round (direct 1:1).
        rt_flag = bool(_round_table_enabled(group_ctx))
        rt_timeout_seconds = int(config.get("round_table_timeout_seconds") or 180)
        rt_round_started = False
        if (
            rt_flag
            and not announce_only
            and not force_announce
            and (body or "").strip()
        ):
            # Rotation order mirrors the group_members list order (sidebar order).
            # Only members who are addressees of this turn rotate.
            rotation = [m for m in members if m in addressee_set]
            if len(rotation) >= 2:
                # Establish the active round and reduce addressee_set so the
                # main fan-out below only prompts the first speaker. The rest
                # of the group receives Info envelopes (context-only) as
                # usual, and will see each prior reply reflow into their
                # context before their own turn comes up.
                import time as _time
                active_data = {
                    "body": body or "",
                    "author_id": author_id,
                    "author_name": author_name,
                    "members_order": rotation,
                    "index": 0,
                    "current_member": rotation[0],
                    "started_at": _time.time(),
                    "timeout_seconds": rt_timeout_seconds,
                }
                _set_active_round(group_ctx, active_data)
                addressees = [rotation[0]]
                addressee_set = {rotation[0]}
                rt_round_started = True
                # Schedule a timeout check so a stalled first speaker does not
                # halt the rotation. The task is best-effort; re-checks state
                # before acting so a timely reply is never double-counted.
                if rt_timeout_seconds > 0:
                    import asyncio as _asyncio
                    _asyncio.create_task(
                        self._round_table_timeout_check(
                            group_ctx.id, rotation[0], rt_timeout_seconds,
                            visible_truncate_size, rt_timeout_seconds,
                        )
                    )

        # 1) Record the author row on the Group transcript (visible + memory).
        group_turn_id = str(uuid.uuid4())
        author_header = f'{{From: "{author_name}" ({author_id}), Group: "{group_name}" ({group_id})}}'
        author_envelope = f"{author_header}\n\n{body or ''}"
        visible_author = _truncate_body_in_envelope(author_envelope, visible_truncate_size)
        g_msg_id = _display_inbound_message(group_ctx, visible_author)
        # The Group context is not actively processing a user prompt here; we are
        # just appending a transcript row. Do NOT overwrite its last_user_message
        # or we risk misrouting a later process_chain_end on the Group itself.
        _add_context_message_without_prompt(
            group_ctx, author_envelope, g_msg_id, update_last_message=False
        )

        # 2) Facilitator trigger: a Group may nominate a single member to act as
        # the facilitator. When set, the facilitator receives traffic as a
        # Prompt instead of context-only Info, but only when the Group is quiet
        # (no member currently has a pending group prompt from this Group).
        # This gives us "at most one facilitator prompt per wave": the initial
        # external post prompts the facilitator (if quiet), and the final
        # reflow after all addressees reply prompts them again (also if quiet).
        facilitator_allowed = bool(config.get("groups_allow_facilitator", True))
        facilitator = _facilitator_id(group_ctx) if facilitator_allowed else ""
        facilitator_prompted = False
        skip_members: set[str] = set()
        if (
            facilitator
            and facilitator != author_id
            and facilitator not in addressee_set
            and _pending_is_empty(group_ctx)
            and (body or "").strip()
        ):
            fac_ctx = AgentContext.get(facilitator)
            if fac_ctx:
                fac_name = fac_ctx.name or facilitator
                fac_env = _group_prompt_envelope(
                    author_name, author_id, group_name, group_id,
                    fac_name, facilitator, body, "Prompt",
                )
                fac_visible = _truncate_body_in_envelope(fac_env, visible_truncate_size)
                fac_msg_id = _display_inbound_message(fac_ctx, fac_visible)
                _remember_pending_reply_route(
                    fac_ctx,
                    inbound_message_id=fac_msg_id,
                    source_id=group_id,
                    source_name=group_name,
                    target_id=facilitator,
                    target_name=fac_name,
                    reply="GroupTurn",
                )
                _pending_increment(group_ctx, facilitator)
                fac_ctx.communicate(UserMessage(message=fac_env, id=fac_msg_id))
                facilitator_prompted = True
                # The facilitator already has this message; skip their Info row.
                skip_members.add(facilitator)

        prompted: list[str] = []
        informed: list[str] = []
        for member_id in members:
            if member_id in skip_members:
                continue
            member_ctx = AgentContext.get(member_id)
            if not member_ctx:
                continue
            member_name = member_ctx.name or member_id
            is_addressee = member_id in addressee_set
            if is_addressee and not announce_only:
                env = _group_prompt_envelope(
                    author_name, author_id, group_name, group_id,
                    member_name, member_id, body, "Prompt",
                )
                visible_env = _truncate_body_in_envelope(env, visible_truncate_size)
                inbound_id = _display_inbound_message(member_ctx, visible_env)
                # Register a reverse route so the member's reply reflows into
                # the Group as a new turn authored by the member. The router
                # detects the Group field and re-dispatches.
                _remember_pending_reply_route(
                    member_ctx,
                    inbound_message_id=inbound_id,
                    source_id=group_id,
                    source_name=group_name,
                    target_id=member_id,
                    target_name=member_name,
                    reply="GroupTurn",
                )
                # Count this member as participating in the Group for debounce
                # purposes. Decremented in process_chain_end when their reply
                # reflows into the Group.
                _pending_increment(group_ctx, member_id)
                member_ctx.communicate(UserMessage(message=env, id=inbound_id))
                prompted.append(member_id)
            else:
                env = _group_info_envelope(
                    author_name, author_id, group_name, group_id,
                    member_name, member_id, body,
                )
                visible_env = _truncate_body_in_envelope(env, visible_truncate_size)
                inbound_id = _display_inbound_message(member_ctx, visible_env)
                # Group announce/observer deliveries must NOT overwrite the
                # member's agent.last_user_message. Members prompted earlier in
                # this fan-out (or in any concurrent group turn) may still be
                # processing their own inbound; clobbering last_user_message
                # here causes their process_chain_end to misroute (symptom:
                # only the first replying member's response reaches the group).
                _add_context_message_without_prompt(
                    member_ctx, env, inbound_id, update_last_message=False
                )
                informed.append(member_id)

        # Round-table reflow-advance. When this call is a reflow (announce
        # fan-out of a completed member's reply) AND a round is currently in
        # progress AND the responding author is the current round member,
        # advance to the next speaker. The pending counter has already been
        # decremented in the reflow hook (process_chain_end) before this
        # dispatch ran, so pending_is_empty here reflects post-completion.
        rt_advanced_to = None
        if rt_flag and force_announce:
            ar = _active_round(group_ctx)
            if (
                ar
                and ar.get("current_member") == author_id
                and _pending_is_empty(group_ctx)
            ):
                next_index = int(ar.get("index") or 0) + 1
                members_order = list(ar.get("members_order") or [])
                if next_index < len(members_order):
                    next_member_id = members_order[next_index]
                    ar["index"] = next_index
                    import time as _time
                    ar["started_at"] = _time.time()
                    ar["current_member"] = next_member_id
                    _set_active_round(group_ctx, ar)
                    await self._round_table_prompt_member(
                        group_ctx=group_ctx,
                        active_round_data=ar,
                        member_id=next_member_id,
                        visible_truncate_size=visible_truncate_size,
                        timeout_seconds=rt_timeout_seconds,
                    )
                    rt_advanced_to = next_member_id
                else:
                    # Rotation complete.
                    _set_active_round(group_ctx, None)

        return Response(
            message=(
                "Group turn delivered to '{}': prompted {}, informed {}{}.".format(
                    group_name,
                    len(prompted),
                    len(informed),
                    " (+facilitator)" if facilitator_prompted else "",
                )
            ),
            break_loop=False,
            additional={
                "group_id": group_id,
                "group_turn_id": group_turn_id,
                "addressees": addressees,
                "announce_only": announce_only,
                "prompted_members": prompted,
                "informed_members": informed,
                "facilitator_id": facilitator,
                "facilitator_prompted": facilitator_prompted,
                "visible_truncate_size": visible_truncate_size,
                "round_table_enabled": rt_flag,
                "round_table_round_started": rt_round_started,
                "round_table_advanced_to": rt_advanced_to,
            },
        )

    async def _round_table_prompt_member(
        self, *, group_ctx, active_round_data, member_id, visible_truncate_size,
        timeout_seconds,
    ):
        """Prompt the given member with the original round body and schedule
        a timeout check. Used by the reflow-advance branch and the timeout
        handler to continue a serial Round-table rotation.
        """
        from usr.plugins.a0_superordinates.helpers.groups import (
            pending_increment as _pending_increment,
        )
        member_ctx = AgentContext.get(member_id)
        if not member_ctx:
            return False
        member_name = member_ctx.name or member_id
        author_name = str(active_round_data.get("author_name") or "")
        author_id = str(active_round_data.get("author_id") or "")
        body = str(active_round_data.get("body") or "")
        group_name = group_ctx.name or group_ctx.id
        group_id = group_ctx.id
        env = _group_prompt_envelope(
            author_name, author_id, group_name, group_id,
            member_name, member_id, body, "Prompt",
        )
        visible_env = _truncate_body_in_envelope(env, visible_truncate_size)
        inbound_id = _display_inbound_message(member_ctx, visible_env)
        _remember_pending_reply_route(
            member_ctx,
            inbound_message_id=inbound_id,
            source_id=group_id,
            source_name=group_name,
            target_id=member_id,
            target_name=member_name,
            reply="GroupTurn",
        )
        _pending_increment(group_ctx, member_id)
        member_ctx.communicate(UserMessage(message=env, id=inbound_id))
        if timeout_seconds and timeout_seconds > 0:
            import asyncio as _asyncio
            _asyncio.create_task(
                self._round_table_timeout_check(
                    group_id, member_id, timeout_seconds,
                    visible_truncate_size, timeout_seconds,
                )
            )
        return True

    async def _round_table_timeout_check(
        self, group_id, member_id, delay_seconds, visible_truncate_size,
        timeout_seconds,
    ):
        """Wait ``delay_seconds`` and skip ``member_id`` if they are still the
        current speaker in the active round. Idempotent and best-effort — if
        the member responded on time or the round changed, this is a no-op.
        On actual timeout, decrements pending, advances the round index, and
        prompts the next member (if any) or clears the round.
        """
        import asyncio as _asyncio
        from usr.plugins.a0_superordinates.helpers.groups import (
            pending_decrement as _pending_decrement,
            active_round as _active_round,
            set_active_round as _set_active_round,
        )
        try:
            await _asyncio.sleep(max(0, int(delay_seconds)))
        except Exception:
            return
        group_ctx = AgentContext.get(group_id)
        if not group_ctx:
            return
        ar = _active_round(group_ctx)
        if not ar or ar.get("current_member") != member_id:
            return  # Member already responded or round changed; no-op.
        # Timeout: decrement pending to free the quiet state and record a skip.
        _pending_decrement(group_ctx, member_id)
        try:
            import logging
            logging.getLogger("a0.superordinates.round_table").warning(
                "[GROUP_ROUND_TABLE] member '%s' timed out after %ss; "
                "advancing round in group '%s'",
                member_id, timeout_seconds, group_id,
            )
        except Exception:
            pass
        members_order = list(ar.get("members_order") or [])
        next_index = int(ar.get("index") or 0) + 1
        if next_index < len(members_order):
            next_member_id = members_order[next_index]
            ar["index"] = next_index
            ar["current_member"] = next_member_id
            import time as _time
            ar["started_at"] = _time.time()
            _set_active_round(group_ctx, ar)
            await self._round_table_prompt_member(
                group_ctx=group_ctx,
                active_round_data=ar,
                member_id=next_member_id,
                visible_truncate_size=visible_truncate_size,
                timeout_seconds=timeout_seconds,
            )
        else:
            _set_active_round(group_ctx, None)
