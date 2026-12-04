from django.conf import settings
from rest_framework.authtoken.models import Token


def _is_technical_account(user) -> bool:
    # Le jeton des comptes techniques (data·inclusion, les Emplois) sert à leurs
    # intégrations : une connexion ou une déconnexion ne doit pas le changer.
    return user.email in (settings.DATA_INCLUSION_EMAIL, settings.EMPLOIS_EMAIL)


def rotate_token(user) -> Token:
    if _is_technical_account(user):
        token, _ = Token.objects.get_or_create(user=user)
        return token
    # Nouveau jeton à chaque connexion : un jeton copié auparavant ne sert plus
    Token.objects.filter(user=user).delete()
    return Token.objects.create(user=user)


def revoke_token(user) -> None:
    if not _is_technical_account(user):
        Token.objects.filter(user=user).delete()
