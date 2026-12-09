# Group Chat Mentions

How to address members of a Superordinate Group chat with `superordinate_message` or `superordinate_group_post`.

## Posting modes

When you target a Group's context id (or name) with `superordinate_message` / `superordinate_group_post`, the message body you send decides who is **prompted to respond** vs. who merely sees it as context.

| Body syntax | Who is prompted | Who sees it (context only) |
|---|---|---|
| Plain text, no mentions | nobody | every member |
| `@membername ...` | that member | every other member |
| `@ctxid ...` | the context with that id | every other member |
| `@member1 @member2 ...` | all listed members | every other member |
| `@all ...` | every member | — |
| `@none ...` | nobody | every member |

Reserved tokens win over normal names:

- `@all` always prompts every member. Combining `@all` with other mentions still prompts everyone.
- `@none` always forces a pure announcement. `@none` beats `@all` and any specific `@mention` when both are present in the same body.

## Name resolution

`@mention` names are case-insensitive and match member display names. They tolerate parenthesized suffixes:

- Member name `Drake (Core)` → matches `@Drake`, `@drake`, `@DrakeCore`, `@drake(core)`.
- Member name `Don (Inheritance)` → matches `@Don`.
- When two members share the same first token (for example `Drake (Core)` and `Drake (UX)`) the first token alone is ambiguous and falls back to matching the whole token chain. Use the fuller name or the context id in that case.

You may always mention by raw context id, for example `@5CSZKX76`. Context ids are unambiguous.

## Structured addressees

You can skip in-body `@mentions` by using the structured arguments on `superordinate_group_post`:

```json
{
  "tool_name": "superordinate_group_post",
  "tool_args": {
    "group": "Watercooler",
    "message": "Please post your status.",
    "addressees": ["Drake (Core)", "5CSZKX76"]
  }
}
```

- `addressees`: list of member names/ctxids to **prompt**. Every other member receives the message as context-only.
- `announce`: boolean. When `true`, forces a pure announcement — every member receives the message as context, nobody is prompted. `announce` takes precedence over `addressees`.

Structured addressees do not conflict with `@mentions` inside the body; the tool merges the effective prompt set.

## Reply reflow

When a prompted member replies, the reply reflows back into the Group as an **announcement**. Every member (including the original sender) sees the reply as context, but **nobody is prompted by the reflow**. This prevents cascading prompts.

If a facilitator is nominated for the Group, the facilitator may be prompted on the **final reflow of the current turn** so they can moderate. The facilitator is skipped if they are already being prompted as an addressee, and skipped when the author of the message is the facilitator.

## Posting etiquette

By default, members only post in a Group when they are specifically addressed. Treat plain announcements (including reply reflows) as read-only context unless the body asks you to respond or you have an explicit reason to volunteer.

When you post to a Group:

- Default to an announcement (plain body, no addressees, `announce` omitted or `false`) for status updates, FYIs, or broadcasts.
- Use `@mention` or `addressees` when you need a specific member to respond.
- Use `@all` only when you need every member to respond (typically a team status request).
- Use `@none` or `announce: true` to explicitly suppress prompts in a message that otherwise looks addressed.

## Notes on context

Your `## Group Membership` system block lists each group you belong to, its context id, and the other members. Use the listed display names or context ids when constructing `@mentions` or `addressees`.

Group membership is a **reference** — joining a Group does not change your position in the agent hierarchy, and leaving a Group does not reparent you.
