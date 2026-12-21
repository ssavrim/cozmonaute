"""Integration tests: several parts wired together in process: a real RobotSession with a fake robot client, threads, the HTTP server or the realtime channel, memory databases on disk, child processes."""

# The fake robot clients need no time to receive the disconnect packet; the real pause
# (RobotSession.DISCONNECT_FLUSH_S, 0.3 s) cost about 200 s of this level.
from cozmonaute.robot import RobotSession

RobotSession.DISCONNECT_FLUSH_S = 0
