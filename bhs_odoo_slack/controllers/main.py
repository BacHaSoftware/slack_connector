# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import requests
import logging
from markupsafe import escape
from odoo import http, _
from odoo.http import request

from ..models import slack_connector

_logger = logging.getLogger(__name__)

class SlackAuthentication(http.Controller):

    def _error_response(self, message):
        return request.make_response(
            '<p>%s</p><p><a href="/odoo">%s</a></p>' % (escape(message), escape(_('Back to Odoo'))),
            headers=[('Content-Type', 'text/html; charset=utf-8')],
            status=400,
        )

    @http.route('/slack', type='http', auth='user', sitemap=False)
    def get_authentication(self, **kw):
        """OAuth callback of the Slack app installation: store the workspace bot token."""
        # otherwise anyone could register their own Slack workspace (and bot token) here
        if not request.env.user.has_group('base.group_system'):
            return self._error_response(_('Only administrators can connect a Slack workspace.'))

        if kw.get('error'):
            return self._error_response(_('Slack installation was cancelled: %s', kw['error']))
        code = kw.get('code')
        if not code:
            return self._error_response(_('Missing authorization code from Slack.'))

        ICP = request.env['ir.config_parameter'].sudo()
        client_id = ICP.get_str('slack_client_id')
        client_secret = ICP.get_str('slack_client_secret')
        if not client_id or not client_secret:
            return self._error_response(_('Slack Client ID / Client Secret are not configured in Settings.'))

        headers = {'content-type': "application/x-www-form-urlencoded"}
        body = {'code': code,
                'client_id': client_id,
                'client_secret': client_secret}
        try:
            r = requests.post(slack_connector.SLACK_API_URL + 'oauth.v2.access', headers=headers, data=body,
                              timeout=slack_connector.SLACK_TIMEOUT)
            result_data = r.json()
        except (requests.RequestException, ValueError) as e:
            _logger.warning("Slack OAuth request failed: %s", e)
            return self._error_response(_('Could not reach Slack, please try again.'))

        if not result_data.get('ok'):
            _logger.warning("Slack OAuth error: %s", result_data.get('error'))
            return self._error_response(_('Slack returned an error: %s', result_data.get('error') or _('unknown')))

        access_token = result_data.get('access_token')
        team = result_data.get('team') or {}
        workspace_id = team.get('id')
        workspace_name = team.get('name')
        if not access_token or not workspace_id:
            return self._error_response(_('Slack response is missing the access token or workspace.'))

        Connector = request.env['slack.connector'].sudo().with_context(active_test=False)
        # any namespace: legacy rows entered by hand have none; the 'slack' row first (NULLs last)
        check_connection = Connector.search(
            [('workspace_id', '=', workspace_id)], order='namespace, id', limit=1)
        if not check_connection:
            Connector.create({
                'name': 'Slack: %s' % workspace_name,
                'namespace': 'slack',
                'workspace_id': workspace_id,
                'workspace_name': workspace_name,
                'access_token': access_token,
                'active': True
            })
        else:
            check_connection.write({'name': 'Slack: %s' % workspace_name,
                                    'namespace': 'slack',
                                    'workspace_name': workspace_name,
                                    'access_token': access_token,
                                    'active': True})

        # never log the access token
        _logger.info("Slack workspace connected: %s (%s)", workspace_name, workspace_id)
        return request.redirect('/odoo/action-bhs_odoo_slack.slack_connector_act')
