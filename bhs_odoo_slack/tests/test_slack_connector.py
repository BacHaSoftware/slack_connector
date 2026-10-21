# -*- coding: utf-8 -*-
"""One connector per Slack Workspace ID, whatever its namespace.

Rows entered by hand have no ``namespace``, and the SQL unique constraint ignores NULL.
"""
from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import SlackCommon


@tagged('post_install', '-at_install')
class TestSlackConnectorUnique(SlackCommon):

    def _create(self, workspace_id, **vals):
        return self.env['slack.connector'].create({'name': f'Hand {workspace_id}', 'workspace_id': workspace_id, **vals})

    def test_new_connector_defaults_to_slack_namespace(self):
        self.assertEqual(self._create('T_HAND_DEFAULT').namespace, 'slack')

    def test_hand_made_duplicate_of_oauth_connector_refused(self):
        with self.assertRaisesRegex(ValidationError, 'Workspace ID must be unique'):
            self._create('T_TEST_WS', namespace=False)

    def test_two_hand_made_connectors_same_workspace_refused(self):
        self._create('T_HAND', namespace=False)
        with self.assertRaisesRegex(ValidationError, 'Workspace ID must be unique'):
            self._create('T_HAND', namespace=False)

    def test_archived_connector_still_blocks_its_workspace(self):
        self.connector.active = False
        with self.assertRaisesRegex(ValidationError, 'Workspace ID must be unique'):
            self._create('T_TEST_WS', namespace=False)

    def test_renaming_workspace_to_a_used_one_refused(self):
        other = self._create('T_HAND_OTHER', namespace=False)
        with self.assertRaisesRegex(ValidationError, 'Workspace ID must be unique'):
            other.workspace_id = 'T_TEST_WS'

    def test_other_workspace_and_own_rewrite_allowed(self):
        other = self._create('T_HAND_FREE', namespace=False)
        other.write({'workspace_id': 'T_HAND_FREE', 'name': 'Renamed'})
        self.assertEqual(self.env['slack.connector'].search_count([('workspace_id', '=', 'T_HAND_FREE')]), 1)


@tagged('post_install', '-at_install')
class TestSlackConnectorViews(SlackCommon):
    """The bot token is masked in the connector list and form, the stored value is unchanged."""

    def _token_node(self, view_type):
        views = self.env['slack.connector'].with_user(self.user_admin).get_views([(False, view_type)])
        arch = etree.fromstring(views['views'][view_type]['arch'])
        nodes = arch.xpath("//field[@name='access_token']")
        self.assertEqual(len(nodes), 1, f"access_token not in the {view_type} view")
        return nodes[0]

    def test_list_masks_access_token(self):
        self.assertEqual(self._token_node('list').get('password'), 'True')

    def test_form_masks_access_token(self):
        self.assertEqual(self._token_node('form').get('password'), 'True')

    def test_token_value_unchanged_for_admin(self):
        connector = self.connector.with_user(self.user_admin)
        self.assertEqual(connector.read(['access_token'])[0]['access_token'], 'xoxb-test-token')
