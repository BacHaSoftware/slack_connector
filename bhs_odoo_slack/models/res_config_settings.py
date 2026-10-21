# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models

class ResConfigSettings(models.TransientModel):

    _inherit = 'res.config.settings'

    slack_client_id = fields.Char(string="Slack Client ID")
    slack_client_secret = fields.Char(string="Slack Client Secret")

    @api.model
    def get_values(self):
        res = super(ResConfigSettings, self).get_values()
        ICP = self.env['ir.config_parameter'].sudo()
        res.update({
            'slack_client_id': ICP.get_str('slack_client_id') or False,
            'slack_client_secret': ICP.get_str('slack_client_secret') or False,
        })
        return res

    def set_values(self):
        super(ResConfigSettings, self).set_values()
        ICP = self.env['ir.config_parameter'].sudo()
        # empty value -> None: the parameter is removed instead of storing the string "False"
        ICP.set_str("slack_client_id", self.slack_client_id or None)
        ICP.set_str("slack_client_secret", self.slack_client_secret or None)
