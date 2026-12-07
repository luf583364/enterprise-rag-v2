"""Offline checks of the new authorization gate; never imports the application."""
import unittest
from unittest.mock import patch

import coverage48_authorized as driver


class FreshWindowTests(unittest.TestCase):
    def test_prepared_and_closed_windows_cannot_reach_application_or_network(self):
        for status, authorized in [('prepared_not_authorized', False), ('closed_after_failure', True)]:
            with self.subTest(status=status), patch.object(driver, 'read', return_value={
                'status': status, 'authorized': authorized}) as read, patch('sys.argv', ['runner', 'fixed']):
                with self.assertRaisesRegex(RuntimeError, 'fresh explicit authorization'):
                    driver.main(seams50=True)
                self.assertEqual(read.call_count, 1)

    def test_excess_window_or_missing_cleanup_reserve_is_rejected(self):
        for end in ['2026-11-05T03:00:00Z', '2026-11-05T02:25:00Z']:
            with self.subTest(end=end), patch.object(driver, 'read', return_value={
                'authorized': True, 'status': 'authorized_new_window',
                'approved_at': '2026-11-05T01:00:00Z', 'last_new_task_at': '2026-11-05T02:20:00Z',
                'expires_at': end}), patch('sys.argv', ['runner', 'fixed']):
                with self.assertRaisesRegex(ValueError, 'at most 90 minutes'):
                    driver.main(seams50=True)


if __name__ == '__main__':
    unittest.main()
