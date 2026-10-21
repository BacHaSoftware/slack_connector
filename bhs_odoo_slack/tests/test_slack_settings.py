# -*- coding: utf-8 -*-
"""Slack app credentials stored as ir.config_parameter (get_str / set_str in Odoo 20)."""
from lxml import etree

from odoo.tests import tagged

from .common import SlackCommon


@tagged('post_install', '-at_install')
class TestSlackSettings(SlackCommon):

    def test_settings_roundtrip(self):  # get_values, set_values
        Settings = self.env['res.config.settings'].with_user(self.user_admin)
        Settings.create({'slack_client_id': '123.456', 'slack_client_secret': 's3cr3t'}).execute()
        ICP = self.env['ir.config_parameter'].sudo()
        self.assertEqual(ICP.get_str('slack_client_id'), '123.456')
        self.assertEqual(ICP.get_str('slack_client_secret'), 's3cr3t')
        settings = Settings.create({})
        self.assertEqual(settings.slack_client_id, '123.456')
        self.assertEqual(settings.slack_client_secret, 's3cr3t')

    def test_cleared_settings_not_stored(self):
        Settings = self.env['res.config.settings'].with_user(self.user_admin)
        Settings.create({'slack_client_id': '123.456', 'slack_client_secret': 's3cr3t'}).execute()
        # False: cleared field of the form; '': empty string sent by an RPC client
        Settings.create({'slack_client_id': False, 'slack_client_secret': ''}).execute()
        ICP = self.env['ir.config_parameter'].sudo()
        for key in ('slack_client_id', 'slack_client_secret'):
            with self.subTest(key=key):
                self.assertNotIn(ICP.get_str(key), ('False', '[]'))
                self.assertFalse(ICP.get_str(key))
                self.assertFalse(ICP.search([('key', '=', key)]).value, "cleared value must not be stored")
        settings = Settings.create({})
        self.assertFalse(settings.slack_client_id)
        self.assertFalse(settings.slack_client_secret)

    def test_settings_view_has_slack_block(self):
        # Odoo 20 settings (search, layout) are built from <block>/<setting>, not h2/o_setting_box
        arch = self.env['res.config.settings'].get_views([(False, 'form')])['views']['form']['arch']
        tree = etree.fromstring(arch)
        blocks = tree.xpath("//block[@title='Slack integration config']")
        self.assertEqual(len(blocks), 1)
        for name in ('slack_client_id', 'slack_client_secret'):
            with self.subTest(field=name):
                self.assertTrue(blocks[0].xpath(f".//setting//field[@name='{name}']"))
        self.assertTrue(tree.xpath(
            "//div[@id='invite_users']/following-sibling::block[@title='Slack integration config']"))

    def test_actions_open_list_only(self):  # shipped view_mode (clickbot changes it in its own transaction)
        for xmlid in ('slack_connector_act', 'slack_user_config_act'):
            with self.subTest(action=xmlid):
                self.assertEqual(self.env.ref(f'bhs_odoo_slack.{xmlid}').view_mode, 'list')

    def test_module_views_open(self):
        for model, view_type in (('slack.connector', 'list'), ('slack.user.config', 'list'),
                                 ('slack.user.config', 'search'), ('res.users', 'form')):
            with self.subTest(model=model, view_type=view_type):
                views = self.env[model].with_user(self.user_admin).get_views([(False, view_type)])
                self.assertTrue(views['views'][view_type]['arch'])
        form = self.env['res.users'].with_user(self.user_admin).get_views([(self.env.ref('base.view_users_form').id, 'form')])
        self.assertIn('slack_user_config', form['views']['form']['arch'])
        prefs = self.env.ref('base.view_users_form_simple_modif')
        arch = self.env['res.users'].with_user(self.user_slack).get_views([(prefs.id, 'form')])
        self.assertIn('slack_user_config', arch['views']['form']['arch'])
