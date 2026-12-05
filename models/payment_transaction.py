import logging
from urllib.parse import urlencode

from werkzeug import urls

from odoo import _, models
from odoo.tools import hmac as hmac_tool
from odoo.exceptions import ValidationError

from odoo.addons.payment import utils as payment_utils
from odoo.addons.payment_paysera import const
from odoo.addons.payment_paysera.controllers.main import PayseraController

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    # ------------------------------------------------------------------
    # Nukreipimas į Paysera
    # ------------------------------------------------------------------

    def _paysera_get_lang(self):
        provider = self.provider_id
        if provider.paysera_lang != 'auto':
            return provider.paysera_lang or const.DEFAULT_LANG
        lang = (self.partner_lang or '').split('_')[0]
        return const.LANG_MAPPING.get(lang, const.DEFAULT_LANG)

    def _paysera_prepare_request_params(self):
        """Paysera užklausos parametrai (prieš pasirašant)."""
        self.ensure_one()
        base_url = self.provider_id.get_base_url()
        # Kaip payment_utils.generate_access_token, bet veikia ir ne HTTP užklausoje.
        access_token = hmac_tool(self.env(su=True), 'generate_access_token', self.reference)
        back_query = urlencode({'reference': self.reference, 'access_token': access_token})
        first_name, last_name = payment_utils.split_partner_name(self.partner_name or '')
        params = {
            'orderid': self.reference,
            'accepturl': urls.url_join(base_url, PayseraController._accept_url) + '?' + back_query,
            'cancelurl': urls.url_join(base_url, PayseraController._cancel_url) + '?' + back_query,
            'callbackurl': urls.url_join(base_url, PayseraController._callback_url),
            'lang': self._paysera_get_lang(),
            'amount': payment_utils.to_minor_currency_units(self.amount, self.currency_id),
            'currency': self.currency_id.name,
            'p_firstname': first_name,
            'p_lastname': last_name,
            'p_email': self.partner_email or '',
            'test': '1' if self.provider_id.state == 'test' else '0',
        }
        if self.partner_country_id:
            params['country'] = self.partner_country_id.code
        # Tušti laukai Paysera nereikalingi.
        return {k: v for k, v in params.items() if v not in (None, '')}

    def _get_specific_rendering_values(self, processing_values):
        res = super()._get_specific_rendering_values(processing_values)
        if self.provider_code != 'paysera':
            return res
        signed = self.provider_id._paysera_sign_request(self._paysera_prepare_request_params())
        return {
            'api_url': self.provider_id._paysera_get_api_url(),
            'data': signed['data'],
            'sign': signed['sign'],
        }

    # ------------------------------------------------------------------
    # Atsakymo (callback) apdorojimas
    # ------------------------------------------------------------------

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != 'paysera' or len(tx) == 1:
            return tx

        reference = notification_data.get('orderid')
        if not reference:
            raise ValidationError("Paysera: " + _("Atsakyme nėra užsakymo numerio (orderid)."))
        tx = self.search([('reference', '=', reference), ('provider_code', '=', 'paysera')])
        if not tx:
            raise ValidationError(
                "Paysera: " + _("Nerastas mokėjimas su numeriu %s.", reference)
            )
        return tx

    def _process_notification_data(self, notification_data):
        super()._process_notification_data(notification_data)
        if self.provider_code != 'paysera':
            return

        # Test mokėjimas visada „sėkmingas“, bet pinigai negaunami: gyvame režime jo nepriimame.
        if notification_data.get('test') == '1' and self.provider_id.state == 'enabled':
            _logger.warning("Paysera: gautas test mokėjimas %s, kai tiekėjas gyvame režime; ignoruojama.",
                            self.reference)
            raise ValidationError("Paysera: " + _("Test mokėjimas nepriimamas gyvame režime."))

        status = str(notification_data.get('status', ''))
        if notification_data.get('requestid'):
            self.provider_reference = notification_data['requestid']

        if status == const.STATUS_SUCCESS:
            expected_amount = payment_utils.to_minor_currency_units(self.amount, self.currency_id)
            amount = notification_data.get('amount')
            currency = notification_data.get('currency')
            if str(amount) != str(expected_amount) or (currency or '').upper() != self.currency_id.name:
                _logger.warning(
                    "Paysera: mokėjimo %s suma nesutampa: gauta %s %s, laukta %s %s",
                    self.reference, amount, currency, expected_amount, self.currency_id.name,
                )
                self._set_error(_(
                    "Paysera: gauta suma (%(amount)s %(currency)s) nesutampa su užsakymo suma.",
                    amount=amount, currency=currency,
                ))
                return
            self._set_done()
        elif status in const.STATUS_PENDING:
            self._set_pending()
        elif status == const.STATUS_NOT_EXECUTED:
            self._set_canceled(_("Paysera: mokėjimas neįvykdytas."))
        elif status in (const.STATUS_ADDITIONAL_INFO, const.STATUS_REFUNDED):
            # 3 – tik papildoma informacija; 5 – grąžinimas (Odoo jo automatiškai neapdoroja).
            _logger.info("Paysera: mokėjimas %s, būsena %s – būsena nekeičiama.", self.reference, status)
            if status == const.STATUS_REFUNDED:
                self._log_message_on_linked_documents(_(
                    "Paysera praneša, kad mokėjimas %s grąžintas. Patikrinkite ir, jei reikia, "
                    "sukurkite kreditinę sąskaitą rankiniu būdu.", self.reference,
                ))
        else:
            _logger.warning("Paysera: nežinoma būsena %s mokėjimui %s", status, self.reference)
            self._set_error(_("Paysera: nežinoma mokėjimo būsena %s.", status))
