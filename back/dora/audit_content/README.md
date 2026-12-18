# Audit des contenus

Repère des anomalies dans les fiches de service, puis demande leur avis aux
structures concernées, par e-mail.

Un seul contrôle existe aujourd'hui, `thematiques` : il signale les thématiques
qu'un service porte alors que sa description n'en parle pas. Un modèle
d'Anthropic lit le nom et la description du service, jamais ses thématiques.

## Pourquoi

Des services sont rangés sous des thématiques que leur description ne justifie
pas. Ils remontent alors dans des recherches où ils n'ont pas leur place : les
accompagnateurs perdent du temps et se fient moins aux résultats.

Seule la structure sait ce que son service propose. L'audit ne corrige donc
rien : il repère les thématiques douteuses et demande son avis à la structure.

## Où en est-on

La mise en service se fait par étapes :

1. un premier petit lot de structures, pour valider la démarche ;
2. le stock, par paliers ;
3. à terme, un passage chaque semaine sur les services modifiés la semaine
   précédente (voir « Suites prévues »).

Le premier lot est jugé sur trois signaux, sans seuil chiffré pour l'instant
puisque c'est lui qui dira ce qu'est un taux normal :

- les structures répondent ;
- leurs réponses confirment les détections (« Elle ne correspond pas ») ;
- aucun retour négatif des structures.

## Ce qui n'est pas couvert

- **Les thématiques manquantes.** Seules les thématiques en trop sont
  signalées ; le contrôle n'en suggère aucune.
- **La correction du service.** Une réponse est seulement enregistrée sur
  l'anomalie. Après un « Elle ne correspond pas », la page de revue annonce à
  la structure que l'équipe DORA en tiendra compte prochainement : c'est un
  engagement de l'équipe, que rien n'automatise. Comment elle le tient (à la
  main, ou par un retrait automatique) reste à décider après le premier lot.
- **Les services à une seule thématique** (près de la moitié des services) :
  on ne peut pas retirer leur unique thématique sans en proposer une autre, ce
  que le contrôle ne sait pas faire avec assez de confiance.
- **Les services issus d'un modèle** : leur texte vient du modèle, pas de la
  structure.
- **Les membres qui ne sont pas administrateurs** : seuls les administrateurs
  de la structure, au compte actif et validé, reçoivent l'e-mail.
- **La planification et les relances** : les commandes se lancent à la main, et
  une anomalie n'est signalée qu'une fois.

Non examiné : le cas des agences France Travail, auditées et notifiées comme
les autres structures.

## Déroulement

Deux commandes, à lancer à la main et dans cet ordre. Toutes deux sont des
_dry-runs_ par défaut : sans `--wet-run`, rien n'est appelé, envoyé ni
enregistré.

```bash
# 1. Relever les anomalies
./manage.py audit            # décrit ce qui serait fait
./manage.py audit --wet-run  # lance les contrôles et enregistre les anomalies

# 2. Relire les anomalies dans l'admin Django, écarter les détections erronées

# 3. Signaler les anomalies aux structures
./manage.py notify_structures                         # décompte les e-mails
./manage.py notify_structures --wet-run --to moi@example.org --limit 5  # envoi de test
./manage.py notify_structures --wet-run --limit 20    # envoi réel, par paliers
```

Dans l'e-mail, un lien par anomalie (« Donner mon avis ») mène à une page du
front (`/audit-content/[id]`) où un membre de la structure répond (« Elle ne
correspond pas », « Elle correspond bien »). La réponse est seulement
enregistrée sur l'anomalie : le service n'est jamais modifié.

## `audit`

Retient les structures les plus actives, lance chaque contrôle sur leurs
services visibles publiquement et, avec `--wet-run`, enregistre les anomalies.
Elle n'envoie aucun e-mail.

Le contrôle `thematiques` appelle l'API Anthropic et a besoin de la variable
d'environnement `ANTHROPIC_API_KEY` : dans `envs/secrets.env` en local, dans les
variables de l'application sur Scalingo. Le SDK `anthropic` la lit lui-même, il
n'y a pas de réglage Django. Sans elle, la commande échoue à la première requête
(« Could not resolve authentication method »), avant toute écriture ; elle n'est
pas nécessaire quand tous les textes ont déjà été extraits.

Chaque contrôle applique ensuite ses propres règles : `thematiques` analyse tous
les textes, mais ne relève aucune anomalie sur les services issus d'un modèle ni
sur ceux qui ne portent qu'une thématique.

- `--limit N` : nombre de structures retenues (défaut : 1000), les plus
  récemment actives d'abord ;
- `--structure SLUG` : une seule structure, pour tester.

Le modèle utilisé par `thematiques` est la constante `MODEL` de
`checks/thematiques/__init__.py`. En changer fait extraire à nouveau tous les
textes au prochain audit.

## `notify_structures`

