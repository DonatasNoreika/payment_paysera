import base64
import hashlib
import os
from urllib.parse import parse_qsl, urlencode

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROJECT_ID = '123456'
PASSWORD = '0123456789abcdef0123456789abcdef'  # 32 simboliai, kaip Paysera projekto slaptažodis


def b64safe(raw):
    return base64.b64encode(raw).decode().translate(str.maketrans('+/', '-_'))


def paysera_signed(params, password=PASSWORD):
    """Imituoja Paysera atsakymą: data + ss1 (+ netikras ss2, kurio modulis netikrina)."""
    data = b64safe(urlencode(params).encode())
    return {
        'data': data,
        'ss1': hashlib.md5((data + password).encode()).hexdigest(),
        'ss2': b64safe(b'not-checked'),
    }


def paysera_encrypted(params, password=PASSWORD):
    """Imituoja užšifruotą Paysera atsakymą (AES-256-GCM, iv(12) + ciphertext + tag(16))."""
    iv = os.urandom(12)
    ct = AESGCM(password.encode()[:32].ljust(32, b'\0')).encrypt(iv, urlencode(params).encode(), None)
    return {'data': b64safe(iv + ct)}


def decode_request(data):
    return dict(parse_qsl(base64.b64decode(data.translate(str.maketrans('-_', '+/'))).decode()))


def callback_params(reference, amount_cents, **overrides):
    params = {
        'projectid': PROJECT_ID,
        'orderid': reference,
        'lang': 'LIT',
        'amount': str(amount_cents),
        'currency': 'EUR',
        'payment': 'hanzalt',
        'country': 'LT',
        'paytext': 'Užsakymas %s' % reference,
        'status': '1',
        'requestid': '987654321',
        'payamount': str(amount_cents),
        'paycurrency': 'EUR',
        'test': '1',
        'type': 'macro',
        'version': '1.6',
    }
    params.update(overrides)
    return params
