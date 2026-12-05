import logging
import pprint

from werkzeug.exceptions import Forbidden

from odoo import http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils

_logger = logging.getLogger(__name__)


class PayseraController(http.Controller):
    _accept_url = '/payment/paysera/accept'
    _cancel_url = '/payment/paysera/cancel'
    _callback_url = '/payment/paysera/callback'

    # ------------------------------------------------------------------
    # callbackurl – Paysera serveris praneša apie mokėjimą (patikimas šaltinis)
    # ------------------------------------------------------------------

    @http.route(_callback_url, type='http', auth='public', methods=['GET', 'POST'], csrf=False,
                save_session=False)
    def paysera_callback(self, **raw_data):
        """Paysera serverio pranešimas. Atsakymas „OK“ reiškia, kad pranešimas priimtas.

        Jei „OK“ negrąžinama, Paysera bando dar 3 kartus (po 1, 3 ir 24 val.).
        """
        _logger.info("Paysera callback: %s", pprint.pformat({k: v for k, v in raw_data.items() if k != 'data'}))
        try:
            tx_sudo = self._paysera_handle(raw_data)
        except Forbidden:
            return request.make_response('Error: invalid signature', status=403,
                                         headers=[('Content-Type', 'text/plain')])
        except ValidationError as e:
            _logger.warning("Paysera callback atmestas: %s", e)
            return request.make_response('Error: %s' % e, status=400,
                                         headers=[('Content-Type', 'text/plain')])
        _logger.info("Paysera callback priimtas: %s → %s", tx_sudo.reference, tx_sudo.state)
        return request.make_response('OK', headers=[('Content-Type', 'text/plain')])

    # ------------------------------------------------------------------
    # accepturl / cancelurl – pirkėjo naršyklė grįžta iš Paysera
    # ------------------------------------------------------------------

    @http.route(_accept_url, type='http', auth='public', methods=['GET'], csrf=False)
    def paysera_accept(self, reference=None, access_token=None, **raw_data):
        """Pirkėjas grįžo po mokėjimo. Jei Paysera atsiuntė pasirašytus duomenis, apdorojame juos
        (dažniausiai callback jau būna atėjęs), tada rodome standartinį /payment/status puslapį."""
        if raw_data.get('data'):
            try:
                self._paysera_handle(raw_data)
            except (Forbidden, ValidationError) as e:
                _logger.warning("Paysera accepturl duomenys atmesti: %s", e)
        elif self._paysera_check_token(reference, access_token):
            # Duomenų nėra: pažymime laukiančiu, kol ateis callback.
            tx_sudo = self._paysera_find_tx(reference)
            if tx_sudo and tx_sudo.state == 'draft':
                tx_sudo._set_pending()
        return request.redirect('/payment/status')

    @http.route(_cancel_url, type='http', auth='public', methods=['GET'], csrf=False)
    def paysera_cancel(self, reference=None, access_token=None, **kwargs):
        """Pirkėjas atšaukė mokėjimą Paysera puslapyje."""
        if self._paysera_check_token(reference, access_token):
            tx_sudo = self._paysera_find_tx(reference)
            if tx_sudo and tx_sudo.state in ('draft', 'pending'):
                tx_sudo._set_canceled(request.env._("Mokėjimas atšauktas Paysera puslapyje."))
        return request.redirect('/payment/status')

    # ------------------------------------------------------------------
    # Pagalbiniai
    # ------------------------------------------------------------------

    @staticmethod
    def _paysera_check_token(reference, access_token):
        return bool(reference and access_token
                    and payment_utils.check_access_token(access_token, reference))

    @staticmethod
    def _paysera_find_tx(reference):
        return request.env['payment.transaction'].sudo().search(
            [('reference', '=', reference), ('provider_code', '=', 'paysera')], limit=1
        )

    @staticmethod
    def _paysera_providers():
        return request.env['payment.provider'].sudo().search([
            ('code', '=', 'paysera'), ('state', '!=', 'disabled'),
        ])

    @classmethod
    def _paysera_handle(cls, raw_data):
        """Patikrina parašą, suranda mokėjimą ir atnaujina jo būseną.

        Kelių įmonių atveju gali būti keli Paysera tiekėjai: tinka tas, kurio slaptažodžiu
        parašas teisingas, o projekto ID sutampa.

        :raise Forbidden: parašas netinka nė vienam tiekėjui.
        :raise ValidationError: mokėjimas nerastas arba duomenys neteisingi.
        """
        notification_data = None
        provider_sudo = None
        for provider in cls._paysera_providers():
            try:
                notification_data = provider._paysera_parse_notification(raw_data)
                provider_sudo = provider
                break
            except ValidationError as e:
                _logger.info("Paysera: tiekėjui %s atsakymas netinka: %s", provider.id, e)
        if notification_data is None:
            _logger.warning("Paysera: atsakymo parašas neteisingas arba tiekėjas nerastas")
            raise Forbidden()

        tx_sudo = request.env['payment.transaction'].sudo()._get_tx_from_notification_data(
            'paysera', notification_data
        )
        if tx_sudo.provider_id != provider_sudo:
            raise ValidationError("Paysera: mokėjimas priklauso kitam tiekėjui.")
        tx_sudo._handle_notification_data('paysera', notification_data)
        return tx_sudo
