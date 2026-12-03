### superordinate_group_post
convenience tool for posting to a Superordinate **Group** chat without hand-building `@mention` syntax.
use this only when you are a member of a group (see `## Group Membership` in your system context) or you otherwise know a Group's id/name.
args: `group`, `message`, optional `addressees`, optional `announce`
- `group`: the Group's context id or name (required)
- `message`: the message body to post (required)
- `addressees`: optional list (or comma/space separated string) of member names/ctxids to PROMPT; everyone else receives the message as context-only Info
- `announce`: optional boolean; when true forces a pure announcement (like `@none`) — every member gets the message as context, nobody is prompted; `announce` wins over `addressees`
behavior:
- a plain post (no `addressees`, `announce` not set) follows the Group's default addressee mode (`explicit` -> announcement)
- underlying group fan-out, reference-only membership, visible-body truncation, and no-cascade reply behavior are inherited from `superordinate_message`
- by default you only respond in a group when you are specifically addressed
equivalent to calling `superordinate_message` against the Group with the matching `@mention`/`@none` convention; prefer this tool when you want explicit structured args.
announce example:
~~~json
{
  "thoughts": ["Share an update with the whole group, no reply needed."],
  "headline": "Announcing to the group",
  "tool_name": "superordinate_group_post",
  "tool_args": {
    "group": "Watercooler",
    "message": "Heads up team: the reference model is live.",
    "announce": true
  }
}
~~~
prompt-specific-members example:
~~~json
{
  "thoughts": ["I need Drake and Don to respond in the group."],
  "headline": "Prompting specific group members",
  "tool_name": "superordinate_group_post",
  "tool_args": {
    "group": "vPAnlJpK",
    "message": "Please post your current status.",
    "addressees": ["Drake (Core)", "5CSZKX76"]
  }
}
~~~