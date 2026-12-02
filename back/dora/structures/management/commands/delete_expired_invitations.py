from itoutils.django.commands import AtomicHandleMixin, dry_runnable

from dora.core.commands import BaseCommand
from dora.notifications.tasks.invitations import InvitedUsersTask
from dora.structures.models import INVITATION_MAX_AGE, StructurePutativeMember


class Command(AtomicHandleMixin, BaseCommand):
    help = "Supprime les invitations à rejoindre une structure qui ont expiré"
    ATOMIC_HANDLE = True

    def add_arguments(self, parser):
        parser.add_argument(
            "--wet-run",
            action="store_true",
            help="Exécute réellement les suppressions (sans ce flag, rollback automatique).",
        )

    @dry_runnable
    def handle(self, *args, **options):
        # Les invitations encore suivies par `InvitedUsersTask` sont laissées à
        # cette tâche, qui supprime aussi le compte invité jamais validé.
        _, deleted = (
            StructurePutativeMember.objects.expired_invitations()
            .exclude(pk__in=InvitedUsersTask.candidates())
            .delete()
        )
        self.logger.info(
            "%s invitation(s) de plus de %s jours supprimée(s).",
            deleted.get(StructurePutativeMember._meta.label, 0),
            INVITATION_MAX_AGE.days,
        )
