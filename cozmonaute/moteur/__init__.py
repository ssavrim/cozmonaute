"""Pure original-mode decisions, with a journal supplied by the session."""

import os


def original_enabled(environ=None):
    return (os.environ if environ is None else environ).get('COZMONAUTE_MOTEUR') == 'original'
