"""Visas pirkimo kelias su ecourses_checkout: krepšelis → Paysera → callback → užsakymas
patvirtintas → pirkėjas įrašytas į kursą. Praleidžiama, jei ecourses_checkout neįdiegtas."""
from unittest.mock import patch
from urllib.parse import urlencode

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.payment_paysera.controllers.main import PayseraController
from odoo.addons.payment_paysera.tests.common import (
    PASSWORD, PROJECT_ID, callback_params, decode_request, paysera_signed,
)


@tagged('post_install', '-at_install')
class TestPayseraEcoursesFlow(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.checkout_installed = cls.env['ir.module.module']._get('ecourses_checkout').state == 'installed'
        if not cls.checkout_installed:
            return
        cls.website = cls.env.ref('website.default_website')
        cls.website.write({'account_on_checkout': 'mandatory'})
        cls.eur = cls.env.ref('base.EUR')
        cls.eur.action_unarchive()
        pricelist = cls.env['product.pricelist'].create({
            'name': 'EUR', 'currency_id': cls.eur.id, 'website_id': cls.website.id, 'selectable': True,
        })
        cls.env['product.pricelist'].search([('id', '!=', pricelist.id)]).write({'active': False})

        cls.course_product = cls.env['product.product'].create({
            'name': 'KET programa',
            'type': 'service',
            'service_tracking': 'course',
            'list_price': 30.0,
            'taxes_id': [(5, 0, 0)],
            'sale_ok': True,
            'website_published': True,
        })
        cls.channel = cls.env['slide.channel'].create({
            'name': 'KET programa',
            'enroll': 'payment',
            'product_id': cls.course_product.id,
            'is_published': True,
        })
        cls.buyer = new_test_user(cls.env, login='pirkejas', password='pirkejas-123456',
                                  groups='base.group_portal', name='Ona Onaitė',
                                  email='ona@example.com')
        cls.buyer.partner_id.country_id = cls.env.ref('base.lt')

        cls.paysera = cls.env.ref('payment_paysera.payment_provider_paysera')
        cls.env['payment.provider'].search([('id', '!=', cls.paysera.id)]).write({'state': 'disabled'})
        cls.paysera.write({
            'state': 'test',
            'is_published': True,
            'paysera_project_id': PROJECT_ID,
            'paysera_sign_password': PASSWORD,
        })
        cls.paysera.payment_method_ids.action_unarchive()

    def setUp(self):
        super().setUp()
        if not self.checkout_installed:
            self.skipTest("ecourses_checkout neįdiegtas")

    @mute_logger('odoo.addons.payment_paysera.controllers.main')
    def test_paysera_payment_opens_course(self):
        self.authenticate('pirkejas', 'pirkejas-123456')
        self.make_jsonrpc_request('/shop/cart/update_json',
                                  {'product_id': self.course_product.id, 'add_qty': 1})
        order = self.env['sale.order'].search(
            [('partner_id', '=', self.buyer.partner_id.id), ('state', '=', 'draft')], limit=1)
        self.assertTrue(order)
        self.assertEqual(order.amount_total, 30.0)

        # Paysera rodoma apmokėjimo puslapyje.
        page = self.url_open('/shop/payment')
        self.assertEqual(page.status_code, 200)
        self.assertIn('data-provider-code="paysera"', page.text)

        # Pirkėjas spaudžia „Apmokėti“: Odoo sukuria mokėjimą ir nukreipimo į Paysera formą.
        result = self.make_jsonrpc_request(f'/shop/payment/transaction/{order.id}', {
            'access_token': order._portal_ensure_token(),
            'provider_id': self.paysera.id,
            'payment_method_id': self.paysera.payment_method_ids[0].id,
            'token_id': None,
            'amount': order.amount_total,
            'flow': 'redirect',
            'tokenization_requested': False,
            'landing_route': '/shop/payment/validate',
            'is_validation': False,
        })
        self.assertIn('bank.paysera.com/pay/', result['redirect_form_html'])
        tx = order.transaction_ids
        self.assertEqual(tx.provider_id, self.paysera)
        data = result['redirect_form_html'].split('name="data" value="')[1].split('"')[0]
        params = decode_request(data)
        self.assertEqual(params['orderid'], tx.reference)
        self.assertEqual(params['amount'], '3000')
        self.assertEqual(params['currency'], 'EUR')
        self.assertEqual(params['lang'], 'LIT')

        cron = self.env.ref('payment.cron_post_process_payment_tx')
        triggers_before = self.env['ir.cron.trigger'].search_count([('cron_id', '=', cron.id)])

        # Paysera serveris praneša apie sėkmingą mokėjimą (pirkėjas galėjo jau uždaryti naršyklę).
        self.logout()
        response = self.url_open(
            PayseraController._callback_url + '?'
            + urlencode(paysera_signed(callback_params(tx.reference, 3000)))
        )
        self.assertEqual(response.text, 'OK')
        self.assertEqual(tx.state, 'done')
        self.assertGreater(
            self.env['ir.cron.trigger'].search_count([('cron_id', '=', cron.id)]), triggers_before,
            "ecourses_checkout turi suplanuoti užsakymo patvirtinimą po ~1 min.",
        )

        # Tai, ką padaro cron „Payment: Post-process transactions“ (arba /payment/status puslapis).
        Tx = type(self.env['payment.transaction'])
        with patch.object(Tx, '_create_payment', lambda self, **kw: self.env['account.payment']):
            tx._post_process()

        self.assertEqual(order.state, 'sale', "Užsakymas turi būti patvirtintas")
        self.assertIn(self.buyer.partner_id, self.channel.partner_ids, "Kursas turi atsiverti")
