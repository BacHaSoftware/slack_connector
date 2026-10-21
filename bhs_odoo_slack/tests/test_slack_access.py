# -*- coding: utf-8 -*-
"""Odoo 20 access rights (ir.access, user_writeable), per role:
- administrator: manages every connector and every Slack config;
- internal user: manages his own Slack configs (preferences or list), reads connector names;
- internal user vs the configs of another user, the connector token, the connector itself: refused;
- portal user: no access at all.
"""
from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import tagged

from .common import SlackCommon


@tagged('post_install', '-at_install')
class TestSlackSelfService(SlackCommon):

    def test_user_adds_own_config_and_slack_notifications(self):  # user_writeable slack_user_config
        connector2 = self.env['slack.connector'].create({
            'name': 'Slack: Second', 'namespace': 'slack', 'workspace_id': 'T_SECOND',
            'workspace_name': 'Second', 'access_token': 'xoxb-second'})
        me = self.user_slack.with_user(self.user_slack)
        me.write({
            'notification_type': 'slack',
            'slack_user_config': [Command.create({'slack_connector': connector2.id, 'member_id': 'U_NEW'})],
        })
        self.assertEqual(self.user_slack.notification_type, 'slack')
        new_config = self.user_slack.slack_user_config - self.config_user
        self.assertEqual(new_config.member_id, 'U_NEW')
        self.assertEqual(new_config.user_id, self.user_slack)

    def test_user_updates_and_removes_own_config(self):
        me = self.user_slack.with_user(self.user_slack)
        me.write({'slack_user_config': [Command.update(self.config_user.id, {'member_id': 'U_CHANGED'})]})
        self.assertEqual(self.config_user.member_id, 'U_CHANGED')
        me.write({'slack_user_config': [Command.delete(self.config_user.id)]})
        self.assertFalse(self.config_user.exists())

    def test_user_reads_own_configs_only(self):
        configs = self.env['slack.user.config'].with_user(self.user_slack).search([])
        self.assertIn(self.config_user, configs)
        self.assertNotIn(self.config_other, configs)
        self.assertEqual(self.user_slack.with_user(self.user_slack).slack_user_config, self.config_user)
        self.assertEqual(self.config_user.with_user(self.user_slack).read(['member_id'])[0]['member_id'],
                         'U_SLACK_USER')

    def test_user_edits_and_creates_own_config_directly(self):
        Config = self.env['slack.user.config'].with_user(self.user_slack)
        self.config_user.with_user(self.user_slack).write({'member_id': 'U_DIRECT'})
        self.assertEqual(self.config_user.member_id, 'U_DIRECT')
        connector2 = self.env['slack.connector'].create({
            'name': 'Slack: Own', 'namespace': 'slack', 'workspace_id': 'T_OWN'})
        own = Config.create({'slack_connector': connector2.id, 'member_id': 'U_OWN', 'user_id': self.user_slack.id})
        self.assertEqual(own.user_id, self.user_slack)
        own.unlink()

    def test_user_reads_connector_names(self):
        connector = self.connector.with_user(self.user_slack)
        self.assertEqual(connector.read(['name'])[0]['name'], 'Slack: Test workspace')
        self.assertEqual(self.config_user.with_user(self.user_slack).slack_connector.display_name,
                         'Slack: Test workspace')


@tagged('post_install', '-at_install')
class TestSlackAdmin(SlackCommon):

    def test_admin_manages_all_configs(self):
        self.config_other.with_user(self.user_admin).write({'member_id': 'U_BY_ADMIN'})
        self.assertEqual(self.config_other.member_id, 'U_BY_ADMIN')
        self.user_other.with_user(self.user_admin).write({
            'slack_user_config': [Command.update(self.config_other.id, {'active': False})]})
        self.assertFalse(self.config_other.active)
        configs = self.env['slack.user.config'].with_user(self.user_admin).with_context(active_test=False).search([])
        self.assertIn(self.config_user, configs)
        self.assertIn(self.config_other, configs)

    def test_admin_manages_connector_and_token(self):
        connector = self.connector.with_user(self.user_admin)
        connector.write({'access_token': 'xoxb-rotated'})
        self.assertEqual(connector.read(['access_token'])[0]['access_token'], 'xoxb-rotated')
        new = self.env['slack.connector'].with_user(self.user_admin).create({
            'name': 'Admin', 'namespace': 'slack', 'workspace_id': 'T_ADMIN'})
        new.unlink()


