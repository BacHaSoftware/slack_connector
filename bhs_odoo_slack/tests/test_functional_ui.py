# -*- coding: utf-8 -*-
"""UI-level tests.

- Browser tours: the administrator saves the Slack app credentials in the General Settings; an internal
  user adds his own Slack config and chooses "Handle by Slack" in his preferences.
- Clickbot on the module screens, for the administrator and an internal user (slow, run explicitly).

The clickbot runs on a test-only root menu holding the two module actions: crawling the whole Settings
app would drag in core and other modules.
"""
from unittest.mock import patch

from odoo.addons.base.models.res_users import ResUsersPatchedInTest
from odoo.tests import HttpCase, tagged

from .common import MODULE

TZ = 'Asia/Ho_Chi_Minh'
CLICK_APP = f'{MODULE}.clickbot_test_root'
ROLES = {
    'click_slk_admin': ['base.group_user', 'base.default_user_group', 'base.group_system'],
    'click_slk_user': ['base.group_user', 'base.default_user_group', 'base.group_user_regular'],
}


class SlackUIMixin:

    def _make_user(self, login, groups):
        group_ids = [self.env.ref(g).id for g in groups]
        existing = self.env['res.users'].search([('login', '=', login)])
        if existing:
            # login already exists (previous run): RESET the role's groups and password
            existing.write({'group_ids': [(6, 0, group_ids)], 'password': login})
            return existing
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'password': login, 'email': f'{login}@click.example.com', 'tz': TZ,
            'group_ids': [(6, 0, group_ids)],
        })

    def _make_connector(self, workspace):
        return self.env['slack.connector'].create({
            'name': f'Slack: {workspace}', 'namespace': 'slack', 'workspace_id': f'T_{workspace.upper()}',
            'workspace_name': workspace, 'access_token': 'xoxb-ui-test'})


@tagged('post_install', '-at_install')
class TestSlackTours(SlackUIMixin, HttpCase):
    """Main flows through a real browser."""

    def test_admin_saves_slack_settings(self):
        admin = self._make_user('tour_slk_admin', ['base.group_user', 'base.group_system'])
        self.start_tour('/odoo/settings', 'bhs_slk_settings_tour', login=admin.login)
        ICP = self.env['ir.config_parameter'].sudo()
        self.assertEqual(ICP.get_str('slack_client_id'), '123.tour')
        self.assertEqual(ICP.get_str('slack_client_secret'), 'tour-secret')

    def test_user_sets_own_slack_preferences(self):
        connector = self._make_connector('Tour workspace')
        user = self._make_user('tour_slk_user', ['base.group_user', 'base.group_user_regular'])
        # preference_save reloads the whole web client: not needed here (same as the core mail tour)
        with patch.object(ResUsersPatchedInTest, 'preference_save', lambda self: True):
            self.start_tour('/odoo', 'bhs_slk_preferences_tour', login=user.login)
        self.assertEqual(user.notification_type, 'slack')
        self.assertEqual(len(user.slack_user_config), 1)
        self.assertEqual(user.slack_user_config.slack_connector, connector)
        self.assertEqual(user.slack_user_config.member_id, 'U_TOUR')


@tagged('click_all', 'post_install', '-at_install', '-standard')
class TestFunctionalUI(SlackUIMixin, HttpCase):

    def _seed_data(self):
        connector = self._make_connector('Clickbot')
        for user in self.role_users.values():
            self.env['slack.user.config'].create({
                'user_id': user.id, 'slack_connector': connector.id, 'member_id': f'U_{user.id}'})
        actions = (self.env.ref(f'{MODULE}.slack_connector_act'), self.env.ref(f'{MODULE}.slack_user_config_act'))
        # Both actions only have an (editable) list view: the clickbot opens a form when clicking a row
        # that cannot be edited inline (read-only connector list of internal users).
        for action in actions:
            action.write({'view_mode': 'list,form'})
        root = self.env['ir.ui.menu'].create({
            'name': 'Slack (clickbot)', 'group_ids': [(6, 0, self.env.ref('base.group_user').ids)]})
        self.env['ir.model.data'].create({
            'module': MODULE, 'name': 'clickbot_test_root', 'model': 'ir.ui.menu', 'res_id': root.id})
        for sequence, action in enumerate(actions):
            self.env['ir.ui.menu'].create({
                'name': action.name, 'parent_id': root.id, 'sequence': sequence,
                'action': f'ir.actions.act_window,{action.id}'})

    def test_clickbot_module_apps(self):
        self.role_users = {login: self._make_user(login, groups) for login, groups in ROLES.items()}
        self._seed_data()
        for login in ROLES:
            with self.subTest(role=login):
                self.browser_js(
                    '/odoo',
                    "odoo.loader.modules.get('@web/webclient/clickbot/clickbot_loader')"
                    f".startClickEverywhere({{ xmlId: '{CLICK_APP}', logger: true }});",
                    login=login, timeout=1200, success_signal='clickbot test succeeded')