Envoie un e-mail par structure et par contrôle, adressé à tous les
administrateurs de la structure au compte actif et validé, avec ses anomalies
en attente. Elle n'appelle aucun service externe.

- Une anomalie signalée ou résolue n'est jamais signalée à nouveau.
- Sont laissées de côté les anomalies dont le service a été modifié depuis la
  détection ou n'est plus visible publiquement : relancer `audit --wet-run` les
  confirme ou les supprime.
- Une structure sans administrateur joignable est auditée, mais ne reçoit rien.
- Hors production, `--wet-run` exige `--to`.

Options :

- `--limit N` : nombre maximal d'e-mails envoyés, un par structure et par
  contrôle (défaut : pas de limite), les anomalies les plus anciennes d'abord ;
  le lancement suivant atteint les structures suivantes ;
- `--to EMAIL` : avec `--wet-run`, envoie tous les e-mails à cette adresse, sans
  rien noter comme signalé ; exige `--limit` ou `--structure`, pour ne pas
  recevoir un e-mail par structure ;
- `--structure SLUG` : une seule structure, pour tester.

## Ajouter un contrôle

Écrire un objet qui offre ce que décrit `checks/base.py` (aucune classe de base
à hériter), avec son propre gabarit d'e-mail, et l'ajouter à la liste `CHECKS`
de `checks/__init__.py`, comme `checks/thematiques/`. `audit` lance tous les
contrôles de la liste, et `notify_structures` envoie un e-mail par structure et
par contrôle.

## Choix de conception

- **Deux commandes, reliées par la base seulement.** `audit` écrit des
  anomalies en attente, `notify_structures` les lit. Entre les deux, l'équipe
  relit les anomalies dans l'admin et écarte les détections erronées.
- **Rien ne part par défaut.** Les deux commandes sont des _dry-runs_ ; hors
  production, un envoi réel exige `--to`.
- **Une anomalie n'est signalée qu'une fois**, et une anomalie résolue (réponse
  de la structure, ou écartée par l'équipe) n'est plus jamais relevée. Une
  structure déjà notifiée reçoit en revanche un nouvel e-mail si un audit
  ultérieur lui trouve de nouvelles anomalies.
- **Une anomalie peut-être périmée ne part pas.** Si le service a été modifié
  depuis la détection, l'anomalie attend qu'un nouvel audit la confirme ou la
  supprime.
- **Un texte n'est analysé qu'une fois.** L'analyse est enregistrée par texte,
  modèle et prompt, et réutilisée. Changer le modèle ou le prompt fait tout
  analyser à nouveau et peut faire apparaître de nouvelles anomalies chez des
  structures déjà notifiées : à éviter pendant une campagne.
- **Les thématiques viennent du schéma data·inclusion.** Le prompt décrit
  chaque catégorie par son libellé et par les besoins qu'elle couvre, lus dans
  le paquet `data-inclusion-schema` (le schéma n'en donne pas de description).
  Une montée de version de ce paquet qui touche aux thématiques change donc le
  prompt, et fait tout analyser à nouveau.
- **Un lot interrompu n'est pas repris.** Le lancement suivant soumet à
  nouveau ; l'identifiant du lot est journalisé pour le retrouver à la main.
- **Ce qui sort de DORA.** Le nom et la description des services, données
  publiques, sont envoyés à l'API d'Anthropic. Les thématiques du service ne le
  sont pas.
- **Aucune adresse n'est copiée.** Une anomalie garde les identifiants des
  utilisateurs notifiés, pas leurs adresses.
- **La simplicité d'abord, tant qu'il n'y a qu'un contrôle.** Une simple liste
  de contrôles, sans classe de base ni registre, et un e-mail par contrôle. À
  revoir à l'arrivée d'un second contrôle : une structure pourrait alors
  recevoir deux e-mails.

## Suites prévues

- **Après le premier lot** : des options pour choisir les services par période
  de modification. Elles serviront aussi à découper le stock en plusieurs
  lancements, chacun sous les limites d'un lot Anthropic (100 000 requêtes ou
  256 Mo).
- **Le passage hebdomadaire** sur les services modifiés la semaine précédente.
  La sélection actuelle des structures les plus actives est provisoire : elle
  sert à choisir le premier lot et à ordonner le stock, et disparaîtra alors.
- **À plus long terme**, ce type de validation pourrait être intégré au
  formulaire de modification d'un service, au moment de la saisie.
- **À décider** : la façon de traiter les réponses « Elle ne correspond pas »,
  que la page de revue promet de prendre en compte ; un
  plafond pour les structures aux nombreuses anomalies dans un même e-mail.
- **Pistes** : les services à une seule thématique, quand le contrôle saura en
  suggérer une autre ; signaler les services issus d'un modèle au propriétaire
  du modèle ; les relances ; d'autres contrôles.
