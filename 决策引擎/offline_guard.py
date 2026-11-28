"""Explicit process-local network guard for offline verification entry points."""
from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def no_network():
    audit = {'network_attempts_blocked': 0, 'successful_network_connections': 0}

    def blocked(*args, **kwargs):
        audit['network_attempts_blocked'] += 1
        raise RuntimeError('offline_network_forbidden')

    with patch('socket.socket.connect', blocked), patch('socket.socket.connect_ex', blocked), \
            patch('socket.create_connection', blocked), patch('socket.getaddrinfo', blocked):
        yield audit
