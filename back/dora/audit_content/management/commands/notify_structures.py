"""
Signalement des anomalies de l'audit des contenus aux structures :
    - lit les anomalies en attente, enregistrées par la commande `audit` ;
    - laisse de côté celles qui ne sont peut-être plus à jour, et celles des
      structures sans administrateur joignable ;
    - avec `--wet-run`, envoie un e-mail par structure et par contrôle à tous
      les administrateurs joignables de la structure, puis note les anomalies
      comme signalées.

Dry-run par défaut : aucun e-mail, aucune écriture.

Cette commande n'interroge aucun contrôle sur le fond et n'appelle aucun service
externe : une anomalie laissée de côté reste en attente, et le prochain
`audit --wet-run` la confirme ou la supprime.
"""

from collections import Counter

from django.conf import settings
from django.core.management import CommandError

from dora.audit_content import anomalies as store
from dora.audit_content import checks, emails, selection
from dora.core.commands import BaseCommand
from dora.structures.models import Structure

# Raisons de laisser une anomalie de côté, dans l'ordre où elles sont examinées.
UPDATED = "service modifié depuis la détection"
HIDDEN = "service qui n'est plus visible publiquement"
NO_ADMIN = "structure sans administrateur joignable"


class Command(BaseCommand):
    help = "Signale aux structures les anomalies de l'audit des contenus"

    def add_arguments(self, parser):
        parser.add_argument(
            "--wet-run",
            action="store_true",
            help="Par défaut, les e-mails sont seulement décomptés. Ce paramètre les envoie et note les anomalies comme signalées.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            help="Nombre maximal d'e-mails envoyés, un par structure et par contrôle (défaut : pas de limite)",
        )
        parser.add_argument(
            "--to",
            metavar="EMAIL",
            help="Avec --wet-run : envoie tous les e-mails à cette adresse, sans rien noter comme signalé. Exige --limit ou --structure.",
        )
        parser.add_argument(
            "--structure",
            metavar="SLUG",
            help="Slug d'une seule structure à notifier, pour tester.",
        )

    def handle(self, *args, **options):
        wet_run = options["wet_run"]
        to = options["to"]
        limit = options["limit"]

        if to and not wet_run:
            raise CommandError("--to ne s'utilise qu'avec --wet-run")
        if to and limit is None and not options["structure"]:
            # Un envoi de test ne doit pas déverser un e-mail par structure dans
            # une seule boîte.
            raise CommandError("--to exige --limit ou --structure")
        if wet_run and not to and settings.ENVIRONMENT != "production":
            # Hors production, `send_mail` ne fait que préfixer le sujet : de
            # vrais administrateurs pourraient recevoir l'e-mail.
            raise CommandError(
                f"Hors production (ici : {settings.ENVIRONMENT}), --wet-run exige --to"
            )

        structure = None
        if options["structure"]:
            structure = Structure.objects.filter(slug=options["structure"]).first()
            if structure is None:
                raise CommandError(
                    f"Aucune structure avec le slug « {options['structure']} »"
                )

        if wet_run:
            self.logger.info("PRODUCTION RUN")
        else:
            self.logger.info("DRY-RUN")
            self.logger.info(
                " - aucun e-mail envoyé, aucune anomalie notée comme signalée"
            )
        if to:
            self.logger.info(
                " - tous les e-mails vont à %s, aucune anomalie notée comme signalée",
                to,
            )

        # 1. anomalies en attente, par contrôle puis par structure : chaque
        # contrôle a son propre e-mail
        left_out = Counter()
        notifications = []
        for check in checks.CHECKS:
            groups = store.pending_by_structure(check.name, structure=structure)

            # 2. anomalies qui ne sont peut-être plus à jour : laissées de côté
            exposed = selection.exposed_service_ids(
                anomaly.service_id for group in groups for anomaly in group.anomalies
            )
            for group in groups:
                recipients = selection.reachable_admins(group.structure)
                sendable = []
                for anomaly in group.anomalies:
                    service = anomaly.service
                    if (
                        service.modification_date
                        and service.modification_date > anomaly.last_seen_at
                    ):
                        left_out[UPDATED] += 1
                    elif service.id not in exposed:
                        left_out[HIDDEN] += 1
                    elif not recipients:
                        left_out[NO_ADMIN] += 1
                    else:
                        sendable.append(anomaly)
                if sendable:
                    notifications.append((check, group.structure, sendable, recipients))

        # Pour un contrôle, les structures sont déjà rangées par anomalie en
        # attente la plus ancienne.
        if limit is not None:
            notifications = notifications[:limit]

        # 3. résumé
        self.logger.info(" > e-mails à envoyer : %d", len(notifications))
        self.logger.info(
            " > destinataires : %d",
            sum(len(recipients) for *_, recipients in notifications),
        )
        per_check = Counter(
            check.name for check, _, anomalies, _ in notifications for _ in anomalies
        )
        for check in checks.CHECKS:
            self.logger.info(
                " > anomalies du contrôle « %s » : %d",
                check.name,
                per_check[check.name],
            )
        for reason in (UPDATED, HIDDEN, NO_ADMIN):
            self.logger.info(
                " > anomalies laissées de côté, %s : %d", reason, left_out[reason]
            )

        if not wet_run:
            return

        # 4. envoi, un e-mail après l'autre
        sent = errors = 0
        for check, structure, anomalies, recipients in notifications:
            try:
                emails.send_anomalies_notification(
                    check,
                    structure,
                    anomalies,
                    [to] if to else [admin.email for admin in recipients],
                )
            except Exception:
                # les anomalies restent en attente : le prochain lancement réessaiera
                self.logger.exception(
                    "Échec de l'envoi à la structure %s", structure.slug
                )
                errors += 1
                continue
            sent += 1
            if not to:
                # par identifiant : aucune adresse n'est copiée sur l'anomalie
                store.mark_reported(
                    anomalies, recipient_ids=[admin.pk for admin in recipients]
                )

        self.logger.info(" > e-mails envoyés : %d", sent)
        self.logger.info(" > envois en erreur : %d", errors)
