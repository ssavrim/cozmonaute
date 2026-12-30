"""Synthetic WWise sound banks and IMA ADPCM WEM files that PyCozmo's sound renderer reads.

No resource of the Cozmo application: the banks hold the subset of the version 120 layout that
``pycozmo.audiokinetic.hierarchy`` reads, written as in PyCozmo's own ``tests/test_wwise_audio.py``.
IMA ADPCM needs no Vorbis codebooks.
"""
import struct

from cozmonaute.pycozmo_ext import hierarchy as wh


def _props(values=None):
    values = values or {}
    pack = lambda k, v: struct.pack('<i' if k in wh._INT_PROPS else '<f', v)
    return bytes([len(values)]) + bytes(values) + b''.join(pack(k, v) for k, v in values.items()) + b'\0'


def _node_base(values=None):
    return (b'\0\0\0' + struct.pack('<II', 0, 0) + b'\0' + _props(values) +
            b'\0' + b'\0' + b'\0' * 6 + struct.pack('<I', 0) + struct.pack('<H', 0))


def _obj(obj_type, obj_id, body):
    return struct.pack('<BII', obj_type, len(body) + 4, obj_id) + body


def sound(obj_id, source_id, values=None):
    """A sound playing the media ``source_id`` (a .wem file of the audio directory)."""
    return _obj(2, obj_id, struct.pack('<IBIIB', 0x00040001, 1, source_id, 0, 0) + _node_base(values))


def play_event(event_id, action_id, target_id):
    """An event whose one action plays ``target_id``."""
    action = _obj(3, action_id, struct.pack('<HIB', (wh.ACTION_PLAY << 8) | 3, target_id, 0) + _props()
                  + b'\x04' + struct.pack('<I', 0))
    return [action, _obj(4, event_id, struct.pack('<I', 1) + struct.pack('<I', action_id))]


def bank(objects):
    hirc = struct.pack('<I', len(objects)) + b''.join(objects)
    return (b'BKHD' + struct.pack('<I', 24) + struct.pack('<IIIIII', 120, 1, 0, 0, 0, 0)
            + b'HIRC' + struct.pack('<I', len(hirc)) + hirc)


def ima_wem(level, frames, rate=22400):
    """IMA ADPCM WEM of a constant ``level`` lasting ``frames`` animation frames (a multiple of 3).

    35 blocks of 64 samples at 22,400 Hz are exactly 3 frames of 744 samples at the robot's 22,320 Hz.
    """
    if frames % 3:
        raise ValueError('frames must be a multiple of 3')
    blocks = frames // 3 * 35
    data = b''.join(struct.pack('<hbB', level, 0, 0) + bytes(32) for _ in range(blocks))
    fmt = struct.pack('<HHIIHHHH', 0x0002, 1, rate, rate * 0x24 // 64, 0x24, 4, 2, 0)
    chunks = b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data
    return b'RIFF' + struct.pack('<I', 4 + len(chunks)) + b'WAVE' + chunks


def write_sound_dir(audio_dir, events):
    """Write ``Cozmo.bnk`` and one .wem per media into ``audio_dir``.

    ``events`` maps event id -> (media id, constant level, frames): each event plays its media once.
    """
    audio_dir.mkdir(parents=True, exist_ok=True)
    objects = []
    for n, (event_id, (media_id, level, frames)) in enumerate(sorted(events.items())):
        objects += [sound(100 + n, media_id)] + play_event(event_id, 200 + n, 100 + n)
        (audio_dir / f'{media_id}.wem').write_bytes(ima_wem(level, frames))
    (audio_dir / 'Cozmo.bnk').write_bytes(bank(objects))


def media_bank(media):
    """A sound bank that only embeds media (DIDX and DATA chunks): media id -> WEM bytes."""
    didx, data = b'', b''
    for media_id, wem in media.items():
        didx += struct.pack('<III', media_id, len(data), len(wem))
        data += wem
    return (b'BKHD' + struct.pack('<I', 24) + struct.pack('<IIIIII', 120, 2, 0, 0, 0, 0)
            + b'DIDX' + struct.pack('<I', len(didx)) + didx + b'DATA' + struct.pack('<I', len(data)) + data)


def soundbanks_info(files, events=None, bank='Cozmo.bnk', embedded=None):
    """Text of a ``SoundbanksInfo.xml`` in the layout PyCozmo's ``soundbanksinfo`` reads.

    ``files`` maps media id -> source name (streamed .wem files named ``<id>.wem``); ``events`` maps event
    id -> event name; ``embedded`` maps media id -> source name of media embedded in a bank.
    """
    from xml.sax.saxutils import escape, quoteattr
    streamed = ''.join(f'<File Id="{ident}" Language="SFX"><ShortName>{escape(name)}</ShortName>'
                       f'<Path>{ident}.wem</Path></File>' for ident, name in files.items())
    included = ''.join(f'<Event Id="{ident}" Name={quoteattr(name)} ObjectPath={quoteattr(chr(92) + name)}/>'
                       for ident, name in (events or {}).items())
    referenced = ''.join(f'<File Id="{ident}"/>' for ident in files)
    memory = ''.join(f'<File Id="{ident}" Language="SFX"><ShortName>{escape(name)}</ShortName>'
                     f'<Path>{ident}.wem</Path></File>' for ident, name in (embedded or {}).items())
    return (f'<SoundBanksInfo><StreamedFiles>{streamed}</StreamedFiles><SoundBanks>'
            f'<SoundBank Id="393239870" Language="SFX"><ObjectPath>\\Cozmo</ObjectPath><ShortName>Cozmo</ShortName>'
            f'<Path>{bank}</Path><IncludedEvents>{included}</IncludedEvents>'
            f'<ReferencedStreamedFiles>{referenced}</ReferencedStreamedFiles>'
            f'<IncludedMemoryFiles>{memory}</IncludedMemoryFiles></SoundBank></SoundBanks></SoundBanksInfo>')
