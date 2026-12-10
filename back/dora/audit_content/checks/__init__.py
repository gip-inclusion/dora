"""Les contrôles de l'audit des contenus.

Un contrôle est un objet quelconque qui offre ce que décrit `checks/base.py` :
ni classe de base, ni enregistrement. En ajouter un, c'est l'écrire et
l'ajouter à `CHECKS`.
"""

from .thematiques import ThematiquesCheck

# Dans l'ordre où `audit` les lance.
CHECKS = [ThematiquesCheck()]


def find(name: str):
    """Le contrôle de ce nom, ou `None` s'il n'existe pas (ou plus)."""
    return next((check for check in CHECKS if check.name == name), None)
