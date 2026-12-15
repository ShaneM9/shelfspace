import keyring


def credentials(fields, provider, form=None, remove=False):
    values = {}
    for field in fields:
        account = f"{provider}.{field}"
        if remove:
            if keyring.get_password("Shelfspace", account):
                keyring.delete_password("Shelfspace", account)
        elif form is not None and form.get(field):
            keyring.set_password("Shelfspace", account, form[field].strip())
        else:
            values[field] = keyring.get_password("Shelfspace", account)
    return values


ERRORS = (keyring.errors.KeyringError, RuntimeError, OSError)
