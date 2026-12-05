-- Duomenų bazės kopijoje (odoo-neutralize) Paysera slaptažodis ištrinamas.
UPDATE payment_provider
   SET paysera_sign_password = NULL;
