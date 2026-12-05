{
    'name': 'Mokėjimo tiekėjas: Paysera',
    'version': '18.0.1.0.0',
    'category': 'Accounting/Payment Providers',
    'sequence': 350,
    'summary': 'Paysera Checkout (WebToPay) mokėjimai: bankų nuorodos, kortelės. Nukreipimas su parašu, callback, test režimas.',
    'description': " ",  # Ne tuščias, kad Odoo neįkeltų README kaip aprašymo.
    'author': 'ecourses.lt',
    'license': 'LGPL-3',
    'depends': ['payment'],
    'data': [
        'views/payment_paysera_templates.xml',
        'views/payment_provider_views.xml',

        'data/payment_method_data.xml',
        'data/payment_provider_data.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': False,
}
