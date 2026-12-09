from logging import getLogger

import requests
from django.conf import settings
from django.core.exceptions import SuspiciousOperation
from mozilla_django_oidc.auth import (
    OIDCAuthenticationBackend as MozillaOIDCAuthenticationBackend,
)

from dora.logs import logger as core_logger
from dora.rest_auth.tokens import rotate_token

logger = getLogger(__name__)


class OIDCAuthenticationBackend(MozillaOIDCAuthenticationBackend):
    # claims d'identité attendus de ProConnect : prénom et nom d'usage
    NAME_CLAIMS = ("given_name", "usual_name")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # On stocke ces informations pendant la vérification des claims
        self.user_safir: str | None = None
        self.user_siret: str | None = None

    def get_userinfo(self, access_token, id_token, payload):
        # Surcharge de la récupération des informations utilisateur:
        # le décodage JSON du contenu JWT pose problème avec ProConnect
        # qui le retourne en format binaire (content-type: application/jwt)
        # d'où ce petit hack.
        # Inspiré de : https://github.com/numerique-gouv/people/src/backend/core/authentication/backends.py
        user_response = requests.get(
            self.OIDC_OP_USER_ENDPOINT,
            headers={"Authorization": "Bearer {0}".format(access_token)},
            verify=self.get_settings("OIDC_VERIFY_SSL", True),
            timeout=self.get_settings("OIDC_TIMEOUT", None),
            proxies=self.get_settings("OIDC_PROXY", None),
        )
        user_response.raise_for_status()

        try:
            # cas où le type du token JWT est `application/json`
            userinfo = user_response.json()
        except requests.exceptions.JSONDecodeError:
            # sinon, on présume qu'il s'agit d'un token JWT au format `application/jwt` (+...)
            # comme c'est le cas pour ProConnect.
            userinfo = self.verify_token(user_response.text)

        return self.complete_name_claims(userinfo, payload)

    def complete_name_claims(self, userinfo: dict, payload: dict | None) -> dict:
        # Seul le contenu de `/userinfo` est transmis à `create_user` / `update_user`
        # par `mozilla-django-oidc`, alors que l'`id_token` (déjà décodé et vérifié
        # en amont, cf. `OIDCAuthenticationBackend.authenticate`) est un second
        # porteur possible des mêmes claims.
        # Par précaution, on complète donc les claims d'identité manquants à partir
        # de l'`id_token` : il n'est pas établi que ProConnect les y fournisse,
        # d'où la liste des claims de chaque source dans le log ci-dessous.
        payload = payload or {}

        # relevé *avant* complétion : c'est bien ce que `/userinfo` a fourni
        # de lui-même qui est intéressant pour le diagnostic.
        userinfo_claims = sorted(userinfo)

        for claim in self.NAME_CLAIMS:
            if not userinfo.get(claim) and payload.get(claim):
                userinfo[claim] = payload[claim]

        if missing := [claim for claim in self.NAME_CLAIMS if not userinfo.get(claim)]:
            # sans ces claims, le compte DORA restera sans prénom ni nom :
            # on le trace pour pouvoir identifier les fournisseurs d'identité concernés.
            logger.warning(
                "proconnect_missing_name_claims",
                extra={
                    "pc_sub": userinfo.get("sub"),
                    "siret": userinfo.get("siret"),
                    "missing_claims": missing,
                    "userinfo_claims": userinfo_claims,
                    "id_token_claims": sorted(payload),
                },
            )

        return userinfo

    def authenticate(self, request, **kwargs):
        result = super().authenticate(request, **kwargs)
        if result and result.is_active:
            self.get_or_create_drf_token(result)
            core_logger.info(
                "Connexion utilisateur via ProConnect",
                {
                    "legal": True,
                    "userId": result.pk,
                    "isManager": result.is_manager,
                    "isAdmin": result.membership.filter(is_admin=True).exists(),
                },
            )
        # à ce point, il est encore possible d'accéder à la session
        # et d'y stocker des informations complémentaires concernant l'utilisateur
        # ici : SIRET et/ou SAFIR
        if self.request and (self.user_safir or self.user_siret):
            self.request.session["_siret_safir"] = {
                "siret": self.user_siret,
                "safir": self.user_safir,
            }
        return result

    def verify_claims(self, claims):
        # Vérification des claims pour extraire et stocker SIRET et SAFIR
        if "custom" in claims:
            self.user_safir = claims["custom"].get("structureTravail")

        self.user_siret = claims.get("siret")

        return super().verify_claims(claims)

    # Pas nécessaire de surcharger `get_or_create_user` puisque sur DORA,
    # les utilisateurs ont un e-mail unique qui leur sert de `username`.

    def create_user(self, claims):
        # on peut à la rigueur se passer de certains élements contenus dans les claims,
        # mais pas de ceux-là :
        email, sub = claims.get("email"), claims.get("sub")
        if not email:
            raise SuspiciousOperation(
                "L'adresse e-mail n'est pas incluse dans les `claims`"
            )

        if not sub:
            raise SuspiciousOperation(
                "Le sujet (`sub`) n'est pas inclus dans les `claims`"
            )

        # L'utilisateur est créé sans mot de passe (aucune connexion à l'admin),
        # et comme venant de ProConnect, on considère l'e-mail vérifié.
        # note : les prénom et nom sont laissés vides si ProConnect ne les fournit pas
        # (ils seront remplis à une connexion ultérieure, cf. `update_user`).
        # Surtout pas de valeur de remplissage ici : elle serait transmise telle quelle
        # aux consommateurs des données utilisateur (cf. `nexus_full_sync`).
        new_user = self.UserModel.objects.create_user(
            email,
            sub_pc=sub,
            first_name=claims.get("given_name") or "",
            last_name=claims.get("usual_name") or "",
            is_valid=True,
        )

        # recupération du code SAFIR :
        # même pour l'instant inutilisé, on pourra par la suite le passer au frontend
        # pour rattachement direct à une agence France Travail
        if custom := claims.get("custom"):
            code_safir = custom.get("structureTravail")  # noqa F481
            # TODO: une fois le code SAFIR récupéré, voir quoi en faire (redirection vers un rattachement)

        return new_user

    def update_user(self, user, claims):
        # L'utilisateur peut déjà étre inscrit à IC, dans ce cas on réutilise la plupart
        # des informations déjà connues
        sub = claims.get("sub")
        email = claims.get("email")

        if not sub:
            raise SuspiciousOperation(
                "Le sujet (`sub`) n'est pas inclu dans les `claims`"
            )

        if user.sub_pc and str(user.sub_pc) != sub:
            # Le sub n'est pas censé changer sauf dans certains cas où
            # l'utilisateur utilise deux fournisseurs d'identité différents.
            # Dans ce cas, on vérifie que l'adresse e-mail est la même.
            # Si l'adresse e-mail n'est pas la même, on considère l'opération comme suspecte.
            core_logger.warning(
                "sub ProConnect différent de celui enregistré",
                {
                    "legal": True,
                    "userId": str(user.pk),
                    "userEmail": user.email,
                    "pcEmail": email,
                    "userSub": str(user.sub_pc),
                    "pcSub": sub,
                },
            )
            if user.is_staff:
                # pas de reprise d'un compte d'administration sur la seule foi de l'e-mail :
                # un autre membre du staff doit vider `sub_pc` dans l'admin pour autoriser le nouveau sub
                raise SuspiciousOperation(
                    "Changement de sub ProConnect refusé pour un compte staff"
                )
            if user.email == email:
                user.sub_pc = sub
            else:
                raise SuspiciousOperation(
                    "Le sub et l'adresse e-mail fournis par ProConnect sont différents de ceux enregistrés"
                )

        if not user.sub_pc:
            # utilisateur existant, mais non-enregistré sur ProConnect
            user.sub_pc = sub
            # on considère que si l'utilisateur s'est connecté via ProConnect, son e-mail est valide
            user.is_valid = True

        if settings.ENVIRONMENT == "production":
            # On ne met pas à jour les prénom et nom en local et en recette car
            # avec le contournement de France Connect, c'est toujours « John Doe »
            if given_name := claims.get("given_name"):
                user.first_name = given_name
            if usual_name := claims.get("usual_name"):
                user.last_name = usual_name

        user.save()

        return user

    def get_or_create_drf_token(self, user):
        # Pour être temporairement compatible, on crée un token d'identification DRF lié au nouvel utilisateur.
        # note: DRF devrait être déprécié pour utiliser un autre type d'identification entre front et back.
        if not user:
            raise SuspiciousOperation(
                "Utilisateur non renseigné pour la création du token DRF"
            )

        return rotate_token(user)
