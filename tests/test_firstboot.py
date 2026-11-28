import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
cache = MagicMock()
sys.modules['libinithooks'] = types.SimpleNamespace(inithooks_cache=cache)
sys.modules['libinithooks.dialog_wrapper'] = types.SimpleNamespace(Dialog=MagicMock())
sys.modules['mysqlconf'] = types.SimpleNamespace(MySQL=MagicMock())
spec = importlib.util.spec_from_file_location('zencart', ROOT / 'overlay/usr/lib/inithooks/bin/zencart.py')
zencart = importlib.util.module_from_spec(spec)
spec.loader.exec_module(zencart)


class FirstBoot(unittest.TestCase):
    def test_address_validation(self):
        for invalid in ('DEFAULT', 'www.example.com', 'localhost', '', 'https://a.test/path', 'a.test;evil'):
            self.assertIsNotNone(zencart.store_address(invalid)[1], invalid)
        for value, expected in [('Store.Test:443', 'store.test'), ('127.0.0.1:1234', '127.0.0.1:1234'),
                                ('[2001:db8::1]:8443', '[2001:db8::1]:8443')]:
            self.assertEqual(zencart.store_address(value), (expected, None))

    def test_initial_setup_prefills_only_placeholder_store_email(self):
        mysql = MagicMock()
        command = types.SimpleNamespace(stdout='hash')
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True), \
                patch.object(sys, 'argv', ['zencart.py', '--pass=synthetic',
                                           '--email=owner@qa.test', '--domain=store.qa.test']), \
                patch.object(zencart, 'MySQL', return_value=mysql), \
                patch.object(zencart.subprocess, 'run', return_value=command), \
                patch('builtins.open', return_value=open(Path(temp) / 'htaccess', 'w')):
            zencart.main()
        mysql.execute.assert_any_call(
            "UPDATE zencart.zen_configuration SET configuration_value=%s "
            "WHERE configuration_key='STORE_OWNER_EMAIL_ADDRESS' "
            "AND configuration_value='root@localhost';", ('owner@qa.test',))

    def test_reconfigure_prefers_live_admin_email(self):
        mysql = MagicMock()
        cursor = mysql.connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = {'admin_email': 'current@qa.test'}
        dialog = MagicMock()
        dialog.get_password.return_value = 'synthetic'
        dialog.get_email.return_value = 'current@qa.test'
        dialog.get_input.return_value = 'store.qa.test'
        cache.read.side_effect = lambda key: {'APP_EMAIL': 'stale@qa.test', 'APP_DOMAIN': 'store.qa.test'}.get(key)
        command = types.SimpleNamespace(stdout='hash')
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'_TURNKEY_RECONFIGURE': '1'}), \
                patch.object(sys, 'argv', ['zencart.py']), patch.object(zencart, 'MySQL', return_value=mysql), \
                patch.object(zencart, 'Dialog', return_value=dialog), \
                patch.object(zencart.subprocess, 'run', return_value=command), \
                patch('builtins.open', return_value=open(Path(temp) / 'htaccess', 'w')):
            zencart.main()
        self.assertEqual(dialog.get_email.call_args.args[2], 'current@qa.test')
        mysql.execute.assert_any_call('UPDATE zencart.zen_admin SET admin_email=%s WHERE admin_name="admin";', ('current@qa.test',))
        self.assertFalse(any('STORE_OWNER_EMAIL_ADDRESS' in call.args[0]
                             for call in mysql.execute.call_args_list))

    def test_reconfigure_without_original_admin_changes_only_address(self):
        mysql = MagicMock()
        mysql.connection.cursor.return_value.__enter__.return_value.fetchone.return_value = None
        dialog = MagicMock()
        dialog.get_input.return_value = 'store.qa.test'
        cache.read.side_effect = lambda key: {'APP_DOMAIN': 'store.qa.test'}.get(key)
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'_TURNKEY_RECONFIGURE': '1'}), \
                patch.object(sys, 'argv', ['zencart.py']), patch.object(zencart, 'MySQL', return_value=mysql), \
                patch.object(zencart, 'Dialog', return_value=dialog), \
                patch.object(zencart.subprocess, 'run') as command, \
                patch('builtins.open', return_value=open(Path(temp) / 'htaccess', 'w')):
            zencart.main()
        dialog.msgbox.assert_called_once()
        dialog.get_password.assert_not_called()
        dialog.get_email.assert_not_called()
        mysql.execute.assert_not_called()
        self.assertEqual(command.call_count, 5)


if __name__ == '__main__':
    unittest.main()
