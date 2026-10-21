# -*- coding: utf-8 -*-
"""Shared fixtures: one Slack connector, internal users with Slack configs; Slack calls are mocked."""
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user

MODULE = 'bhs_odoo_slack'
LOGGER = f'odoo.addons.{MODULE}'
# last step of slack_sdk before opening a socket: reaching it in a test is a bug of the test
SLACK_HTTP = 'slack_sdk.web.base_client.BaseClient._perform_urllib_http_request'


def no_real_slack(*args, **kwargs):
    raise AssertionError("a test tried to reach the real Slack API")


class SlackCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.startClassPatcher(patch(SLACK_HTTP, side_effect=no_real_slack))
        cls.connector = cls.env['slack.connector'].create({
            'name': 'Slack: Test workspace',
            'namespace': 'slack',
            'workspace_id': 'T_TEST_WS',
            'workspace_name': 'Test workspace',
            'access_token': 'xoxb-test-token',
        })
        # email= set explicitly: some databases enforce unique user emails
        cls.user_slack = new_test_user(
            cls.env, login='slk_t_user', email='slk_t_user@example.com', groups='base.group_user')
        cls.user_other = new_test_user(
            cls.env, login='slk_t_other', email='slk_t_other@example.com', groups='base.group_user')
        cls.user_admin = new_test_user(
            cls.env, login='slk_t_admin', email='slk_t_admin@example.com',
            groups='base.group_user,base.group_system')
        cls.user_portal = new_test_user(
            cls.env, login='slk_t_portal', email='slk_t_portal@example.com', groups='base.group_portal')
        cls.config_user = cls.env['slack.user.config'].create({
            'user_id': cls.user_slack.id,
            'slack_connector': cls.connector.id,
            'member_id': 'U_SLACK_USER',
        })
        cls.config_other = cls.env['slack.user.config'].create({
            'user_id': cls.user_other.id,
            'slack_connector': cls.connector.id,
            'member_id': 'U_SLACK_OTHER',
        })
