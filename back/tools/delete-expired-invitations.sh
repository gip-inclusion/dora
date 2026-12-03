#!/bin/bash

echo "Suppression des invitations expirées"
python /app/manage.py delete_expired_invitations --wet-run
