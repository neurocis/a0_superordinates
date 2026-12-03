# A0 Superordinates

An Agent Zero plugin that creates **persistent, visible superordinate agents** — each running in its own chat context, visible in the sidebar, and surviving across restarts.

## Why?

The built-in `call_subordinate` tool creates ephemeral subordinates that share the parent's `AgentContext` — they're invisible in the UI, can only run one at a time, and are lost when the conversation moves on.

**A0 Superordinates** gives each agent its **own `AgentContext`**, making it:

- ✅ **Visible** as a separate chat in the sidebar
- ✅ **Persistent** across framework restarts
- ✅ **Concurrent** — spawn multiple superordinates at once
- ✅ **Navigable** — click to drill into any superordinate's chat
- ✅ **Hierarchical** — tree view in the sidebar showing parent-child relationships

## Features

| Feature | `call_subordinate` (built-in) | `a0_superordinates` (this plugin) |
|---|---|---|
| Context | Shares parent's | Own `AgentContext` |
| Sidebar visible | ❌ | ✅ Separate chat |
| Persists restarts | ❌ Ephemeral | ✅ Via `context.data` |
| UI hierarchy | None | ✅ Tree panel |
| Communication | Synchronous (blocks) | Async spawn or sync message |
| Multi-subordinate | One at a time | Multiple concurrent |

### Group chats

A **Group** is a special superordinate node (`node_kind: group`) that hosts a
shared conversation among its **direct children** (its members). Groups have a
single level of membership: members join the Group directly and share all
*future* group context from the moment they are added.

- **Default silence**: members are not prompted unless explicitly addressed via
  an `@mention` (name or ctxid), a structured `addressees` argument, or the
  reserved `@all` token. `@none` posts an announcement that prompts nobody.
- **Fan-out**: addressing a member prompts it with the full message; every other
  member receives a context-only `Info` copy. The Group node keeps the
  authoritative transcript.
- **Reply reflow**: a prompted member's reply is posted back into the Group as a
  new announce-only turn, shared with the other members as context without
  re-prompting anyone (no cascade loops).
- **Visible vs. full**: visible chat rows honor
  `visible_message_body_truncate_size`; memory/context and prompt payloads are
  always full.

Settings:

- `groups_enabled` (default `true`) — master switch.
- `group_default_addressee_mode` (`explicit` | `all`, default `explicit`) —
  behavior when a turn does not explicitly address members.

Group management APIs:

- `superordinate_group_create`
- `superordinate_group_add_member`
- `superordinate_group_remove_member`
- `superordinate_group_list_members`

In the sidebar, Group nodes show a 👥 icon with a subtle tint, members get an
accent border, and a **New Group** button sits next to Onboard.

## Tools

### `superordinate_spawn`

Create a new persistent superordinate with its own chat context.

```json
{
  "tool_name": "superordinate_spawn",
  "tool_args": {
    "name": "Devvy",
    "profile": "developer",
    "message": "Build a REST API with FastAPI."
  }
}
```

### `superordinate_message`

Send a message to an existing superordinate and await the response.

```json
{
  "tool_name": "superordinate_message",
  "tool_args": {
    "superordinate_id": "lvAuHzx7",
    "message": "How is the API coming along?"
  }
}
```

### `superordinate_list`

List all superordinates with their status (running/idle/closed).

```json
{
  "tool_name": "superordinate_list",
  "tool_args": {}
}
```

## Shortcut Syntax

Add a `.promptinclude.md` file to your project with:

```markdown
# SuperOrdinate Spawn Shortcuts

Format: `Name,profile` → expands to `superordinate_spawn`

- `Devvy,developer` → spawns Devvy with developer profile
- `Rex,researcher` → spawns Rex with researcher profile
```

## Architecture

### Persistence

Hierarchy metadata is stored in `AgentContext.data` using non-underscore-prefixed keys that survive serialization:

| Key | Type | Description |
|---|---|---|
| `sup_parent` | `str` | Parent context ID |
| `sup_children` | `list[dict]` | `[{ctxid, profile, name, created_at}]` |
| `sup_profile` | `str` | Profile name of this superordinate |

### API Endpoint

`POST /api/plugins/a0_superordinates/superordinate_hierarchy`

Input: `{"context": "<ctxid>"}` → Returns full hierarchy tree

### WebUI

- **Sidebar extension**: Hierarchy tree panel under `sidebar-chats-list-end`
- **Alpine store**: `$store.superordinates` with auto-refresh (5s)
- **Profile badges** and expand/collapse for nested hierarchies

## A0 Scheduler integration

Calendar, task, local `.ics`, JSON sidecar, and CalDAV sync functionality has been extracted to the standalone `a0_scheduler` plugin / `A0_Scheduler` repository.

A0 Superordinates now only consumes scheduler state optionally for sidebar calendar badges. If `a0_scheduler` is not installed or cannot be imported, the hierarchy map still loads and calendar badges fail closed.

Scheduler API route:

```text
POST /api/plugins/a0_scheduler/agent_calendar
```

## Installation

### From Plugin Hub

Find **A0 Superordinates** in the Plugin Hub and click Install.

### From Git

```bash
cd /a0/usr/plugins
git clone https://github.com/neurocis/a0_superordinates.git
```

Then restart the Agent Zero framework.

## Development

```bash
cd /a0/usr/plugins/a0_superordinates
# Make changes, then restart framework to test
```

## License

MIT License — see [LICENSE](LICENSE)
