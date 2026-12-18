"""
Audit des contenus des services :
    - retient les structures les plus actives et leurs services visibles
      publiquement ;
    - lance chaque contrôle sur ces services ;
    - avec `--wet-run`, enregistre les anomalies relevées.

Dry-run par défaut : aucun appel externe, aucune écriture.

Les anomalies enregistrées sont ensuite signalées aux structures par la commande
`notify_structures`. Cette commande-ci n'envoie aucun e-mail.
"""

from django.core.management import CommandError
from django.utils import timezone

from dora.audit_content import anomalies as store
from dora.audit_content import checks, selection
from dora.core.commands import BaseCommand


class Command(BaseCommand):
    help = "Audite les contenus des services des structures les plus actives"

    def add_arguments(self, parser):
        parser.add_argument(
            "--wet-run",
            action="store_true",
            help="Par défaut, les contrôles décrivent seulement ce qu'ils feraient. Ce paramètre les lance réellement et enregistre les anomalies.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=selection.DEFAULT_LIMIT,
            help="Nombre de structures retenues",
        )
        parser.add_argument(
            "--structure",
            metavar="SLUG",
            help="Slug d'une seule structure à auditer, pour tester. Le classement et la limite sont ignorés.",
        )

    def handle(self, *args, **options):
        wet_run = options["wet_run"]
        # Les anomalies sont datées du début de l'audit, avant la lecture des
        # services : un contrôle peut durer des heures, et un service modifié
        # entre-temps ne doit pas passer pour à jour auprès de `notify_structures`.
        started_at = timezone.now()

        try:
            selected = selection.select(
                limit=options["limit"],
                structure_slug=options["structure"],
            )
        except selection.SelectionError as error:
            raise CommandError(str(error)) from error

        if wet_run:
            self.logger.info("PRODUCTION RUN")
        else:
            self.logger.info("DRY-RUN")
            self.logger.info(" - aucun appel externe, aucune anomalie enregistrée")

        self.logger.info(" > structures retenues : %d", len(selected.structures))
        self.logger.info(
            " > services visibles publiquement : %d", len(selected.services)
        )

        for check in checks.CHECKS:
            self.logger.info("> contrôle « %s » :", check.name)
            result = check.run(selected.services, wet_run=wet_run)

            for line in result.summary:
                self.logger.info(" > %s", line)
            self.logger.info(" > anomalies relevées : %d", len(result.anomalies))

            if wet_run:
                outcome = store.refresh(check.name, result, now=started_at)
                self.logger.info(
                    " > anomalies créées : %d, confirmées : %d, supprimées : %d",
                    outcome.created,
                    outcome.confirmed,
                    outcome.deleted,
                )

            pending, structures = store.pending_summary(check.name)
            self.logger.info(
                " > anomalies en attente : %d, structures concernées : %d",
                pending,
                structures,
            )
