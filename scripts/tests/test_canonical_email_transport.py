"""Offline adapter checks; no MCR imports, real data, credentials or provider calls."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('pilot_email_monitor', Path(__file__).resolve().parents[2]/'deploy/private-hosted/canonical_email_monitor.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
FAKE = 'https://hc-ping.com/00000000-0000-4000-8000-000000000000'
FAKE_FAILURE = 'https://hc-ping.com/00000000-0000-4000-8000-000000000001'
CONFIG = {'heartbeat': FAKE, 'failure': FAKE_FAILURE}


class AdapterTests(unittest.TestCase):
    def test_duplicate_check_endpoints_rejected(self):
        with patch.object(m, 'private_file', return_value=json.dumps({'heartbeat': FAKE, 'failure': FAKE})):
            with self.assertRaises(ValueError): m.configuration()

    def test_rejects_unscoped_endpoints(self):
        for value in ['http://hc-ping.com/00000000-0000-4000-8000-000000000000',
                      FAKE + '?data=anything', FAKE + '/fail',
                      'https://evil.test/00000000-0000-4000-8000-000000000000',
                      FAKE.replace('hc-ping.com', 'hc-ping.com:443'),
                      FAKE.replace('hc-ping.com', 'secret@hc-ping.com')]:
            with self.subTest(value=value), self.assertRaises(ValueError): m.endpoint(value)

    def test_redirect_refused(self):
        with self.assertRaises(ValueError): m.NoRedirect().redirect_request(None)

    def test_only_empty_gets_to_status_endpoint(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return b'OK'
        class Opener:
            def open(self, request, timeout):
                self.request = request; self.timeout = timeout; return Response()
        opener = Opener()
        with patch.object(m.urllib.request, 'build_opener', return_value=opener): m.signal(FAKE, True)
        self.assertEqual(opener.request.full_url, FAKE + '/fail')
        self.assertIsNone(opener.request.data)
        self.assertEqual(opener.request.get_method(), 'GET')
        self.assertEqual(opener.timeout, 10)

    def test_no_false_acknowledgement_on_200_not_found(self):
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, limit): return b'OK (not found)'
        with patch.object(m.urllib.request, 'build_opener') as opener:
            opener.return_value.open.return_value = Response()
            with self.assertRaises(ValueError): m.signal(FAKE, False)

    def test_healthy_heartbeat_does_not_clear_latched_failure(self):
        with patch.object(m, 'healthy'), patch.object(m, 'latch', return_value={'active': True}), patch.object(m, 'signal') as send:
            result = m.heartbeat(CONFIG)
        self.assertTrue(result['healthy']); self.assertTrue(result['failure_latched'])
        self.assertEqual([call.args[1] for call in send.call_args_list], [False, True])

    def test_unhealthy_heartbeat_signals_both_failures(self):
        with patch.object(m, 'healthy', side_effect=ValueError('unsafe')), patch.object(m, 'latch', return_value=None), patch.object(m, 'signal') as send:
            result = m.heartbeat(CONFIG)
        self.assertFalse(result['healthy'])
        self.assertEqual([call.args[1] for call in send.call_args_list], [True, True])

    def test_event_persisted_before_network_send(self):
        order = []
        with patch.object(m, 'contained'), patch.object(m, 'write_latch', side_effect=lambda value: order.append(('write', value['active']))), patch.object(m, 'signal', side_effect=lambda *args: order.append(('send', args[1]))):
            m.event(CONFIG)
        self.assertEqual(order, [('write', True), ('send', True)])

    def test_containment_failure_still_latches_and_delivers_event(self):
        with patch.object(m, 'contained', side_effect=ValueError('fence missing')), patch.object(m, 'write_latch') as write, patch.object(m, 'signal') as send:
            m.event(CONFIG)
        self.assertTrue(write.call_args.args[0]['active'])
        self.assertFalse(write.call_args.args[0]['containment_ok'])
        send.assert_called_once_with(FAKE_FAILURE, True)

    def test_broken_heartbeat_endpoint_does_not_suppress_failure_signal(self):
        attempted = []
        def send(url, down):
            attempted.append((url, down))
            if url == FAKE: raise ValueError('unacknowledged heartbeat')
        with patch.object(m, 'healthy'), patch.object(m, 'latch', return_value={'active': True}), patch.object(m, 'signal', side_effect=send):
            with self.assertRaises(ValueError): m.heartbeat(CONFIG)
        self.assertEqual(attempted, [(FAKE, False), (FAKE_FAILURE, True)])

    def test_acknowledgement_requires_current_event_and_resolved_units(self):
        with patch.object(m, 'healthy'), patch.object(m.subprocess, 'check_output', return_value=''), patch.object(m, 'latch', return_value={'active': True, 'id': 'new'}), patch.object(m, 'write_latch') as write:
            with self.assertRaises(ValueError): m.acknowledge(CONFIG, 'old')
            write.assert_not_called()
        with patch.object(m, 'healthy'), patch.object(m.subprocess, 'check_output', return_value='mcr-pilot-overdue-test.service failed'), patch.object(m, 'write_latch') as write:
            with self.assertRaises(ValueError): m.acknowledge(CONFIG, 'new')
            write.assert_not_called()

    def test_exceptions_never_print_credentials(self):
        stdout = io.StringIO()
        with patch.object(m.os, 'geteuid', return_value=0), patch.object(m, 'configuration', side_effect=ValueError(FAKE)), patch('sys.argv', ['observer', 'heartbeat']), contextlib.redirect_stdout(stdout):
            self.assertEqual(m.main(), 1)
        self.assertNotIn(FAKE, stdout.getvalue())
        self.assertFalse(json.loads(stdout.getvalue())['ok'])

    @unittest.skipUnless(os.geteuid() == 0, 'Linux root-owned fixture permissions check')
    def test_actual_private_file_and_symlink_refusal(self):
        # Retain all fixtures; avoid tempfile cleanup and any archive deletion.
        # Source may be mounted read-only during Linux verification. The
        # autouse isolation fixture provides a private writable data root.
        root = Path(os.environ['MCR_DATA_DIR']) / ('permission-fixtures-' + str(time.time_ns()))
        root.mkdir(mode=0o700)
        p = root / 'fake-checks.json'; p.write_text('{}'); p.chmod(0o600)
        self.assertEqual(m.private_file(p), '{}')
        p.chmod(0o644)
        with self.assertRaises(ValueError): m.private_file(p)
        p.chmod(0o600)
        link = root / 'link'; link.symlink_to(p)
        with self.assertRaises(OSError): m.private_file(link)


if __name__ == '__main__': unittest.main(verbosity=2)
