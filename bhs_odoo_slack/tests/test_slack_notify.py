# -*- coding: utf-8 -*-
"""Chatter notifications routed to Slack (users with notification_type = 'slack').

Message sent as mrkdwn section blocks, one ``mail.notification`` (type 'slack',
status 'sent') per partner and message, errors logged and stored on the notification, never raised
to the poster. A connector without access token is a failure (status 'exception'), not a sent message.
"""
from datetime import datetime, timedelta
from unittest.mock import patch

from markupsafe import Markup
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from odoo.tests import BaseCase, tagged

from ..models import slack_connector as slack_module
from .common import LOGGER, SLACK_HTTP, SlackCommon


@tagged('post_install', '-at_install')
class TestSlackNotify(SlackCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_slack.notification_type = 'slack'
        cls.record = cls.env['res.partner'].create({'name': 'Slack followed customer'})
        cls.record.message_subscribe(partner_ids=cls.user_slack.partner_id.ids)
        cls.author = cls.env['res.partner'].create({'name': 'Slack Author', 'email': 'slk_author@example.com'})

    def _post(self, body='Hello from the chatter', **kwargs):
        kwargs.setdefault('message_type', 'comment')
        kwargs.setdefault('subtype_xmlid', 'mail.mt_comment')
        return self.record.message_post(body=body, author_id=self.author.id, **kwargs)

    def _slack_notifications(self, message):
        return self.env['mail.notification'].search([
            ('mail_message_id', '=', message.id),
            ('res_partner_id', '=', self.user_slack.partner_id.id),
        ])

    @staticmethod
    def _sent_text(post):
        blocks = post.call_args.kwargs['blocks']
        return blocks[0]['text']['text']

    def test_slack_user_keeps_notification_type(self):  # selection_add 'slack' + core compute
        self.assertEqual(self.user_slack.notification_type, 'slack')

    def test_comment_sent_to_slack(self):  # _notify_thread, _notify_record_by_slack
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post()
        post.assert_called_once()
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs['channel'], 'U_SLACK_USER')
        self.assertEqual(kwargs['blocks'][0]['type'], 'section')
        self.assertEqual(kwargs['blocks'][0]['text']['type'], 'mrkdwn')
        text = self._sent_text(post)
        self.assertEqual(kwargs['text'], text)  # fallback text of push notifications
        self.assertIn('Notification from Odoo', text)
        self.assertIn('Contact', text)  # ir.model name of res.partner
        self.assertIn('Hello from the chatter', text)
        self.assertIn('*Author*: Slack Author', text)
        self.assertIn('*Subtype*: %s' % self.env.ref('mail.mt_comment').name, text)
        self.assertIn(f'/odoo/res.partner/{self.record.id}', text)
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.notification_type, 'slack')
        self.assertEqual(notif.notification_status, 'sent')
        self.assertEqual(notif.slack_user_config, self.config_user)
        self.assertTrue(notif.is_read)
        self.assertFalse(notif.failure_type)

    def test_token_given_to_slack_client(self):
        with patch.object(WebClient, '__init__', return_value=None) as init, \
                patch.object(WebClient, 'chat_postMessage'):
            self._post()
        self.assertEqual(init.call_args.kwargs['token'], 'xoxb-test-token')
        self.assertTrue(init.call_args.kwargs.get('timeout'))

    def test_unmocked_call_never_reaches_slack(self):  # guard of SlackCommon
        with patch(SLACK_HTTP, side_effect=AssertionError('blocked')) as http, \
                self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        http.assert_called_once()
        self.assertTrue(http.call_args.kwargs['url'].startswith('https://slack.com/api/chat.postMessage'))
        self.assertEqual(self._slack_notifications(message).failure_type, 'slack_server')

    def test_links_use_base_url(self):
        self.env['ir.config_parameter'].sudo().set_str('web.base.url', 'https://odoo.example.com')
        with patch.object(WebClient, 'chat_postMessage') as post:
            self._post(body='<p>See <a href="/odoo/res.partner/1">this</a></p>')
        text = self._sent_text(post)
        self.assertIn('https://odoo.example.com/odoo/res.partner/1', text)
        self.assertIn(f'https://odoo.example.com/odoo/res.partner/{self.record.id}', text)

    def test_slack_api_error_is_logged_and_stored(self):  # ok=false answer
        error = SlackApiError('channel_not_found', {'ok': False, 'error': 'channel_not_found'})
        with patch.object(WebClient, 'chat_postMessage', side_effect=error), \
                self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        self.assertTrue(message.exists())
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.notification_type, 'slack')
        self.assertEqual(notif.notification_status, 'exception')
        self.assertEqual(notif.failure_type, 'slack_server')
        self.assertEqual(notif.author_id, self.author)
        self.assertTrue(notif.is_read)
        self.assertIn('channel_not_found', notif.failure_reason)

    def test_network_error_is_logged_and_stored(self):
        with patch.object(WebClient, 'chat_postMessage', side_effect=ConnectionError('slack down')), \
                self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        notif = self._slack_notifications(message)
        self.assertEqual(notif.notification_status, 'exception')
        self.assertEqual(notif.failure_type, 'slack_server')
        self.assertEqual(notif.author_id, self.author)
        self.assertIn('slack down', notif.failure_reason)

    def test_notification_message_type_not_sent(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post(message_type='notification')
        post.assert_not_called()
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.notification_status, 'sent')
        self.assertFalse(notif.failure_type)

    def test_inactive_config_not_sent(self):
        self.config_user.active = False
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post()
        post.assert_not_called()
        self.assertFalse(self._slack_notifications(message).filtered(lambda n: n.notification_type == 'slack'))

    def _inbox_notifications(self, message, user):
        return self.env['mail.notification'].search([
            ('mail_message_id', '=', message.id),
            ('res_partner_id', '=', user.partner_id.id),
            ('notification_type', '=', 'inbox'),
        ])

    def test_inactive_config_falls_back_to_inbox(self):
        self.config_user.active = False
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post()
        post.assert_not_called()
        inbox = self._inbox_notifications(message, self.user_slack)
        self.assertEqual(len(inbox), 1)
        self.assertFalse(inbox.is_read)
        self.assertEqual(self.user_slack.notification_type, 'slack')

    def test_user_without_config_falls_back_to_inbox(self):
        self.config_other.unlink()
        self.user_other.notification_type = 'slack'
        self.record.message_subscribe(partner_ids=self.user_other.partner_id.ids)
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post()
        post.assert_called_once()  # user_slack still on Slack
        self.assertEqual(post.call_args.kwargs['channel'], 'U_SLACK_USER')
        self.assertEqual(len(self._inbox_notifications(message, self.user_other)), 1)
        self.assertFalse(self._inbox_notifications(message, self.user_slack))

    def test_direct_notification_without_config_falls_back_to_inbox(self):  # message_notify
        self.config_user.active = False
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self.record.message_notify(
                partner_ids=self.user_slack.partner_id.ids, body='<p>Direct note</p>', author_id=self.author.id)
        post.assert_not_called()
        self.assertEqual(len(self._inbox_notifications(message, self.user_slack)), 1)

    def test_email_user_not_sent(self):
        self.user_slack.notification_type = 'email'
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post()
        post.assert_not_called()
        self.assertFalse(self._slack_notifications(message).filtered(lambda n: n.notification_type == 'slack'))

    def test_connector_without_token_records_failure(self):
        self.connector.access_token = False
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_not_called()
        self.assertTrue(message.exists())
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.notification_type, 'slack')
        self.assertEqual(notif.slack_user_config, self.config_user)
        self.assertEqual(notif.notification_status, 'exception')
        self.assertEqual(notif.failure_type, 'slack_token_missing')
        self.assertIn('access token', notif.failure_reason)
        self.assertIn(self.connector.display_name, notif.failure_reason)
        self.assertTrue(notif.is_read)

    def test_connector_without_token_failure_seen_and_discarded_by_poster(self):  # core failure UI
        self.connector.access_token = False
        poster = self.user_admin
        record = self.record.with_user(poster)
        with self.assertLogs(LOGGER, level='ERROR'):
            message = record.message_post(body='Hello', message_type='comment', subtype_xmlid='mail.mt_comment')
        notif = self._slack_notifications(message)
        self.assertEqual(notif.author_id, poster.partner_id)
        record.invalidate_recordset(['message_has_error'])
        self.assertTrue(record.message_has_error)
        record.notify_cancel_by_type('slack')
        self.assertEqual(notif.notification_status, 'canceled')

    def test_connector_without_token_other_follower_still_sent(self):  # failure kept per partner
        other_connector = self.env['slack.connector'].create({
            'name': 'Slack: Without token', 'namespace': 'slack', 'workspace_id': 'T_NO_TOKEN'})
        self.config_other.slack_connector = other_connector
        self.user_other.notification_type = 'slack'
        self.record.message_subscribe(partner_ids=self.user_other.partner_id.ids)
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs['channel'], 'U_SLACK_USER')
        sent = self._slack_notifications(message)
        self.assertEqual((sent.notification_status, sent.failure_type), ('sent', False))
        failed = self.env['mail.notification'].search([
            ('mail_message_id', '=', message.id), ('res_partner_id', '=', self.user_other.partner_id.id)])
        self.assertEqual((failed.notification_status, failed.failure_type), ('exception', 'slack_token_missing'))

    def test_direct_notification_without_subject(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self.record.message_notify(
                partner_ids=self.user_slack.partner_id.ids, body='<p>Direct note</p>', author_id=self.author.id)
        self.assertEqual(message.message_type, 'user_notification')
        self.assertFalse(message.subject)
        post.assert_called_once()
        self.assertIn('System Notification', self._sent_text(post))
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertFalse(notif.failure_type)

    def test_direct_notification_with_subject(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            self.record.message_notify(
                partner_ids=self.user_slack.partner_id.ids, body='<p>Body</p>', subject='Leave approved',
                author_id=self.author.id)
        self.assertIn('*Content*: Leave approved', self._sent_text(post))


    # ------------------------------------------------------------------ scheduled messages
    def test_scheduled_message_sent_once_when_schedule_fires(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post(scheduled_date=datetime.now() + timedelta(days=2))
        post.assert_not_called()
        self.assertFalse(self._slack_notifications(message))
        schedule = self.env['mail.message.schedule'].sudo().search([('mail_message_id', '=', message.id)])
        self.assertEqual(len(schedule), 1)
        with patch.object(WebClient, 'chat_postMessage') as post:
            schedule._send_notifications()
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs['channel'], 'U_SLACK_USER')
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual((notif.notification_type, notif.notification_status), ('slack', 'sent'))

    def test_past_scheduled_date_sent_immediately(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post(scheduled_date=datetime.now() - timedelta(days=1))
        post.assert_called_once()
        self.assertEqual(len(self._slack_notifications(message)), 1)

    def test_skip_existing_does_not_send_twice(self):  # schedule fire passes skip_existing=True
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post()
            self.record._notify_record_by_slack(message, [{
                'id': self.user_slack.partner_id.id, 'notif': 'slack', 'uid': self.user_slack.id,
            }], skip_existing=True)
        post.assert_called_once()
        self.assertEqual(len(self._slack_notifications(message)), 1)

    # ------------------------------------------------------------------ failures recorded
    def test_empty_member_id_records_failure(self):
        self.config_user.member_id = False
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_not_called()
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.notification_status, 'exception')
        self.assertEqual(notif.failure_type, 'slack_member_missing')
        self.assertEqual(notif.author_id, self.author)
        self.assertEqual(notif.slack_user_config, self.config_user)
        self.assertTrue(notif.failure_reason)
        self.assertTrue(notif.is_read)

    def test_archived_connector_not_sent(self):
        self.connector.active = False
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_not_called()
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.notification_status, 'exception')
        self.assertEqual(notif.failure_type, 'slack_connector_inactive')
        self.assertEqual(notif.author_id, self.author)
        self.assertIn(self.connector.display_name, notif.failure_reason)

    def test_config_without_connector_not_sent(self):
        self.config_user.slack_connector = False
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_not_called()
        notif = self._slack_notifications(message)
        self.assertEqual((notif.notification_status, notif.failure_type), ('exception', 'slack_connector_inactive'))

    def test_archived_connector_checked_before_token(self):
        self.connector.write({'active': False, 'access_token': False})
        self.config_user.member_id = False
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_not_called()
        self.assertEqual(self._slack_notifications(message).failure_type, 'slack_connector_inactive')

    def test_empty_member_checked_before_token(self):
        self.connector.access_token = False
        self.config_user.member_id = False
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_not_called()
        self.assertEqual(self._slack_notifications(message).failure_type, 'slack_member_missing')

    def test_sent_notification_has_author(self):
        with patch.object(WebClient, 'chat_postMessage'):
            message = self._post()
        self.assertEqual(self._slack_notifications(message).author_id, self.author)

    # ------------------------------------------------------------------ escaping and blocks
    def test_mentions_in_text_cannot_ping(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            self._post(body='<!channel> & <@U1>')
        text = self._sent_text(post)
        self.assertIn('&lt;!channel&gt; &amp; &lt;@U1&gt;', text)
        self.assertNotIn('<!channel>', text)
        self.assertNotIn('<@U1>', text)

    def test_mentions_in_html_body_cannot_ping(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            self._post(body=Markup('<p>&lt;!here&gt; hi &lt;@U2|bob&gt;</p>'))
        text = self._sent_text(post)
        self.assertIn('&lt;!here&gt; hi &lt;@U2|bob&gt;', text)
        self.assertNotIn('<!here>', text)

    def test_link_markup_kept_after_escape(self):
        self.env['ir.config_parameter'].sudo().set_str('web.base.url', 'https://odoo.example.com')
        with patch.object(WebClient, 'chat_postMessage') as post:
            self._post(body=Markup('<p>See <a href="/odoo/res.partner/1?a=1&amp;b=2">this &amp; that</a></p>'))
        text = self._sent_text(post)
        self.assertIn('<https://odoo.example.com/odoo/res.partner/1?a=1&amp;b=2|this &amp; that>', text)

    def test_other_text_parts_escaped(self):
        self.author.name = 'Tom <!channel> & Co'
        with patch.object(WebClient, 'chat_postMessage') as post:
            self._post()
        self.assertIn('*Author*: Tom &lt;!channel&gt; &amp; Co', self._sent_text(post))

    def test_long_text_split_in_blocks(self):
        body = ' '.join(f'w{i:04d}' for i in range(1200))  # about 7200 characters
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post(body=body)
        post.assert_called_once()
        blocks = post.call_args.kwargs['blocks']
        self.assertGreaterEqual(len(blocks), 3)
        chunks = [b['text']['text'] for b in blocks]
        self.assertTrue(all(b['type'] == 'section' and b['text']['type'] == 'mrkdwn' for b in blocks))
        self.assertTrue(all(0 < len(c) <= slack_module.SLACK_BLOCK_LIMIT for c in chunks))
        full = ''.join(chunks)
        self.assertIn(body, full)
        self.assertEqual(post.call_args.kwargs['text'], full)
        self.assertIn(f'/odoo/res.partner/{self.record.id}', chunks[-1])
        self.assertEqual(self._slack_notifications(message).notification_status, 'sent')

    def test_very_long_text_sent_in_several_messages(self):
        body = ' '.join(f'w{i:05d}' for i in range(30000))  # about 210000 characters -> more than 50 blocks
        with patch.object(WebClient, 'chat_postMessage') as post:
            message = self._post(body=body)
        self.assertGreaterEqual(post.call_count, 2)
        chunks = []
        for call in post.call_args_list:
            blocks = call.kwargs['blocks']
            self.assertLessEqual(len(blocks), slack_module.SLACK_MAX_BLOCKS)
            self.assertLessEqual(len(call.kwargs['text']), slack_module.SLACK_TEXT_LIMIT)
            self.assertEqual(call.kwargs['channel'], 'U_SLACK_USER')
            chunks += [b['text']['text'] for b in blocks]
        self.assertTrue(all(len(c) <= slack_module.SLACK_BLOCK_LIMIT for c in chunks))
        self.assertIn(body, ''.join(chunks))
        notif = self._slack_notifications(message)
        self.assertEqual((len(notif), notif.notification_status), (1, 'sent'))


    def test_partial_send_of_split_message_reported(self):
        body = ' '.join(f'w{i:05d}' for i in range(30000))  # more than 50 blocks -> 2 Slack messages
        error = SlackApiError('rate_limited', {'ok': False, 'error': 'rate_limited'})
        with patch.object(WebClient, 'chat_postMessage', side_effect=[None, error]) as post, \
                self.assertLogs(LOGGER, level='ERROR'):
            message = self._post(body=body)
        self.assertEqual(post.call_count, 2)
        notif = self._slack_notifications(message)
        self.assertEqual((notif.notification_status, notif.failure_type), ('exception', 'slack_server'))
        self.assertIn('1 of 2 Slack messages sent', notif.failure_reason)
        self.assertIn('rate_limited', notif.failure_reason)

    def test_two_configs_both_sent_first_decides_status(self):
        # first config (lowest id) on a connector without token, second one on a connector with a token
        self.connector.access_token = False
        second_connector = self.env['slack.connector'].create({
            'name': 'Slack: Second workspace', 'namespace': 'slack', 'workspace_id': 'T_SECOND',
            'access_token': 'xoxb-second-token'})
        config_second = self.env['slack.user.config'].create({
            'user_id': self.user_slack.id, 'slack_connector': second_connector.id, 'member_id': 'U_SECOND'})
        self.assertLess(self.config_user.id, config_second.id)
        with patch.object(WebClient, 'chat_postMessage') as post, self.assertLogs(LOGGER, level='ERROR'):
            message = self._post()
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs['channel'], 'U_SECOND')
        notif = self._slack_notifications(message)
        self.assertEqual(len(notif), 1)
        self.assertEqual(notif.slack_user_config, self.config_user)
        self.assertEqual((notif.notification_status, notif.failure_type), ('exception', 'slack_token_missing'))

    def test_subject_mentions_cannot_ping(self):
        with patch.object(WebClient, 'chat_postMessage') as post:
            self.record.message_notify(
                partner_ids=self.user_slack.partner_id.ids, body='<p>Body</p>', subject='<!channel> & x',
                author_id=self.author.id)
        text = self._sent_text(post)
        self.assertIn('&lt;!channel&gt; &amp; x', text)
        self.assertNotIn('<!channel>', text)

@tagged('post_install', '-at_install')
class TestSlackTextHelpers(BaseCase):

    def test_escape(self):
        self.assertEqual(slack_module.slack_escape('<!channel> & <@U1>'), '&lt;!channel&gt; &amp; &lt;@U1&gt;')
        self.assertEqual(slack_module.slack_escape(''), '')

    def test_html_converter_escapes_text_and_keeps_links(self):
        out = slack_module.slack_html_to_text('<p>a &lt;!here&gt; &amp; <a href="https://x.test/?a=1&amp;b=2">l &lt;b&gt;</a></p>')
        self.assertIn('a &lt;!here&gt; &amp;', out)
        self.assertIn('<https://x.test/?a=1&amp;b=2|l &lt;b&gt;>', out)

    def test_html_converter_keeps_final_ampersand_text(self):  # parser closed: buffered tail flushed
        self.assertEqual(slack_module.slack_html_to_text('R&D'), 'R&amp;D')
        self.assertTrue(slack_module.slack_html_to_text('<p>Ask</p>Q&A').endswith('Q&amp;A'))

    def test_html_converter_encodes_pipe_in_link(self):
        out = slack_module.slack_html_to_text('<a href="https://x.test/?a=1|2">label</a>')
        self.assertIn('<https://x.test/?a=1%7C2|label>', out)

    def test_fallback_text_capped(self):
        messages = list(slack_module.slack_messages('word ' * 60000))
        self.assertGreaterEqual(len(messages), 2)
        for fallback, blocks in messages:
            self.assertLessEqual(len(fallback), slack_module.SLACK_TEXT_LIMIT)
            self.assertLessEqual(len(blocks), slack_module.SLACK_MAX_BLOCKS)

    def test_short_text_one_chunk(self):
        self.assertEqual(slack_module.split_slack_text('hello'), ['hello'])
        self.assertEqual(slack_module.split_slack_text(''), [''])

    def test_split_invariant_and_limit(self):
        text = ('lorem ipsum dolor ' * 600) + '\n' + ('x' * 4000)
        chunks = slack_module.split_slack_text(text, 3000)
        self.assertEqual(''.join(chunks), text)
        self.assertTrue(all(0 < len(c) <= 3000 for c in chunks))

    def test_split_prefers_newline_then_space(self):
        text = 'a' * 2000 + '\n' + 'b' * 500 + ' ' + 'c' * 1000
        self.assertEqual(slack_module.split_slack_text(text, 3000)[0], 'a' * 2000 + '\n')
        text = 'a' * 2000 + ' ' + 'b' * 1500
        self.assertEqual(slack_module.split_slack_text(text, 3000)[0], 'a' * 2000 + ' ')

    def test_split_hard_cut_without_separator(self):
        self.assertEqual([len(c) for c in slack_module.split_slack_text('a' * 7000, 3000)], [3000, 3000, 1000])

    def test_split_never_inside_link(self):
        link = '<https://example.com/' + 'p' * 100 + '|label>'
        text = 'x' * 2950 + link + 'y' * 100
        chunks = slack_module.split_slack_text(text, 3000)
        self.assertEqual(''.join(chunks), text)
        self.assertEqual(chunks[0], 'x' * 2950)
        self.assertTrue(chunks[1].startswith('<https://'))

    def test_split_never_inside_entity(self):
        for cut_in in range(1, 5):
            text = 'x' * (3000 - cut_in) + '&amp;' + 'y' * 100
            chunks = slack_module.split_slack_text(text, 3000)
            self.assertEqual(''.join(chunks), text)
            self.assertEqual(chunks[0], 'x' * (3000 - cut_in))
            self.assertTrue(chunks[1].startswith('&amp;'))

@tagged('post_install', '-at_install')
class TestSlackUserArchive(SlackCommon):

    def test_archive_user_archives_configs(self):  # res.users.write 'active'
        self.user_slack.active = False
        self.assertFalse(self.config_user.active)
        self.assertTrue(self.config_other.active)
        self.user_slack.active = True
        self.assertTrue(self.config_user.active)
