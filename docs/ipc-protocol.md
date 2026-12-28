# JSONL IPC v1

Local stdin/stdout transport; no ports. The engine writes only UTF-8 JSONL to stdout; stderr is diagnostics.
Every envelope has `protocol_version`, `message_type`, optional `request_id` and `job_id`, `timestamp` and `payload`.

Commands: `hello`, `create_job`, `create_manual_job`, `start_job`, `start_queue`, `finish_queue`, `cancel_job`,
`retry_job`, `get_state_snapshot`, `get_settings`, `set_settings`, `shutdown`.

Events: `hello`, `ready`, `ack`, `job_added`, `job_started`, `progress`, `job_cancelling`, `job_cancelled`,
`job_completed`, `job_failed`, `state_snapshot`, `settings_updated`, `backend_status`, `backend_error`.

`ready` carries version and capabilities. WPF rejects an incompatible protocol or a missing required
capability. A malformed message produces `backend_error` without ending the engine. A command is limited to
64 KiB. Messages carry control data, paths and small metadata, never media, base64, frames or arrays.
Shared fixtures: `contracts/events-v1.json`.
