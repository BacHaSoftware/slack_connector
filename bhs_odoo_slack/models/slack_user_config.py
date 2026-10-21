from odoo import _, api, exceptions, fields, models, modules

class SlackUserConfig(models.Model):
    _name = 'slack.user.config'
    _description = 'Slack User Config'
    _rec_name = "slack_connector"

    user_id = fields.Many2one('res.users', string='User', ondelete='cascade')
    slack_connector = fields.Many2one('slack.connector', string='Slack Connector')
    member_id = fields.Char(string='Member ID')
    active = fields.Boolean(string='Active', default=True)

    _slack_connector_user_uniq = models.Constraint("unique(slack_connector, user_id)",
                                                   "User already exists in this Slack connector!")

    def write(self, vals):
        res = super().write(vals)
        if 'user_id' in vals:
            # ir.access domains are checked on the records before the write only:
            # a user must not hand his config (and Slack member ID) over to another user
            self.check_access('write')
        return res


class Users(models.Model):
    """ Adds the "Handle by Slack" notification type. """
    _inherit = 'res.users'

    notification_type = fields.Selection(selection_add=[('slack', 'Handle by Slack')], ondelete={'slack': 'set email'},
        help="Policy on how to handle Chatter notifications:\n"
             "- Handle by Emails: notifications are sent to your email address\n"
             "- Handle in Odoo: notifications appear in your Odoo Inbox\n"
             "- Handle by Slack: notifications are sent to Workspace on Slack"
    )
    # user_writeable: users manage their own Slack configs from the preferences;
    # the records themselves are protected by the ir.access domain of slack.user.config
    slack_user_config = fields.One2many('slack.user.config', 'user_id', string='Slack User Config',
                                        user_writeable=True)

    def write(self, vals):
        res = super(Users, self).write(vals)
        if 'active' in vals:
            slack_configs = self.with_context(active_test=False).mapped('slack_user_config')
            slack_configs.write({'active': vals['active']})
        return res
