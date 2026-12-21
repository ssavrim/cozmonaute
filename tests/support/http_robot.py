"""Helpers shared by the unit, integration and system parts of test_http."""


class Robot:
    def __init__(self): self.actions = []
    def status(self): return {'phase': 'disconnected'}
    def command(self, action, data): self.actions.append((action, data))
    def connect(self, ip): self.actions.append(('connect', ip))
