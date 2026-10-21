from odoo import _
import logging
from htmlslacker import HTMLSlacker
from slack_sdk import WebClient
from odoo import api, models, fields
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# Slack Web API endpoint and timeout (seconds) of each call; messages are sent synchronously
SLACK_API_URL = 'https://slack.com/api/'
SLACK_TIMEOUT = 10
# Slack API limits: characters of a section block text, blocks of one message
SLACK_BLOCK_LIMIT = 3000
SLACK_MAX_BLOCKS = 50
# Slack API limit of the top-level (fallback) text of a message
SLACK_TEXT_LIMIT = 40000


def slack_escape(text):
    """ Escape the three control characters of the Slack text format, so text cannot form
    a mention (<!channel>, <@U..>) or a link. """
    return (text or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


class SlackSafeHTML(HTMLSlacker):
    """ HTMLSlacker that escapes every text node and link target. HTMLParser decodes the entities of the
    HTML body (convert_charrefs), so without this a body "&lt;!channel&gt;" would ping the channel.
    Only the link markup <url|label> built here stays unescaped. """

    def __init__(self, html, *args, **kwargs):
        self._links = []  # one flag per open <a>: True when it was written as a Slack link
        super().__init__(html, *args, **kwargs)

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return super().handle_starttag(tag, attrs)
        href = next((value for name, value in attrs if name == 'href' and value), None)
        self._links.append(bool(href))
        if href:
            # Slack ends the URL at the first '|': encode it
            self.output += '<' + slack_escape(href).replace('|', '%7C') + '|'

    def handle_endtag(self, tag):
        if tag != 'a':
            return super().handle_endtag(tag)
        if self._links and self._links.pop():
            self.output += '>'

    def handle_data(self, data):
        super().handle_data(slack_escape(data))


def slack_html_to_text(html):
    """ Slack mrkdwn text of an HTML body, every text part escaped. """
    parser = SlackSafeHTML(html or '')
    parser.close()  # flush the buffered tail (e.g. a final 'R&D' kept while convert_charrefs waits for ';')
    return parser.get_output()


def _slack_safe_cut(text, cut):
    """ Move ``cut`` back so it is never inside a <...> link or an &...; entity (0 when impossible). """
    link_start = text.rfind('<', 0, cut)
    if link_start > text.rfind('>', 0, cut):
        cut = link_start
    entity_start = text.rfind('&', 0, cut)
    if entity_start != -1:
        entity_end = text.find(';', entity_start)
        if entity_end >= cut and entity_end - entity_start <= 10:
            cut = entity_start
    return cut


def split_slack_text(text, limit=SLACK_BLOCK_LIMIT):
    """ Split ``text`` into ordered chunks of at most ``limit`` characters, ``''.join(chunks) == text``.

    Cut after the last line break (else space) of the window when it is past half the limit, else hard cut;
    never inside a link or an entity. """
    chunks = []
    while len(text) > limit:
        window = text[:limit]
        cut = window.rfind('\n') + 1
        if cut <= limit // 2:
            cut = window.rfind(' ') + 1
        if cut <= limit // 2:
            cut = limit
        cut = _slack_safe_cut(text, cut) or limit
        chunks.append(text[:cut])
        text = text[cut:]
    chunks.append(text)
    return chunks


def slack_messages(text):
    """ Yield (fallback text, section blocks) per Slack message: blocks within the limits, in order. """
    chunks = split_slack_text(text)
    for start in range(0, len(chunks), SLACK_MAX_BLOCKS):
        batch = chunks[start:start + SLACK_MAX_BLOCKS]
        yield ''.join(batch)[:SLACK_TEXT_LIMIT], [{'type': 'section', 'text': {'type': 'mrkdwn', 'text': chunk}} for chunk in batch]


class SlackConnector(models.Model):
    _name = 'slack.connector'
    _description = 'Slack connector settings'

    name = fields.Char(string='Name')
    namespace = fields.Selection([('slack','Slack')], string='Namespace', default='slack')
    workspace_id = fields.Char(string='Workspace ID')
    workspace_name = fields.Char(string='Workspace Name')
    # bot token of the workspace: administrators only
    access_token = fields.Char(string='Access Token', groups='base.group_system')
    active = fields.Boolean(string='Active', default=True)

    _namespace_workspace_uniq = models.Constraint("unique (namespace, workspace_id)", "Workspace ID must be unique!")

    @api.constrains('workspace_id')
    def _check_workspace_id_unique(self):
        # the SQL constraint ignores rows without namespace (entered by hand before the default)
        for connector in self.filtered('workspace_id'):
            duplicate = self.sudo().with_context(active_test=False).search_count([
                ('workspace_id', '=', connector.workspace_id), ('id', '!=', connector.id)], limit=1)
            if duplicate:
                raise ValidationError(_("Workspace ID must be unique!"))


class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    def _notify_get_recipients(self, message, **kwargs):
        recipients_data = super()._notify_get_recipients(message, **kwargs)
        slack_uids = {r['uid'] for r in recipients_data if r['notif'] == 'slack' and r.get('uid')}
        if not slack_uids:
            return recipients_data
        configs = self.env['slack.user.config'].sudo().search([('user_id', 'in', list(slack_uids))])
        uids_without_config = slack_uids - set(configs.user_id.ids)
        # "Handle by Slack" without an active Slack config: deliver in the Odoo Inbox instead of nowhere
        return [
            {**r, 'notif': 'inbox'} if r['notif'] == 'slack' and r.get('uid') in uids_without_config else r
            for r in recipients_data
        ]

    def notify_cancel_by_type(self, notification_type):
        super().notify_cancel_by_type(notification_type)
        # core only cancels 'email': "Discard" of a failed Slack notification would do nothing
        if notification_type == 'slack':
            self._notify_cancel_by_type_generic('slack')
        return True

    def _notify_thread(self, message, **kwargs):
        recipients_data = super()._notify_thread(message, **kwargs)
        # a message scheduled for later is queued by core (mail.message.schedule), which calls _notify_thread
        # again when the schedule fires: Slack is sent then, once (core pops scheduled_date from its own kwargs)
        if not self._is_notification_scheduled(kwargs.get('scheduled_date')):
            self._notify_record_by_slack(message, recipients_data, **kwargs)
        return recipients_data

    def _notify_record_by_slack(self, message, recipients_data, **kwargs):
        """ Notification method: by SLACK.

        One ``mail.notification`` per partner and message; with several active configs the first one decides
        the notification status, every config is still sent. Failures are stored, never raised to the poster.

        :param message: mail.message record to notify;
        :param recipients_data: see ``_notify_thread``;
        :param kwargs: ``skip_existing`` (schedule fire) skips partners already notified for this message;
        """
        partner_ids = [r['id'] for r in recipients_data if r['notif'] == 'slack' and r.get('id')]
        if partner_ids and kwargs.get('skip_existing'):
            notified = self.env['mail.notification'].sudo().search([
                ('mail_message_id', '=', message.id), ('res_partner_id', 'in', partner_ids)]).res_partner_id
            partner_ids = [pid for pid in partner_ids if pid not in notified.ids]
        if not partner_ids:
            return

        text_cache = {}

        def get_text():
            if 'text' not in text_cache:
                text_cache['text'] = self._slack_message_text(message)
            return text_cache['text']

        notif_values = []
        for partner in self.env['res.partner'].sudo().browse(partner_ids):
            users = self.env['res.users'].sudo().search([('partner_id', '=', partner.id)])
            slack_user_configs = users.slack_user_config.filtered('active')
            result = None
            for slack_user_config in slack_user_configs:
                outcome = self._slack_send_to_config(message, slack_user_config, get_text)
                result = result or (slack_user_config, outcome)
            if not result:
                continue
            slack_user_config, (status, failure_type, failure_reason) = result
            notif_values.append({
                'mail_message_id': message.id,
                'res_partner_id': partner.id,
                # core failure lookups (message_has_error, discard) filter on the author
                'author_id': message.author_id.id,
                'notification_type': 'slack',
                'slack_user_config': slack_user_config.id,
                'is_read': True,  # discard Inbox notification
                'notification_status': status,
                'failure_type': failure_type,
                'failure_reason': failure_reason,
            })
        if notif_values:
            self.env['mail.notification'].sudo().create(notif_values)

    def _slack_send_to_config(self, message, slack_user_config, get_text):
        """ Send ``message`` to the Slack member of one user config.

        :return: (notification_status, failure_type, failure_reason)
        """
        if message.message_type == 'notification':
            return 'sent', False, False  # tracking messages are never sent to Slack
        connector = slack_user_config.slack_connector
        if not connector or not connector.active:
            reason = (_('Slack connector %s is archived.', connector.display_name) if connector
                      else _('The Slack user config has no Slack connector.'))
            _logger.error('Slack config %s: %s', slack_user_config.id, reason)
            return 'exception', 'slack_connector_inactive', reason
        if not slack_user_config.member_id:
            reason = _('The Slack user config of %(user)s on %(connector)s has no Member ID.',
                       user=slack_user_config.user_id.display_name, connector=connector.display_name)
            _logger.error('Slack config %s: %s', slack_user_config.id, reason)
            return 'exception', 'slack_member_missing', reason
        access_token = connector.sudo().access_token
        if not access_token:
            # nothing can leave without a token: store a failure, not a sent notification
            reason = _('Slack connector %s has no access token configured.', connector.display_name)
            _logger.error('Slack config %s: %s', slack_user_config.id, reason)
            return 'exception', 'slack_token_missing', reason
        sent = total = 0
        try:
            client = WebClient(token=access_token, base_url=SLACK_API_URL, timeout=SLACK_TIMEOUT)
            parts = list(slack_messages(get_text()))
            total = len(parts)
            for fallback_text, blocks in parts:
                # raises slack_sdk.errors.SlackApiError when Slack answers ok=false;
                # text: fallback for push notifications
                client.chat_postMessage(channel=slack_user_config.member_id, text=fallback_text, blocks=blocks)
                sent += 1
        except Exception as e:
            _logger.exception('Slack config %s: message %s not sent', slack_user_config.id, message.id)
            reason = str(e)
            if sent:
                # earlier parts of a split message were already delivered
                reason = _('%(sent)s of %(total)s Slack messages sent: %(error)s', sent=sent, total=total, error=reason)
            return 'exception', 'slack_server', reason
        return 'sent', False, False

    def _slack_message_text(self, message):
        """ Slack mrkdwn text of ``message``: every part taken from the message is escaped (no mention can fire). """
        web_base_url = self.env['ir.config_parameter'].sudo().get_str('web.base.url')  # must be https if not localhost
        if message.message_type == 'user_notification' or (not message.subtype_id and message.model == 'hr.leave'):
            text = slack_escape(' '.join((message.subject or '').split()))
        else:
            body = str(message.body or '')
            if 'href' in body:
                body = body.replace('/odoo', web_base_url + '/odoo')
            text = slack_html_to_text(body)

        text_slack = _(':speech_balloon: *Notification from Odoo*:')
        model_description = self.env['ir.model'].sudo().search([('model', '=', message.model)], limit=1)
        if model_description:
            text_slack += _('\n*%s:*') % slack_escape(model_description.name)
        if not text:
            text = _('*System Notification (%s)*') % slack_escape(message.subtype_id.name or '')
        text_slack += _('\n*Content*: ') + text
        if message.author_id:
            text_slack += _('\n*Author*: ') + slack_escape(message.author_id.name or '')
        if message.subtype_id:
            text_slack += _('\n*Subtype*: ') + slack_escape(message.subtype_id.name)
        text_slack += _('\n*Link*: ') + slack_escape(web_base_url + f'/odoo/{message.model}/{message.res_id}')
        return text_slack
