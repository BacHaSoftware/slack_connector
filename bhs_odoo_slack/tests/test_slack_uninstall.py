# -*- coding: utf-8 -*-
"""Uninstalling the module removes the 'slack' value of res.users.notification_type.

The users who chose "Handle by Slack" are kept and moved back to notifications by email.
"""
from odoo.tests import tagged

from .common import SlackCommon


@tagged('post_install', '-at_install')
class TestSlackUninstall(SlackCommon):

    def _slack_selection(self):
        return self.env['ir.model.fields.selection'].search([
            ('field_id.model', '=', 'res.users'),
            ('field_id.name', '=', 'notification_type'),
            ('value', '=', 'slack'),
        ])

    def test_slack_value_falls_back_to_email(self):
        self.assertEqual(self.env['res.users']._fields['notification_type'].ondelete.get('slack'), 'set email')

    def test_uninstall_keeps_slack_users(self):
        self.user_slack.notification_type = 'slack'
        self.user_other.notification_type = 'inbox'
        selection = self._slack_selection()
        self.assertEqual(len(selection), 1)
        selection._process_ondelete()
        self.assertTrue(self.user_slack.exists())
        self.assertTrue(self.user_slack.partner_id.exists())
        self.user_slack.invalidate_recordset(['notification_type'])
        self.assertEqual(self.user_slack.notification_type, 'email')
        self.user_other.invalidate_recordset(['notification_type'])
        self.assertEqual(self.user_other.notification_type, 'inbox')  # other values untouched
