"""Meeting someone new: the rencontre commands, poll and retries.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

from dataclasses import replace
import time
from ..i18n import _
from .common import RobotError


class MeetingMixin:
    """Meeting someone new: the rencontre commands, poll and retries."""

    # Provisional polling/retry intervals; validate on two physical robots.
    MEETING_POLL_S = .1
    MEETING_RETRY_S = .75

    def _init_meeting(self):
        from ..peer_meeting import Meeting
        self.meeting_transport = None
        self.meeting_pairing = None
        self.meeting_channel = None
        self.meeting = Meeting()
        self.meeting_error = None
        self.meeting_config = None
        self.meeting_peer_subject = None
        self.meeting_next_poll = self.meeting_next_send = 0.0
        self.meeting_seen_until = 0.0
        self.meeting_last_greeting = None
        self.meeting_final_confirm = None
        self.meeting_confirm_until = 0.0

    def _disable_meeting(self):
        from ..peer_meeting import cancel_pairing, disable, meeting_step
        if self.meeting_transport:
            self.meeting_transport.stop()
        self.meeting_transport = None
        if self.meeting_pairing:
            self.meeting_pairing = cancel_pairing(self.meeting_pairing)
        if self.meeting_channel:
            self.meeting_channel = disable(self.meeting_channel)
        self.meeting_pairing = self.meeting_channel = None
        self.meeting = meeting_step(self.meeting, 'stop', now=time.monotonic())
        self.meeting_seen_until = 0.0
        self.meeting_last_greeting = self.meeting_final_confirm = None

    def _meeting_status(self):
        from ..peer_meeting import ERRORS, channel_status
        enabled = bool(self.meeting_transport and self.meeting_transport.enabled)
        error = self.meeting_error
        if enabled and self.meeting_channel:
            error = error or channel_status(self.meeting_channel, now=time.monotonic())
        return {'enabled': enabled, 'paired': bool(enabled and self.meeting_channel),
                'state': self.meeting.phase if enabled and self.meeting_channel else ('pairing' if enabled else 'off'),
                'code': self.meeting_pairing.code if self.meeting_pairing else None,
                'local_confirmed': bool(self.meeting_pairing and self.meeting_pairing.local_confirmed),
                'interface': self.meeting_config.get('interface', '127.0.0.1') if self.meeting_config else None,
                'port': self.meeting_transport.address[1] if enabled else None,
                'peer': self.meeting_config.get('peer_address') if self.meeting_config else None,
                'peer_port': self.meeting_config.get('peer_port') if self.meeting_config else None,
                'meetings': self.meeting.meetings, 'familiar': self.meeting.familiar,
                'error': ERRORS.get(error), 'visual_detection': False}

    def _meeting_command(self, action, data, *, user=True):
        from .. import peer_meeting as protocol
        import hashlib
        import secrets
        now = time.monotonic()
        if 'enabled' in data and type(data['enabled']) is not bool:
            raise ValueError(_('Invalid meeting activation.'))
        operation = data.get('action', 'settings') if action == 'rencontre' else action.removeprefix('rencontre_')
        if operation in ('disable', 'stop') or data.get('enabled') is False:
            self._disable_meeting()
            self.meeting_error = None
        elif operation in ('settings', 'enable', 'start', 'interface'):
            if operation == 'interface' and data.get('enabled') is not True:
                # Interface selection alone never opens a socket.
                config = dict(self.meeting_config or {}, **{k: v for k, v in data.items() if k != 'action'})
                protocol.UDPTransport(config.get('interface', '127.0.0.1'), config.get('port', 41060),
                                      (config.get('peer_address', '127.0.0.1'), config.get('peer_port', 41061)))
                self._disable_meeting()
                self.meeting_config = config
                return self._meeting_status()
            if data.get('enabled') is not True and operation not in ('enable', 'start'):
                return self._meeting_status()
            config = {'interface': '127.0.0.1', 'port': 41060, **(self.meeting_config or {}),
                      **{k: data[k] for k in ('interface', 'port', 'peer_address', 'peer_port') if k in data}}
            transport = protocol.UDPTransport(config['interface'], config['port'],
                                               (config.get('peer_address'), config.get('peer_port')))
            self._disable_meeting()
            try:
                transport.start()
                pairing = protocol.start_pairing(enabled=True, entropy=secrets.token_bytes(64), now=now)
            except BaseException:
                transport.stop()
                raise
            self.meeting_config = config
            self.meeting_transport, self.meeting_pairing = transport, pairing
            # The operator's endpoint record is local only; fresh human pairing
            # is required before its familiarity can be reused.
            record = '{}:{}'.format(config['peer_address'], config['peer_port'])
            self.meeting_peer_subject = 'robot_pair:' + hashlib.sha256(record.encode()).hexdigest()[:24]
            facts = self.memoire.facts(self.meeting_peer_subject) if self.memoire.is_open else []
            count = next((f['valeur'] for f in facts if f['predicat'] == 'rencontres'
                          and f['nature'] == 'observation' and type(f['valeur']) is int), 0)
            self.meeting = protocol.Meeting(meetings=max(0, min(count, protocol.MAX_COUNTER)))
            self.meeting_error = None
            self.meeting_next_poll = self.meeting_next_send = 0.0
        elif operation in ('pair', 'confirm'):
            if not self.meeting_pairing:
                raise protocol.ProtocolError('not_paired')
            self.meeting_pairing = protocol.confirm_pairing(self.meeting_pairing, data.get('code'), now=now)
            self.meeting_final_confirm = protocol.pairing_packet(self.meeting_pairing, 'confirm', now=now)
            self.meeting_confirm_until = now + protocol.PAIRING_TTL_S
            self.meeting_transport.send(self.meeting_final_confirm)
        elif operation in ('seen', 'visible'):
            if not self.meeting_channel:
                raise protocol.ProtocolError('not_paired')
            if self.motion.stop_latched:
                raise RobotError(_('Stop is on: the meeting stays interrupted.'))
            self.meeting = protocol.meeting_step(self.meeting, 'resume', now=now)
            self.meeting_seen_until = now + protocol.SIGHTING_WINDOW_S
            self._meeting_send('seen', {}, now)
            self.meeting = protocol.meeting_step(self.meeting, 'local_seen', now=now,
                                                 counter=self.meeting_channel.sent)
        elif operation not in ('code', 'status'):
            raise ValueError(_('Unknown meeting command.'))
        return self._meeting_status()

    def _meeting_send(self, kind, data, now):
        from ..peer_meeting import encode
        self.meeting_channel, raw = encode(self.meeting_channel, kind, data,
                                           wall_time=self.memoire.clock(), now=now)
        self.meeting_transport.send(raw)

    def _meeting_tick(self, now):
        from .. import peer_meeting as protocol
        if not self.meeting_transport or now < self.meeting_next_poll:
            return
        self.meeting_next_poll = now + self.MEETING_POLL_S
        before = self.meeting.meetings
        try:
            raw = self.meeting_transport.poll()
            if raw is not None:
                if self.meeting_channel:
                    received = protocol.receive(self.meeting_channel, raw, wall_time=self.memoire.clock(), now=now)
                    self.meeting_channel = received.state
                    if received.message:
                        self.meeting_error = None
                        self.meeting_final_confirm = None
                        message = received.message
                        event = {'seen': 'peer_seen', 'greeting': 'peer_greeting'}.get(message.kind)
                        if event:
                            self.meeting = protocol.meeting_step(self.meeting, event, now=now,
                                                                 counter=message.counter, data=message.data)
                    elif protocol.decode(raw).get('type') != 'confirm':
                        self.meeting_error = received.error
                else:
                    received = protocol.receive_pairing(self.meeting_pairing, raw, now=now)
                    self.meeting_pairing = received.state
                    self.meeting_error = received.error
            if self.meeting_pairing and self.meeting_pairing.paired:
                self.meeting_pairing, self.meeting_channel = protocol.open_channel(self.meeting_pairing, now=now)
                self.meeting_pairing = None
                self.meeting_next_send = 0.0
            if self.meeting_channel:
                if protocol.channel_status(self.meeting_channel, now=now):
                    self.meeting = protocol.meeting_step(self.meeting, 'stop', now=now)
                    self.meeting_error = protocol.channel_status(self.meeting_channel, now=now)
                self.meeting = protocol.meeting_step(self.meeting, 'tick', now=now)
                request = protocol.greeting_request(self.meeting)
                if request:
                    self._meeting_send('greeting', request, now)
                    self.meeting = protocol.meeting_step(self.meeting, 'local_greeting', now=now, data=request)
                    self.meeting_last_greeting = (request, now + protocol.GREETING_WINDOW_S)
                if now >= self.meeting_next_send:
                    self.meeting_next_send = now + self.MEETING_RETRY_S
                    if self.meeting_final_confirm and now < self.meeting_confirm_until:
                        self.meeting_transport.send(self.meeting_final_confirm)
                    if self.meeting_last_greeting and now < self.meeting_last_greeting[1]:
                        self._meeting_send('greeting', self.meeting_last_greeting[0], now)
                    elif now < self.meeting_seen_until:
                        self._meeting_send('seen', {}, now)
                        self.meeting = protocol.meeting_step(self.meeting, 'local_seen', now=now,
                                                             counter=self.meeting_channel.sent)
                    else:
                        self._meeting_send('presence', {'nickname': 'Cozmo', 'stage': (self.life or {}).get('stade', 'adulte'),
                                                         'mood': 'neutre'}, now)
            elif now >= self.meeting_next_send:
                self.meeting_next_send = now + self.MEETING_RETRY_S
                pairing = self.meeting_pairing
                kind = 'confirm' if pairing.local_confirmed else ('reveal' if pairing.peer_commitment else 'commit')
                # Re-send commitment as well: the peer may have missed ours.
                self.meeting_transport.send(protocol.pairing_packet(pairing, 'commit', now=now))
                if pairing.peer_commitment:
                    self.meeting_transport.send(protocol.pairing_packet(pairing, 'reveal', now=now))
                if kind == 'confirm':
                    self.meeting_transport.send(protocol.pairing_packet(pairing, 'confirm', now=now))
            if self.meeting.meetings > before:
                if self.memoire.is_open and not self.life_paused:
                    # Enabling while disconnected must not reset persisted familiarity.
                    facts = self.memoire.facts(self.meeting_peer_subject)
                    stored = next((f['valeur'] for f in facts if f['predicat'] == 'rencontres'
                                   and f['nature'] == 'observation' and type(f['valeur']) is int), 0)
                    count = min(protocol.MAX_COUNTER, max(before, stored) + self.meeting.meetings - before)
                    self.meeting = replace(self.meeting, meetings=count)
                    self.memoire.set_fact(self.meeting_peer_subject, 'rencontres', self.meeting.meetings,
                                         'observation', 'cozmonaute', 1.)
                if (self.client and self.phase == 'connected' and not self.motion.stop_latched
                        and not self._robot_greeting_busy(now)):
                    self._companion_react('robot_greeting', self.client, now)
        except protocol.ProtocolError as exc:
            if exc.code == 'pairing_expired':
                self._disable_meeting()
            self.meeting_error = exc.code
