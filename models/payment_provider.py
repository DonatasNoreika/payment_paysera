import base64
import hashlib
import hmac
import logging
from urllib.parse import parse_qsl, urlencode

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.payment_paysera import const

_logger = logging.getLogger(__name__)


def _encode_safe_url_base64(text):
    """Base64, kuriame „+“ pakeistas „-“, o „/“ – „_“ (kaip WebToPay_Util)."""
    return base64.b64encode(text).decode().translate(str.maketrans('+/', '-_'))


def _decode_safe_url_base64(text):
    return base64.b64decode(text.translate(str.maketrans('-_', '+/')), validate=True)


class PaymentProvider(models.Model):
    _inherit = 'payment.provider'

    code = fields.Selection(
        selection_add=[('paysera', "Paysera")], ondelete={'paysera': 'set default'}
    )
    paysera_project_id = fields.Char(
        string="Paysera projekto ID",
        help="Projekto numeris iš Paysera savitarnos: Projektai ir veiklos → projektas → „Projekto ID“.",
        required_if_provider='paysera',
        copy=False,
    )
    paysera_sign_password = fields.Char(
        string="Paysera projekto slaptažodis",
        help="Projekto (parašo) slaptažodis iš Paysera projekto nustatymų → „Bendrieji projekto nustatymai“.",
        required_if_provider='paysera',
        groups='base.group_system',
        copy=False,
    )
    paysera_lang = fields.Selection(
        string="Paysera puslapio kalba",
        selection=[
            ('LIT', "Lietuvių"),
            ('ENG', "Anglų"),
            ('auto', "Pagal pirkėjo kalbą"),
        ],
        default='LIT',
        help="„Pagal pirkėjo kalbą“: lietuviams LIT, kitiems pagal jų Odoo kalbą (jei Paysera ją palaiko), "
             "kitaip LIT.",
    )

    # ------------------------------------------------------------------
    # Standartiniai payment metodai
    # ------------------------------------------------------------------

    def _get_supported_currencies(self):
        supported_currencies = super()._get_supported_currencies()
        if self.code == 'paysera':
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name in const.SUPPORTED_CURRENCIES
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        default_codes = super()._get_default_payment_method_codes()
        if self.code != 'paysera':
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    # ------------------------------------------------------------------
    # Paysera parašai
    # ------------------------------------------------------------------

    def _paysera_get_api_url(self):
        self.ensure_one()
        return const.PAY_URL

    def _paysera_sign_request(self, params):
        """Užkoduoja užklausos parametrus ir pasirašo juos (kaip WebToPay_RequestBuilder).

        data = urlsafe_base64(http_build_query(params)), sign = md5(data + slaptažodis).

        :param dict params: Paysera užklausos parametrai (be projectid ir version – jie pridedami čia).
        :return: {'data': ..., 'sign': ...}
        """
        self.ensure_one()
        params = dict(params, projectid=self.paysera_project_id, version=const.API_VERSION)
        query = urlencode([(k, '' if v is None else str(v)) for k, v in params.items()])
        data = _encode_safe_url_base64(query.encode())
        sign = hashlib.md5((data + self.sudo().paysera_sign_password).encode()).hexdigest()
        return {'data': data, 'sign': sign}

    def _paysera_parse_notification(self, raw_data):
        """Patikrina Paysera atsakymo (callback / accepturl) parašą ir grąžina iškoduotus duomenis.

        Palaikomi abu Paysera režimai:
        - pasirašytas: `data` + `ss1` (md5(data + slaptažodis)), `ss2`/`ss3` (RSA) ignoruojami;
        - užšifruotas (projekte įjungtas šifravimas): `data` užšifruotas AES-256-GCM projekto slaptažodžiu.

        :param dict raw_data: Gauti GET/POST parametrai.
        :return: Iškoduoti parametrai (orderid, status, amount, currency, test, ...).
        :raise ValidationError: Jei parašas neteisingas, duomenys neiškoduojami ar projektas ne tas.
        """
        self.ensure_one()
        data = raw_data.get('data')
        if not data:
            raise ValidationError("Paysera: " + _("Atsakyme nėra „data“ parametro."))
        password = self.sudo().paysera_sign_password or ''
        if not password:
            raise ValidationError("Paysera: " + _("Nenurodytas projekto slaptažodis."))

        try:
            if any(key in raw_data for key in ('ss1', 'ss2', 'ss3')):
                received = raw_data.get('ss1') or ''
                expected = hashlib.md5((data + password).encode()).hexdigest()
                if not received or not hmac.compare_digest(received.encode(), expected.encode()):
                    raise ValidationError("Paysera: " + _("Neteisingas parašas (ss1)."))
                query = _decode_safe_url_base64(data).decode()
            else:
                query = self._paysera_decrypt(_decode_safe_url_base64(data), password)
        except (ValueError, UnicodeDecodeError) as e:
            raise ValidationError("Paysera: " + _("Nepavyko iškoduoti atsakymo: %s", e)) from e

        values = dict(parse_qsl(query, keep_blank_values=True))
        if str(values.get('projectid')) != str(self.paysera_project_id):
            raise ValidationError("Paysera: " + _(
                "Atsakymas skirtas kitam projektui (%(got)s, laukta %(expected)s).",
                got=values.get('projectid'), expected=self.paysera_project_id,
            ))
        return values

    @staticmethod
    def _paysera_gcm_key(password):
        # PHP openssl_decrypt raktą trumpina arba papildo nuliais iki 32 baitų.
        return password.encode()[:32].ljust(32, b'\0')

    def _paysera_decrypt(self, payload, password):
        if len(payload) <= const.GCM_IV_LENGTH + const.GCM_TAG_LENGTH:
            raise ValidationError("Paysera: " + _("Per trumpas užšifruotas atsakymas."))
        iv = payload[:const.GCM_IV_LENGTH]
        try:
            # AESGCM tikisi ciphertext + tag – būtent toks ir yra likęs payload.
            plain = AESGCM(self._paysera_gcm_key(password)).decrypt(iv, payload[const.GCM_IV_LENGTH:], None)
        except InvalidTag as e:
            raise ValidationError("Paysera: " + _("Nepavyko iššifruoti atsakymo (neteisingas slaptažodis?).")) from e
        return plain.decode()
