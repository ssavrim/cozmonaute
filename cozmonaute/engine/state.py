"""Needs and animation selection with session-owned admission and time."""

from cozmonaute.pycozmo_ext.anim_library import select_member
from cozmonaute.pycozmo_ext.decision.needs import ActionDelta, Bracket, NeedId, NeedsConfig, NeedsModel, ThresholdRate


class Needs:
    def __init__(self, clock, rng):
        self.clock = clock
        self.last = clock()
        self.elapsed = 0.0
        self.offline_elapsed = 0.0
        rates = {NeedId.REPAIR: .12, NeedId.ENERGY: .4, NeedId.PLAY: .6}
        config = NeedsConfig(
            maximum=100,
            minimum=0,
            decay_period_seconds=1,
            initial_levels=dict.fromkeys(NeedId, 85),
            brackets={need: {Bracket.FULL: 80, Bracket.NORMAL: 50, Bracket.WARNING: 25}
                      for need in NeedId},
            connected_rates={need: [ThresholdRate(0, rate)] for need, rate in rates.items()},
            unconnected_rates={need: [ThresholdRate(0, .1)] for need in NeedId},
            connected_modifiers=dict.fromkeys(NeedId, ()),
            fullness_cooldown_seconds=dict.fromkeys(NeedId, 20),
            broken_part_thresholds=[],
            actions={
                name: ActionDelta(name, {need: deltas.get(need, 0) for need in NeedId},
                                  dict.fromkeys(NeedId, 0), 0)
                for name, deltas in {
                    'feed': {NeedId.ENERGY: 100, NeedId.PLAY: 100},
                    'social': {NeedId.PLAY: 10},
                    'charging': {NeedId.ENERGY: 5},
                    'maintenance': {NeedId.REPAIR: 100},
                }.items()
            })
        self.model = NeedsModel(config, clock=lambda: self.elapsed, rng=rng)

    def update(self, connected):
        """Apply the interval using its previous connection state."""
        now = self.clock()
        delta = max(0, now - self.last)
        if self.model.connected:
            self.elapsed += delta
        else:
            drift = min(delta, 7200 - self.offline_elapsed)
            self.elapsed += drift
            self.offline_elapsed += drift
        if connected:
            self.offline_elapsed = 0.0
        self.last = now
        self.model.update()
        self.model.connected = connected

    def replenish(self, action):
        self.update(self.model.connected)
        self.model.apply_action(action)

    def feed(self):
        self.replenish('feed')


class Variants:
    def __init__(self, clock, rng):
        self.clock, self.rng = clock, rng
        self.cooldowns = {}
        self.last = None

    def choose(self, members, mood, head):
        """Use the strict fork picker with a scratch ledger until admission."""
        alternatives = [member for member in members if member.name != self.last]
        now = self.clock()
        for pool in (alternatives, members):
            if pool:
                member = select_member(pool, cooldowns=self.cooldowns.copy(), now=now,
                                       mood=mood, head_angle_rad=head, rng=self.rng, strict=True)
                if member is not None:
                    return member
        return None

    def admit(self, member):
        if member is not None:
            self.last = member.name
            self.cooldowns[member.name] = self.clock() + member.cooldown_time
