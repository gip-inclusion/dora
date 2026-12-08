from urllib.parse import parse_qs, urlparse

import pytest
import sesame.utils
from django.core.cache import cache
from django.urls import reverse
from rest_framework.authtoken.models import Token

from dora.core.test_utils import make_user
from dora.oidc.backends import OIDCAuthenticationBackend


def user_info(api_client, token):
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return api_client.get(reverse("user-info"))


def magic_link_login(client, user):
    response = client.get(
        reverse(
            "authenticate_with_link", kwargs={"sesame": sesame.utils.get_token(user)}
        ),
        {"state": "un-state"},
    )
    code = parse_qs(urlparse(response.url).query)["code"][0]
    return cache.get(f"auth_code:{code}")["token"]


def test_magic_link_login_rotates_token(client, api_client):
    user = make_user()
    previous = Token.objects.create(user=user)

    token_key = magic_link_login(client, user)

    assert token_key != previous.key
    assert Token.objects.get(user=user).key == token_key
    assert user_info(api_client, previous).status_code == 401


def test_oidc_login_rotates_token(api_client):
    user = make_user()
    previous = Token.objects.create(user=user)

    token = OIDCAuthenticationBackend().get_or_create_drf_token(user)

    assert token.key != previous.key
    assert Token.objects.get(user=user) == token
    assert user_info(api_client, previous).status_code == 401


def test_logout_revokes_token(api_client):
    user = make_user()
    token = Token.objects.create(user=user)
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    response = api_client.post(reverse("logout"))

    assert response.status_code == 204
    assert not Token.objects.filter(user=user).exists()
    assert user_info(api_client, token).status_code == 401


def test_logout_requires_authentication(api_client):
    assert api_client.post(reverse("logout")).status_code == 401


def test_oidc_logout_revokes_token(client, api_client, settings):
    # `FRONTEND_URL` n'est pas défini en CI
    settings.LOGOUT_REDIRECT_URL = "https://dora.example.com"
    user = make_user()
    token = Token.objects.create(user=user)
    client.force_login(user)

    assert client.post(reverse("oidc_logout")).status_code == 302
    assert not Token.objects.filter(user=user).exists()
    assert user_info(api_client, token).status_code == 401


@pytest.fixture(params=["DATA_INCLUSION_EMAIL", "EMPLOIS_EMAIL"])
def technical_user(request, settings):
    setattr(settings, request.param, "compte-technique@example.com")
    return make_user(email="compte-technique@example.com")


def test_magic_link_login_keeps_technical_account_token(client, technical_user):
    token = Token.objects.create(user=technical_user)

    assert magic_link_login(client, technical_user) == token.key


def test_oidc_login_keeps_technical_account_token(technical_user):
    token = Token.objects.create(user=technical_user)

    assert OIDCAuthenticationBackend().get_or_create_drf_token(technical_user) == token


def test_logout_keeps_technical_account_token(api_client, technical_user):
    token = Token.objects.create(user=technical_user)
    api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

    assert api_client.post(reverse("logout")).status_code == 204
    assert user_info(api_client, token).status_code == 200


def test_oidc_logout_keeps_technical_account_token(client, technical_user, settings):
    settings.LOGOUT_REDIRECT_URL = "https://dora.example.com"
    token = Token.objects.create(user=technical_user)
    client.force_login(technical_user)

    assert client.post(reverse("oidc_logout")).status_code == 302
    assert Token.objects.filter(key=token.key).exists()
