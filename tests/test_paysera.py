import hashlib
from urllib.parse import parse_qs, urlparse

from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.common import PaymentCommon
from odoo.addons.payment.tests.http_common import PaymentHttpCommon
from odoo.addons.payment_paysera import const
from odoo.addons.payment_paysera.controllers.main import PayseraController
from odoo.addons.payment_paysera.tests.common import (
    PASSWORD, PROJECT_ID, callback_params, decode_request, paysera_encrypted, paysera_signed,
)


@tagged('post_install', '-at_install')
class TestPaysera(PaymentHttpCommon, PaymentCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paysera = cls._prepare_provider('paysera', update_values={
            'paysera_project_id': PROJECT_ID,
            'paysera_sign_password': PASSWORD,
        })
        cls.provider = cls.paysera
        cls.currency = cls.currency_euro
        cls.payment_method_id = cls.env.ref('payment_paysera.payment_method_paysera').id
        cls.amount = 30.0
        cls.lithuania = cls.env.ref('base.lt')

    # ------------------------------------------------------------ helpers

    def _callback(self, payload, method='get'):
        url = self._build_url(PayseraController._callback_url)
        if method == 'get':
            return self._make_http_get_request(url, params=payload)
        return self._make_http_post_request(url, data=payload)

    # ------------------------------------------------------------ nustatymai

    def test_provider_setup(self):
        self.assertEqual(self.paysera.state, 'test')
        self.assertEqual(self.paysera._get_supported_currencies().mapped('name'), ['EUR'])
        self.assertEqual(self.paysera.redirect_form_view_id,
                         self.env.ref('payment_paysera.redirect_form'))
        self.assertIn('paysera', self.paysera.payment_method_ids.mapped('code'))

    def test_only_eur(self):
        """Paysera siūloma tik EUR mokėjimams."""
        compatible = self.env['payment.provider'].sudo()._get_compatible_providers(
            self.company.id, self.partner.id, 10.0, currency_id=self.currency_usd.id)
        self.assertNotIn(self.paysera, compatible)
        compatible = self.env['payment.provider'].sudo()._get_compatible_providers(
            self.company.id, self.partner.id, 10.0, currency_id=self.currency_euro.id)
        self.assertIn(self.paysera, compatible)

    # ------------------------------------------------------------ nukreipimas

    def test_redirect_form(self):
        self.partner.write({'lang': 'en_US', 'country_id': self.lithuania.id})
        tx = self._create_transaction('redirect', reference='S00042', amount=30.5)
        with mute_logger('odoo.addons.payment.models.payment_transaction'):
            processing_values = tx._get_processing_values()
        form = self._extract_values_from_html_form(processing_values['redirect_form_html'])

        self.assertEqual(form['action'], const.PAY_URL)
        self.assertEqual(form['method'], 'get')
        self.assertEqual(set(form['inputs']), {'data', 'sign'})
        data, sign = form['inputs']['data'], form['inputs']['sign']
        self.assertEqual(sign, hashlib.md5((data + PASSWORD).encode()).hexdigest())
        self.assertNotIn('+', data)
        self.assertNotIn('/', data)

        params = decode_request(data)
        self.assertEqual(params['projectid'], PROJECT_ID)
        self.assertEqual(params['version'], '1.6')
        self.assertEqual(params['orderid'], 'S00042')
        self.assertEqual(params['amount'], '3050')
        self.assertEqual(params['currency'], 'EUR')
        self.assertEqual(params['lang'], 'LIT')  # numatyta LIT, net jei pirkėjo kalba anglų
        self.assertEqual(params['test'], '1')
        self.assertEqual(params['country'], 'LT')
        self.assertEqual(params['p_email'], self.partner.email)
        self.assertTrue(params['callbackurl'].endswith('/payment/paysera/callback'))
        for key, route in (('accepturl', '/payment/paysera/accept'), ('cancelurl', '/payment/paysera/cancel')):
            url = urlparse(params[key])
            self.assertEqual(url.path, route)
            query = parse_qs(url.query)
            self.assertEqual(query['reference'], ['S00042'])
            self.assertEqual(query['access_token'][0], self._generate_test_access_token('S00042'))

    def test_redirect_live_mode_and_auto_lang(self):
        self.paysera.write({'state': 'enabled', 'paysera_lang': 'auto'})
        self.partner.lang = 'en_US'
        tx = self._create_transaction('redirect')
        params = decode_request(tx._get_specific_rendering_values({})['data'])
        self.assertEqual(params['test'], '0')
        self.assertEqual(params['lang'], 'ENG')

    # ------------------------------------------------------------ callback

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_callback_success(self):
        tx = self._create_transaction('redirect')
        response = self._callback(paysera_signed(callback_params(tx.reference, 3000)))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, 'OK')
        self.assertEqual(tx.state, 'done')
        self.assertEqual(tx.provider_reference, '987654321')
        # Pakartotinis pranešimas (Paysera kartoja) nieko nesugadina.
        response = self._callback(paysera_signed(callback_params(tx.reference, 3000)), method='post')
        self.assertEqual(response.text, 'OK')
        self.assertEqual(tx.state, 'done')

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_callback_encrypted(self):
        tx = self._create_transaction('redirect')
        response = self._callback(paysera_encrypted(callback_params(tx.reference, 3000)))
        self.assertEqual(response.text, 'OK')
        self.assertEqual(tx.state, 'done')

    @mute_logger('odoo.addons.payment_paysera.controllers.main',
                 'odoo.addons.payment_paysera.models.payment_provider')
    def test_callback_bad_signature(self):
        tx = self._create_transaction('redirect')
        payload = paysera_signed(callback_params(tx.reference, 3000))
        payload['ss1'] = '0' * 32
        response = self._callback(payload)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(tx.state, 'draft')

        # Pasirašyta kitu slaptažodžiu.
        response = self._callback(paysera_signed(callback_params(tx.reference, 3000), password='kitas'))
        self.assertEqual(response.status_code, 403)
        # Užšifruota kitu slaptažodžiu.
        response = self._callback(paysera_encrypted(callback_params(tx.reference, 3000), password='x' * 32))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(tx.state, 'draft')

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_callback_tampered_data(self):
        """Pakeisti duomenys su senu parašu atmetami."""
        tx = self._create_transaction('redirect')
        good = paysera_signed(callback_params(tx.reference, 1))
        tampered = paysera_signed(callback_params(tx.reference, 3000))
        tampered['ss1'] = good['ss1']
        self.assertEqual(self._callback(tampered).status_code, 403)
        self.assertEqual(tx.state, 'draft')

    @mute_logger('odoo.addons.payment_paysera.controllers.main',
                 'odoo.addons.payment_paysera.models.payment_provider')
    def test_callback_other_project(self):
        tx = self._create_transaction('redirect')
        response = self._callback(paysera_signed(callback_params(tx.reference, 3000, projectid='999')))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(tx.state, 'draft')

    @mute_logger('odoo.addons.payment_paysera.controllers.main',
                 'odoo.addons.payment_paysera.models.payment_transaction')
    def test_callback_wrong_amount(self):
        tx = self._create_transaction('redirect')
        response = self._callback(paysera_signed(callback_params(tx.reference, 100)))
        self.assertEqual(response.text, 'OK')
        self.assertEqual(tx.state, 'error')

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_callback_unknown_order(self):
        self._create_transaction('redirect')
        response = self._callback(paysera_signed(callback_params('NERA-TOKIO', 3000)))
        self.assertEqual(response.status_code, 400)

    @mute_logger('odoo.addons.payment_paysera.controllers.main',
                 'odoo.addons.payment_paysera.models.payment_transaction')
    def test_callback_test_payment_rejected_in_live_mode(self):
        """Gyvame režime test=1 (pinigų negauta) mokėjimas neatveria užsakymo."""
        self.paysera.state = 'enabled'
        tx = self._create_transaction('redirect')
        response = self._callback(paysera_signed(callback_params(tx.reference, 3000, test='1')))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(tx.state, 'draft')
        response = self._callback(paysera_signed(callback_params(tx.reference, 3000, test='0')))
        self.assertEqual(response.text, 'OK')
        self.assertEqual(tx.state, 'done')

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_callback_statuses(self):
        tx = self._create_transaction('redirect')
        self._callback(paysera_signed(callback_params(tx.reference, 3000, status='2')))
        self.assertEqual(tx.state, 'pending')
        self._callback(paysera_signed(callback_params(tx.reference, 3000, status='3')))
        self.assertEqual(tx.state, 'pending')
        self._callback(paysera_signed(callback_params(tx.reference, 3000, status='1')))
        self.assertEqual(tx.state, 'done')
        # Vėlesnis „neįvykdytas“ jau apmokėto neatšaukia.
        self._callback(paysera_signed(callback_params(tx.reference, 3000, status='0')))
        self.assertEqual(tx.state, 'done')

        self.reference = 'Test Transaction 2'
        tx2 = self._create_transaction('redirect')
        self._callback(paysera_signed(callback_params(tx2.reference, 3000, status='0')))
        self.assertEqual(tx2.state, 'cancel')

    # ------------------------------------------------------------ accepturl / cancelurl

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_accept_with_data(self):
        tx = self._create_transaction('redirect')
        url = self._build_url(PayseraController._accept_url)
        params = dict(paysera_signed(callback_params(tx.reference, 3000)),
                      reference=tx.reference,
                      access_token=self._generate_test_access_token(tx.reference))
        response = self.opener.get(url, params=params, allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers['Location'].endswith('/payment/status'))
        self.assertEqual(tx.state, 'done')

    def test_accept_without_data_sets_pending(self):
        tx = self._create_transaction('redirect')
        url = self._build_url(PayseraController._accept_url)
        response = self.opener.get(url, params={
            'reference': tx.reference,
            'access_token': self._generate_test_access_token(tx.reference),
        }, allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(tx.state, 'pending')

    def test_cancel(self):
        tx = self._create_transaction('redirect')
        url = self._build_url(PayseraController._cancel_url)
        # Be teisingo žetono – nieko nedaroma.
        self.opener.get(url, params={'reference': tx.reference, 'access_token': 'blogas'},
                        allow_redirects=False)
        self.assertEqual(tx.state, 'draft')
        response = self.opener.get(url, params={
            'reference': tx.reference,
            'access_token': self._generate_test_access_token(tx.reference),
        }, allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(tx.state, 'cancel')

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_cancel_does_not_undo_paid(self):
        tx = self._create_transaction('redirect')
        self._callback(paysera_signed(callback_params(tx.reference, 3000)))
        self.opener.get(self._build_url(PayseraController._cancel_url), params={
            'reference': tx.reference,
            'access_token': self._generate_test_access_token(tx.reference),
        }, allow_redirects=False)
        self.assertEqual(tx.state, 'done')
