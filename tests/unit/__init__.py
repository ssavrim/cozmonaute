"""Unit tests: one module or class in memory, with fakes; no robot session, thread, socket, process or database file."""

from support.environment import isolate_user_directories

isolate_user_directories()
