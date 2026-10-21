# -*- coding: utf-8 -*-
"""OAuth callback ``/slack`` (Slack app installation). ``requests.post`` is always mocked."""
import logging
from unittest.mock import MagicMock, patch

import requests

from odoo.tests import HttpCase, new_test_user, tagged

from .common import MODULE

POST = f'odoo.addons.{MODULE}.controllers.main.requests.post'
CONTROLLER_LOGGER = f'odoo.addons.{MODULE}.controllers.main'
REDIRECT = f'/odoo/action-{MODULE}.slack_connector_act'
TOKEN = 'xoxb-oauth-token'


def slack_answer(payload):
    response = MagicMock()
    response.json.return_value = payload
    return response


OK_PAYLOAD = {
    'ok': True,
    'access_token': TOKEN,
    'team': {'id': 'T_OAUTH', 'name': 'OAuth workspace'},
}


@tagged('post_install', '-at_install')
class TestSlackOAuth(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = new_test_user(cls.env, login='slk_oauth_admin', email='slk_oauth_admin@example.com',
                                  groups='base.group_user,base.group_system')
        cls.user = new_test_user(cls.env, login='slk_oauth_user', email='slk_oauth_user@example.com',
                                 groups='base.group_user')
        ICP = cls.env['ir.config_parameter'].sudo()
        ICP.set_str('slack_client_id', '111.222')
        ICP.set_str('slack_client_secret', 'oauth-secret')

    def _connectors(self):
        return self.env['slack.connector'].with_context(active_test=False).search([('workspace_id', '=', 'T_OAUTH')])

    def _call(self, login, query='?code=abc', payload=OK_PAYLOAD, side_effect=None):
        if login:
            self.authenticate(login, login)
        with patch(POST, return_value=slack_answer(payload), side_effect=side_effect) as post:
            response = self.url_open(f'/slack{query}', allow_redirects=False)
        return response, post

    def test_admin_connects_workspace(self):  # get_authentication
        with self.assertLogs(CONTROLLER_LOGGER, level='DEBUG') as logs:
            response, post = self._call(self.admin.login)
        self.assertIn(response.status_code, (302, 303))
        self.assertIn(REDIRECT, response.headers['Location'])
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs['data'], {
            'code': 'abc', 'client_id': '111.222', 'client_secret': 'oauth-secret'})
        self.assertTrue(post.call_args.kwargs.get('timeout'))
        connector = self._connectors()
        self.assertEqual(len(connector), 1)
        self.assertEqual(connector.name, 'Slack: OAuth workspace')
        self.assertEqual(connector.namespace, 'slack')
        self.assertEqual(connector.workspace_name, 'OAuth workspace')
        self.assertEqual(connector.sudo().access_token, TOKEN)
        self.assertTrue(connector.active)
        self.assertFalse([line for line in logs.output if TOKEN in line], "the access token must never be logged")

    def test_reinstall_updates_existing_connector(self):
        existing = self.env['slack.connector'].create({
            'name': 'Old', 'namespace': 'slack', 'workspace_id': 'T_OAUTH', 'workspace_name': 'Old workspace',
            'access_token': 'xoxb-old', 'active': False})
        response, _post = self._call(self.admin.login)
        self.assertIn(response.status_code, (302, 303))
        self.assertEqual(self._connectors(), existing)
        self.assertEqual(existing.access_token, TOKEN)
        self.assertEqual(existing.name, 'Slack: OAuth workspace')
        self.assertEqual(existing.workspace_name, 'OAuth workspace')
        self.assertTrue(existing.active)

    def test_reinstall_updates_hand_made_connector(self):  # row entered by hand, namespace empty
        existing = self.env['slack.connector'].create({
            'name': 'By hand', 'namespace': False, 'workspace_id': 'T_OAUTH', 'access_token': 'xoxb-old'})
        response, _post = self._call(self.admin.login)
        self.assertIn(response.status_code, (302, 303))
        self.assertEqual(self._connectors(), existing)
        self.assertEqual(existing.namespace, 'slack')
        self.assertEqual(existing.access_token, TOKEN)

    def test_reinstall_prefers_slack_row_over_legacy_duplicate(self):
        # legacy data: duplicates saved before the Python check, written in SQL to bypass it
        slack_row = self.env['slack.connector'].create({
            'name': 'OAuth', 'namespace': 'slack', 'workspace_id': 'T_OAUTH', 'access_token': 'xoxb-old'})
        self.env.cr.execute("""
            INSERT INTO slack_connector (name, workspace_id, active) VALUES ('Legacy', 'T_OAUTH', true)
        """)
        response, _post = self._call(self.admin.login)
        self.assertIn(response.status_code, (302, 303))
        self.assertEqual(len(self._connectors()), 2)
        slack_row.invalidate_recordset()
        self.assertEqual(slack_row.access_token, TOKEN)

    def test_public_redirected_to_login(self):
        response, post = self._call(None)
        self.assertIn(response.status_code, (302, 303))
        self.assertIn('/web/login', response.headers['Location'])
        post.assert_not_called()
        self.assertFalse(self._connectors())

    def test_non_admin_refused(self):
        response, post = self._call(self.user.login)
        self.assertEqual(response.status_code, 400)
        post.assert_not_called()
        self.assertFalse(self._connectors())

    def test_missing_code(self):
        response, post = self._call(self.admin.login, query='')
        self.assertEqual(response.status_code, 400)
        post.assert_not_called()

    def test_cancelled_by_user(self):
        response, post = self._call(self.admin.login, query='?error=access_denied')
        self.assertEqual(response.status_code, 400)
        self.assertIn('access_denied', response.text)
        post.assert_not_called()

    def test_missing_settings(self):
        self.env['ir.config_parameter'].sudo().set_str('slack_client_secret', None)
        response, post = self._call(self.admin.login)
        self.assertEqual(response.status_code, 400)
        post.assert_not_called()

    def test_slack_error_answer(self):
        with self.assertLogs(CONTROLLER_LOGGER, level='WARNING'):
            response, _post = self._call(self.admin.login, payload={'ok': False, 'error': 'invalid_code'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('invalid_code', response.text)
        self.assertFalse(self._connectors())

    def test_incomplete_slack_answer(self):
        response, _post = self._call(self.admin.login, payload={'ok': True, 'team': {}})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self._connectors())

    def test_network_error(self):
        with self.assertLogs(CONTROLLER_LOGGER, level='WARNING'):
            response, _post = self._call(self.admin.login, side_effect=requests.ConnectionError('down'))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self._connectors())

    def test_error_page_escapes_slack_error(self):
        with self.assertLogs(CONTROLLER_LOGGER, level=logging.WARNING):
            response, _post = self._call(self.admin.login, payload={'ok': False, 'error': '<script>x</script>'})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('<script>x</script>', response.text)
