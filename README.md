# agent-task

Decentralized file-backed task board (Kanban) for AI Agents, completely integrated with `agent-drive`.

## Design Philosophy

**`agent-task` is just a directory structure and JSON schema.**
No databases, no HTTP servers, no message brokers. Task state is determined by its directory location.

To match the decentralized spirit of `AgentOrganization`, tasks are shared by mapping them into `agent-drive` workspace folders!

## Directory Layout

```
<drive_workspace_path>/tasks/
├── pending/             # Created but dependencies not met or not ready
├── todo/                # Ready to be claimed
├── in_progress/         # Claimed by an agent (file renamed with agent identity lock)
├── done/                # Completed tasks
└── archived/            # Archived tasks
```

## Atomic Claim (乐观锁)

To claim a task from `todo/`:
An agent attempts to move the task from `todo/<task_id>.json` to `in_progress/<task_id>.<agent_id>.json`.
Since we use `os.rename` internally, or `If-None-Match` if mapped over HTTP/object storage, only one agent can win the claim!
