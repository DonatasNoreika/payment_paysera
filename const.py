# Paysera Checkout (WebToPay) konstantos.
# Specifikacija: https://developers.paysera.com/en/checkout/integrations/integration-specification
# Oficiali PHP biblioteka: https://github.com/paysera/lib-webtopay

# Mokėjimo puslapis (ir tikriems, ir test=1 mokėjimams; test režimą įjungia parametras „test“).
PAY_URL = 'https://bank.paysera.com/pay/'

# Specifikacijos versija. 1.6 callback grąžina amount/currency (centais) ir payamount/paycurrency.
API_VERSION = '1.6'

# Paysera kalbų kodai (ISO 639-2/B) pagal Odoo kalbos pradžią.
LANG_MAPPING = {
    'lt': 'LIT',
    'en': 'ENG',
    'ru': 'RUS',
    'lv': 'LAV',
    'et': 'EST',
    'pl': 'POL',
    'de': 'GER',
}
DEFAULT_LANG = 'LIT'

# Paysera mokėjimo būsenos (callback „status“).
STATUS_NOT_EXECUTED = '0'       # mokėjimas neįvykdytas
STATUS_SUCCESS = '1'            # sėkmingas – vienintelis, reiškiantis gautus pinigus
STATUS_ACCEPTED = '2'           # užsakymas priimtas, bet dar neapmokėtas
STATUS_ADDITIONAL_INFO = '3'    # papildoma informacija apie mokėtoją, mokėjimo nepatvirtina
STATUS_NO_BANK_CONFIRM = '4'    # įvykdytas, bet banko patvirtinimas dar negautas
STATUS_REFUNDED = '5'           # grąžintas

STATUS_PENDING = (STATUS_ACCEPTED, STATUS_NO_BANK_CONFIRM)

# Kol kas palaikoma tik EUR (ecourses.lt kainos eurais).
SUPPORTED_CURRENCIES = ['EUR']

DEFAULT_PAYMENT_METHOD_CODES = {'paysera'}

# AES-256-GCM (užšifruotas callback, kai Paysera projekte įjungtas šifravimas).
GCM_IV_LENGTH = 12
GCM_TAG_LENGTH = 16
