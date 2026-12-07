# Memory and assistant

*Feasibility study for [`memoire.md`](../specs/memory.md). Cases: A3, B1, E4, I1, I2, I3, K5, K6, L6, A1.*

## Storage

- SQLite is in Python's standard library; FTS5 full-text search is included in current versions;
  `VACUUM` rewrites the file after deletion. Volume: 50,000 events of at most 4 KiB = < 200 MB, in
  practice much less. **F**.
- Memory **per robot** is necessary (birth happens once per robot): PyCozmo receives the robot's serial
  number on connection (`Client.serial_number`, verified in the code). **F**.

## Reading by an assistant

- The read-only MCP server opens the file read-only (`mode=ro`) in another process; SQLite handles one
  writer and concurrent readers (WAL mode). **F**.
- Cozmonaute uses command-line assistants (Claude, Codex) or an API, remote or local: what
  the assistant reads may leave the machine. Hence names are masked by default and each fact's nature is stated in
  responses. **F**.
- An assistant's **reflection** on memory (inspired by Generative Agents, a simulated world) is only a
  proposal, which the person accepts or rejects: **F**, at step 9.

## Absence and holidays

- Restore moods and needs using elapsed time, capped; a holiday mode freezes them: simple date arithmetic.
  **F**.

## Sources

- [SQLite FTS5](https://www.sqlite.org/fts5.html); [SQLite WAL](https://www.sqlite.org/wal.html).
- [Generative Agents](https://arxiv.org/abs/2304.03442).
