"""Read-only interpretation of reported firmware metadata, never authenticity.

Reference digests are facts read from the 2381 firmware header and matched to
the historical robot report. They are not a specification of every PyCozmo
packet and cannot establish physical compatibility or signing authenticity.
"""
from cozmonaute.i18n import _
import json
import re


SCHEMA_FIELDS = {'engine_to_robot': 'messageEngineToRobotHash',
                 'robot_to_engine': 'messageRobotToEngineHash'}
REFERENCE_SCHEMAS_2381 = {'engine_to_robot': '9e4a965ace4e09d86997b87ba14235d5',
                          'robot_to_engine': 'a259247f16231db440957215baba12ab'}


def firmware_identity(value):
    """Allowlist bounded public identity fields; discard signatures and extras."""
    result = {'state': 'unavailable', 'version': None, 'build': None, 'time': None,
              'date': None, 'schemas': {}, 'issues': []}
    if value is None:
        return result
    if isinstance(value, (str, bytes)):
        if len(value) > 8192:
            result.update(state='invalid', issues=[_('Metadata too long.')])
            return result
        try:
            value = json.loads(value)
        except (ValueError, UnicodeError, RecursionError):
            result.update(state='invalid', issues=[_('Unreadable JSON metadata.')])
            return result
    if not isinstance(value, dict):
        result.update(state='invalid', issues=[_('Metadata must be a JSON object.')])
        return result
    for field in ('version', 'time'):
        if field not in value:
            continue
        number = value[field]
        if type(number) is int and 0 <= number <= 0xffffffff:
            result[field] = number
        else:
            result['issues'].append(_('Invalid numeric field: {field}', field=field))
    for field, limit in (('build', 64), ('date', 80)):
        if field not in value:
            continue
        text = value[field]
        if isinstance(text, str) and 0 < len(text) <= limit and all(char.isprintable() for char in text):
            result[field] = text
        else:
            result['issues'].append(_('Invalid text field: {field}', field=field))
    for name, field in SCHEMA_FIELDS.items():
        if field not in value:
            continue
        digest = value[field]
        if isinstance(digest, str) and re.fullmatch(r'[0-9a-fA-F]{32}', digest):
            result['schemas'][name] = digest.lower()
        else:
            result['issues'].append(_('Invalid schema digest: {name}', name=name))
    result['state'] = 'reported' if result['version'] is not None else 'invalid'
    if result['version'] is None:
        result['issues'].append(_('Integer version unavailable.'))
    return result


def describe_firmware(value, expected_version):
    identity = firmware_identity(value)
    version = identity['version']
    relation = 'unknown' if version is None else 'target' if version == expected_version else 'older' if version < expected_version else 'newer'
    if identity['build'] == 'FACTORY':
        message = _('Recovery firmware reported; available functions need checking.')
    else:
        message = {'unknown': _('Firmware version unavailable or invalid.'),
                   'target': _('Reported version matches the protocol target.'),
                   'older': _('Reported version is older than the protocol target.'),
                   'newer': _('Reported version is newer than the protocol target.')}[relation]
    reference = REFERENCE_SCHEMAS_2381 if expected_version == 2381 else None
    schemas = identity['schemas']
    schema_relation = ('different' if reference and any(schemas[k] != reference[k] for k in schemas)
                       else 'reference_match' if reference and set(schemas) == set(reference)
                       else 'unknown')
    return {**identity, 'expected_version': expected_version, 'version_relation': relation,
            'schema_relation': schema_relation, 'factory': identity['build'] == 'FACTORY',
            'compatibility_verified': False, 'message': message}
