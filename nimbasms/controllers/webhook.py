# -*- coding: utf-8 -*-

import json
import logging

from odoo import http
from odoo.http import request
from odoo.addons.nimbasms.tools.webhook_signature import is_shared_secret, is_signed

_logger = logging.getLogger(__name__)

NIMBA_TO_SMS_STATE = {
    'received': 'sent',
    'failed': 'error',
}


class NimbaSmsWebhook(http.Controller):
    """Receives the delivery reports of Nimba SMS for the current database."""

    @http.route(
        ['/sms/webhook/nimba', '/sms/webhook/nimba/<string:db_name>'],
        type='http', auth='public', methods=['POST', 'GET'], csrf=False,
    )
    def nimba_sms_delivery_callback(self, db_name=None, **kwargs):
        # Nimba SMS checks that the URL answers before saving it.
        if request.httprequest.method == 'GET':
            return self._json({'status': 'ok'})
        if not self._is_authentic(kwargs.get('secret')):
            _logger.warning("Nimba SMS webhook refused: invalid signature or missing secret")
            return self._json({'status': 'error', 'message': 'Unauthorized'}, 401)

        try:
            data = json.loads(request.httprequest.get_data())
        except ValueError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get('messageid'), str):
            return self._json({'status': 'error', 'message': 'Invalid payload'}, 400)

        self._process_delivery_status(data)
        return self._json({'status': 'success'})

    @staticmethod
    def _json(payload, status=200):
        return request.make_json_response(payload, status=status)

    @staticmethod
    def _webhook_secrets():
        """One secret per Nimba SMS account, hence per company."""
        companies = request.env['res.company'].sudo().search([
            ('sms_nimba_webhook_secret', '!=', False),
        ])
        shared = request.env['ir.config_parameter'].sudo().get_param('sms.nimba_webhook_secret')
        return [secret for secret in [*companies.mapped('sms_nimba_webhook_secret'), shared] if secret]

    def _is_authentic(self, provided_secret):
        headers = request.httprequest.headers
        timestamp = headers.get('X-Nimba-Timestamp')
        secrets = self._webhook_secrets()
        if timestamp is None:
            return any(is_shared_secret(secret, provided_secret) for secret in secrets)
        body = request.httprequest.get_data()
        signature = headers.get('X-Nimba-Signature')
        return any(is_signed(secret, timestamp, signature, body) for secret in secrets)

    @staticmethod
    def _digits(number):
        return ''.join(char for char in str(number or '') if char.isdigit())

    def _find_sms(self, messageid, contact):
        """A Nimba SMS message id is shared by every recipient of a batch."""
        batch = request.env['sms.sms'].sudo().search([('sms_nimba_sid', '=', messageid)])
        if len(batch) <= 1:
            return batch
        contact = self._digits(contact)

        def is_recipient(sms):
            number = self._digits(sms.number)
            return len(number) >= 8 and contact.endswith(number)

        return batch.filtered(is_recipient)[:1]

    def _process_delivery_status(self, data):
        state = NIMBA_TO_SMS_STATE.get(str(data.get('status')).lower())
        sms = self._find_sms(data['messageid'], data.get('contact'))
        if not state or not sms:
            _logger.info("Nimba SMS webhook ignored for message %r", data['messageid'][:64])
            return

        tracker = request.env['sms.tracker'].sudo().search(
            [('sms_uuid', '=', sms.uuid)], limit=1,
        ) if sms.uuid else None
        if not tracker:
            values = {'state': state}
            if state == 'error':
                values['failure_type'] = 'unknown'
            sms.write(values)
        elif state == 'error':
            tracker._action_update_from_nimba_error(str(data.get('error') or 'Delivery failed'))
        else:
            tracker._action_update_from_sms_state(state)
        _logger.info("SMS %s updated to %s", sms.id, state)