@tagged('post_install', '-at_install')
class TestSlackEscalation(SlackCommon):

    def _own_write(self, commands):
        self.user_slack.with_user(self.user_slack).write({'slack_user_config': commands})

    def test_cannot_read_config_of_other_user(self):
        with self.assertRaises(AccessError):
            self.config_other.with_user(self.user_slack).read(['member_id'])

    def test_cannot_write_config_of_other_user_directly(self):
        with self.assertRaises(AccessError):
            self.config_other.with_user(self.user_slack).write({'member_id': 'U_STOLEN'})
        with self.assertRaises(AccessError):
            self.config_other.with_user(self.user_slack).unlink()
        self.assertEqual(self.config_other.member_id, 'U_SLACK_OTHER')

    def test_cannot_create_config_for_other_user(self):
        connector2 = self.env['slack.connector'].create({
            'name': 'Slack: Second', 'namespace': 'slack', 'workspace_id': 'T_SECOND',
            'workspace_name': 'Second', 'access_token': 'xoxb-second'})
        with self.assertRaises(AccessError):
            self.env['slack.user.config'].with_user(self.user_slack).create({
                'slack_connector': connector2.id, 'member_id': 'U_X', 'user_id': self.user_other.id})
        self.assertFalse(self.env['slack.user.config'].search([('slack_connector', '=', connector2.id)]))

    def test_cannot_hand_own_config_to_other_user(self):
        # the other user has no config on this workspace yet (unique connector/user)
        connector2 = self.env['slack.connector'].create({
            'name': 'Slack: Second', 'namespace': 'slack', 'workspace_id': 'T_SECOND'})
        own = self.env['slack.user.config'].create({
            'user_id': self.user_slack.id, 'slack_connector': connector2.id, 'member_id': 'U_MINE'})
        with self.assertRaises(AccessError):
            own.with_user(self.user_slack).write({'user_id': self.user_other.id})
        with self.assertRaises(AccessError):
            self.user_slack.with_user(self.user_slack).write({'slack_user_config': [
                Command.update(own.id, {'user_id': self.user_other.id})]})
        own.invalidate_recordset()
        self.assertEqual(own.user_id, self.user_slack)

    def test_cannot_change_configs_of_other_user_from_own_preferences(self):
        commands = (
            Command.update(self.config_other.id, {'member_id': 'U_STOLEN'}),
            Command.link(self.config_other.id),
            Command.delete(self.config_other.id),
            Command.set([self.config_other.id]),
        )
        for command in commands:
            with self.subTest(command=command), self.assertRaises(AccessError):
                self._own_write([command])
        self.assertTrue(self.config_other.exists())
        self.assertEqual(self.config_other.user_id, self.user_other)
        self.assertEqual(self.config_other.member_id, 'U_SLACK_OTHER')

    def test_cannot_write_other_user_record(self):
        with self.assertRaises(AccessError):
            self.user_other.with_user(self.user_slack).write({
                'slack_user_config': [Command.update(self.config_other.id, {'member_id': 'U_STOLEN'})]})
        with self.assertRaises(AccessError):
            self.user_other.with_user(self.user_slack).write({'notification_type': 'slack'})

    def test_cannot_read_connector_token(self):
        connector = self.connector.with_user(self.user_slack)
        with self.assertRaises(AccessError):
            connector.read(['access_token'])
        with self.assertRaises(AccessError):
            connector.search_read([], ['access_token'])

    def test_cannot_create_write_or_delete_connector(self):
        Connector = self.env['slack.connector'].with_user(self.user_slack)
        with self.assertRaises(AccessError):
            Connector.create({'name': 'Rogue', 'namespace': 'slack', 'workspace_id': 'T_ROGUE'})
        with self.assertRaises(AccessError):
            self.connector.with_user(self.user_slack).write({'name': 'Renamed'})
        with self.assertRaises(AccessError):
            self.connector.with_user(self.user_slack).unlink()
        self.assertEqual(self.connector.name, 'Slack: Test workspace')


@tagged('post_install', '-at_install')
class TestSlackPortal(SlackCommon):

    def test_portal_has_no_access(self):
        portal = self.user_portal
        with self.assertRaises(AccessError):
            self.env['slack.connector'].with_user(portal).search([])
        with self.assertRaises(AccessError):
            self.env['slack.user.config'].with_user(portal).search([])
        with self.assertRaises(AccessError):
            self.env['slack.user.config'].with_user(portal).create({
                'slack_connector': self.connector.id, 'member_id': 'U_PORTAL', 'user_id': portal.id})
        with self.assertRaises(AccessError):
            portal.with_user(portal).write({'slack_user_config': [
                Command.create({'slack_connector': self.connector.id, 'member_id': 'U_PORTAL'})]})
        with self.assertRaises(AccessError):
            self.config_user.with_user(portal).write({'member_id': 'U_PORTAL'})
