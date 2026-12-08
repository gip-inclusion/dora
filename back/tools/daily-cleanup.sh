#!/bin/bash
#
# Regroupe les tâches de purge quotidiennes en une seule entrée de
# `cron.json`, le scheduler Scalingo étant limité à 10 tâches.
#
# Chaque commande est lancée même si la précédente est sortie en erreur ;
# le script sort en erreur si au moins l'une d'elles l'a fait.
#
# La suppression des fichiers orphelins passe en dernier : elle parcourt
# tout le bucket, et supprime ainsi dès cette exécution les pièces jointes
# déréférencées par les commandes précédentes.
#

status=0

run() {
  echo "$1"
  shift
  python /app/manage.py "$@" || status=1
}

run "Suppression des pièces jointes des anciennes orientations fermées" delete_old_closed_orientation_attachments
run "Anonymisation des orientations" anonymize_orientations
run "Suppression des invitations expirées" delete_expired_invitations --wet-run
run "Suppression des documents orphelins dans le stockage s3" delete_orphaned_uploads --wet-run

exit $status
