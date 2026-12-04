import uuid

from django.core.cache import cache


def generate_auth_code(token_key: str, state: str):
    # Le `state` lie le code au navigateur qui a commencé la connexion :
    # le front le garde en cookie et doit le présenter à l'échange.
    code = uuid.uuid4().hex
    cache.set(f"auth_code:{code}", {"token": token_key, "state": state}, timeout=60)
    return code
