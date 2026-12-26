import hashlib
import hmac
import json
import time

from odoo.tests import HttpCase, tagged

URL = '/sms/webhook/nimba'
SECRET = 'webhook-secret'


@tagged('post_install', '-at_install')
class TestWebhook(HttpCase):

    def setUp(self):
        super().setUp()
        self.env.company.sms_nimba_webhook_secret = SECRET
        self.sms = self.env['sms.sms'].create([
            {'number': number, 'body': 'x', 'state': 'pending', 'sms_nimba_sid': 'm-1'}
            for number in ('+224620000001', '620 00 00 02')
        ])

    def report(self, url=URL, secret=SECRET, age=0, headers=None, **values):
        payload = {'messageid': 'm-1', 'contact': '+224620000002', 'status': 'received'}
        body = json.dumps({**payload, **values}).encode()
        stamp = str(int(time.time()) - age)
        signature = hmac.new(secret.encode(), stamp.encode() + b'.' + body, hashlib.sha256)
        if headers is None:
            headers = {'X-Nimba-Timestamp': stamp, 'X-Nimba-Signature': f'sha256={signature.hexdigest()}'}
        return self.url_open(url, data=body, headers={'Content-Type': 'application/json', **headers})

    def states(self):
        self.sms.invalidate_recordset()
        return self.sms.mapped('state')

    def test_signed_report_updates_only_the_recipient(self):
        self.assertEqual(self.report().status_code, 200)
        self.assertEqual(self.states(), ['pending', 'sent'])

    def test_failed_report(self):
        self.assertEqual(self.report(status='failed').status_code, 200)
        self.assertEqual(self.states(), ['pending', 'error'])

    def test_unknown_status_or_recipient_changes_nothing(self):
        for values in ({'status': 'queued'}, {'contact': '+224699999999'}, {'contact': ''}):
            self.assertEqual(self.report(**values).status_code, 200)
        self.assertEqual(self.states(), ['pending', 'pending'])

    def test_forged_reports_are_refused(self):
        attempts = (
            {'secret': 'other'}, {'age': 301}, {'age': -302}, {'headers': {}},
            {'headers': {'X-Nimba-Timestamp': 'x', 'X-Nimba-Signature': SECRET}},
            {'headers': {}, 'url': f'{URL}?secret=wrong'},
            {'headers': {}, 'url': f'{URL}/{self.env.cr.dbname}'},
        )
        for attempt in attempts:
            with self.subTest(attempt):
                self.assertEqual(self.report(**attempt).status_code, 401)
        self.assertEqual(self.states(), ['pending', 'pending'])

    def test_missing_secret_refuses_everything(self):
        self.env.company.sms_nimba_webhook_secret = False
        self.assertEqual(self.report(secret='').status_code, 401)
        self.assertEqual(self.report(headers={}, url=f'{URL}?secret=').status_code, 401)

    def test_shared_secret_in_the_url(self):
        self.env.company.sms_nimba_webhook_secret = False
        self.env['ir.config_parameter'].sudo().set_param('sms.nimba_webhook_secret', SECRET)
        self.assertEqual(self.report(headers={}, url=f'{URL}?secret={SECRET}').status_code, 200)
        self.assertEqual(self.states(), ['pending', 'sent'])

    def test_probe_and_invalid_payload(self):
        self.assertEqual(self.url_open(URL).status_code, 200)
        self.assertEqual(self.report(messageid=None).status_code, 400)

    def test_wizard_saves_the_secret(self):
        action = self.env.company._action_open_nimba_sms_manage()
        wizard = self.env['sms.nimba.account.wizard'].browse(action['res_id'])
        self.assertEqual(wizard.nimba_webhook_secret, SECRET)
        wizard.write({
            'nimba_service_id': 's', 'nimba_secret_token': 't',
            'nimba_sender_name': 'NIMBA', 'nimba_webhook_secret': 'new',
        })
        wizard.action_save()
        self.assertEqual(self.env.company.sms_nimba_webhook_secret, 'new')
