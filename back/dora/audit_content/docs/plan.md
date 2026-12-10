# Plan: audit service content and notify structures

## Goal

Add a Django app, `dora/audit_content`, with two commands:

1. `audit` runs checks on the services of the most active structures and stores what they find;
2. `notify_structures` emails the admins of the structures concerned, one email per structure and per check.

The commands are generic: they know checks and anomalies, not thématiques. One check ships in this first version, `thematiques`: it finds services carrying a category their description does not support. It adapts the exploration in `data-inclusion/explo-thematiques/` (`thematiques.py`, `category.md`, `specs/`).

The database is the only link between the two commands: the first writes pending anomalies, the second reads them.

## Decisions

General:

| Topic | Decision |
|---|---|
| Code location | New app `dora/audit_content`. |
| Commands | `audit` and `notify_structures`, separate. |
| Checks | A plain list of checks; both commands go through all of them. Only `thematiques` exists. |
| Design | Until a second check exists: simplicity first, with as little coupling as possible. See Architecture. |
| Structures | The 1000 most active, selected once by `audit` and shared by all checks. |
| Ranking | One heuristic, recent activity (see Selection). No registry and no option: selection is due to change with the weekly run. |
| Services | Publicly exposed only (`Service.objects.publicly_exposed()`), same rule for all checks. |
| Where filters apply | The shared selection only keeps non-obsolete structures and publicly exposed services. Rules about templated and single-category services belong to the thématiques check and apply after extraction, when anomalies are created. "No reachable admin" is checked by `notify_structures`, not by `audit`. |
| Templates | Any service with `model_id` set gets no anomaly. Its text is still extracted. |
| Single category | A service carrying a single category gets no anomaly (its text is still extracted): its only category cannot be removed without suggesting another one, and the check cannot suggest one confidently yet. Accepted cost: about 47 % of dora services in the November export carry one category (an estimate; the export drops `--autre` subcategories and includes templated services). |
| Storage | A generic `Anomaly` table for all checks. |
| Dry run | Default of both commands: prints what would be done; no API call, no email, no write. |
| `--wet-run` | On `audit`: runs the checks for real and stores anomalies. On `notify_structures`: sends the emails and records what was reported. |
| Recipients | Each email is addressed to all the admins of the structure with an active, validated account. |
| Grouping | One email per structure and per check, for now: each check owns its whole email (subject, template, context). With a second check a structure could get two emails; grouping them is to be decided then. |
| Sender | "La plateforme DORA" at `NO_REPLY_EMAIL`. |
| Email path | `send_mail` with an MJML template. The `Task`/`Notification` framework of `dora/notifications` is not used. |
| Email actions | Two buttons per anomaly, remove and keep. Both open the same review page on DORA, behind login, with the action preselected. The email itself changes nothing. |
| Review page | Shows the service's name, description and thématiques, and asks to confirm the action. The backend records that the anomaly was viewed, and the decision if the user confirms. It never edits the service. |
| After a confirmed removal | The answer is recorded on the anomaly and nothing else happens in the code. The review page tells the structure that the DORA team will take it into account shortly: a commitment of the team, which reviews the recorded answers in the admin. How it acts on them (by hand, or by an automatic removal) is decided after the first batch. |
| Resolution | A resolved anomaly (removal confirmed, kept, or dismissed by the team in the admin) is never detected nor reported again. |
| Resend | An anomaly that was reported is never reported again. |
| Review | In the Django admin: pending anomalies per structure. |
| Test send | `--to` redirects every email to one address and records nothing as reported. |
| Non-production | `notify_structures --wet-run` requires `--to`. |
| Rollout | A first small batch to validate the feature, then the stock, with successive `notify_structures` runs with `--limit`: anomalies already reported are not sent again, so each run reaches the next structures. |
| Repeat emails | Accepted. A structure already emailed gets a new email when a later audit finds new anomalies on it: this is what the weekly run planned for later relies on (see Later). With the same model and prompt, new anomalies only come from new or edited services, or from structures entering the selection. Changing the model, the system prompt or `category.md` rates every text again and can produce new anomalies on structures already emailed: to avoid during a rollout. |
| Cadence | Manual only, no `cron.json` entry. |

`thematiques` check:

| Topic | Decision |
|---|---|
| Errors reported | Wrong categories only: carried by the service, rated `none` by the model. Missing categories and thématique-level checks are out of scope. |
| Extraction | Anthropic batch API, Claude Haiku 5.5 by default, the command waits for the batch. |
| Dedup | One extraction per distinct text (hash of name + description), stored and reused across runs. |
| Interrupted batch | Not resumed: the next run resubmits. The batch id is logged at submission, with its progress at each poll, so an interrupted batch can be found by hand. |
| Uninformative texts | Skipped, counted in the summary. |

Assumptions, not confirmed:

- **Carried categories**: union of the service's `categories` and of the category prefix of each of its `subcategories`. The two lists are kept consistent by the edit form only (a category needs at least one subcategory, removing a category removes its subcategories); the backend does not check it, so the union covers services written another way.

Vocabulary: DORA's interface calls a category a "thématique" and a subcategory a "besoin". data·inclusion calls the `<category>--<subcategory>` pair a thématique. This plan uses category and subcategory; user-facing text uses DORA's words.
- **Dry run of a check**: it calls no API and writes nothing; it only reports what a wet run would do.
- **"Updated" means `Service.modification_date`**: `notify_structures` compares it with the anomaly's `last_seen_at`. An edit that does not touch `modification_date` would go unnoticed.

## Architecture

```
audit ──▶ selection ──▶ structures, publicly exposed services
      ──▶ each check ──▶ detected anomalies ──▶ anomaly store ──▶ Anomaly table
notify_structures ──▶ each check ──▶ anomaly store ──▶ its pending anomalies by structure
                                 ──▶ its email template ──▶ one email per structure
```

The checks are a plain list, `CHECKS` in `checks/__init__.py`. There is no base class and no registration: a check is any object offering what `checks/base.py` describes (duck typing):

- `name`: its identifier, stored on anomalies;
- `run(services, *, wet_run)`: returns the services it could assess, the anomalies detected on them, and summary lines; it stores nothing in `Anomaly` itself;
- `email_subject`, `email_template` and `email_context(anomalies)`: its own email, a complete MJML template;
- `describe(anomaly)`: what the review page shows about the anomaly.

A check does not select structures. It receives every publicly exposed service of the selected structures and applies its own rules on which of them can get an anomaly. It is not asked whether a stored anomaly still holds: `notify_structures` uses the service's modification date for that.

The stance, until there are several checks: favour simplicity while keeping coupling low.

- Selection, each check, the anomaly store, the email and the two commands are separate modules. The commands only parse options and chain them.
- The commands, the email and the review API only use the four parts listed above, never anything specific to `thematiques`. Adding a check is writing it and adding it to the list.
- Every check honours the same contract, including the dry run (no external call, no write).
- The Anthropic client is injected into the thématiques check, so tests pass a fake one.

An abstract base class, a registry with registration by import, a `--check` option on both commands, check-declared options and a shared email with one section per check existed and were removed: with a single check they were machinery without a user.

## Commands

Both commands are dry runs by default and take `--wet-run`, the wording of `process_notification_tasks`. Django command names are global to the project; no other app defines `audit` or `notify_structures`.

### `audit`

```
python manage.py audit [--wet-run] [--limit 1000] [--structure SLUG]
```

- `--wet-run`: run the checks for real and write anomalies.
- `--limit`: number of structures selected, 1000 by default.
- `--structure`: slug of a single structure to audit, for testing. Ranking and `--limit` are bypassed; the exclusions still apply, and the command says which one rules the structure out. Pending anomalies of other structures are left untouched.

The model used for extraction is not an option: it is the `MODEL` constant of the thématiques check (`claude-haiku-5-5`). Checks declare no option of their own.

Steps of a run:

1. Select and rank structures; collect their publicly exposed services.
2. Run each check of the list on those services.
3. With `--wet-run`: refresh the anomalies of each check (see Data model).
4. Print the summary: the shared part (structures selected, publicly exposed services), then for each check its own lines and its anomalies pending and structures concerned.

### `notify_structures`

```
python manage.py notify_structures [--wet-run] [--limit N]
                                   [--to someone@example.org] [--structure SLUG]
```

- `--wet-run`: send emails. Without it, nothing is sent and nothing is recorded.
- `--limit`: maximum number of emails sent in this run, one per structure and per check; no limit by default. For a check, structures are taken by oldest pending anomaly, then by id. With several checks the limit would serve the first check of the list first.
- `--to`: only with `--wet-run`, and only with `--limit` or `--structure`, so that a test send cannot put one email per structure in a single inbox. Every email goes to this address; no anomaly is marked as reported.
- `--structure`: slug of a single structure, for testing. Only its pending anomalies are considered.

Outside production (`settings.ENVIRONMENT != "production"`), `--wet-run` is refused without `--to`. `send_mail` only prefixes the subject there; the mail still goes wherever that environment's SMTP settings point, so real admins could be reached.

Steps of a run:

1. Load pending anomalies, grouped by structure.
2. Leave out the anomalies that may be stale, and count them by reason:
   - the service was updated since the anomaly was last confirmed (`service.modification_date > anomaly.last_seen_at`);
   - the service is no longer publicly exposed;
   - the structure has no reachable admin: no `StructureMember` with `is_admin`, `user.is_active` and `user.is_valid`. This is the only place where it is checked.
3. Print the summary: emails, recipients, anomalies per check, and those left out at step 2.
4. With `--wet-run`: send one email per structure and per check, with all the reachable admins of the structure as recipients, then mark the anomalies sent as reported. Anomalies of a check that is no longer in the list are not sent and stay pending.

Step 2 is generic: it asks nothing of the checks. An anomaly left out stays pending and untouched; the next `audit --wet-run` either confirms it, which makes it sendable again, or removes it. A structure whose anomalies are all left out gets no email.

This command never calls the Anthropic API and needs no API key.

## Selection

Shared by all checks, in `selection.py`.

Structures excluded before ranking:

- obsolete (`is_obsolete`);
- no publicly exposed service (`Service.objects.publicly_exposed()`, which also leaves out structures without any member).

A structure without a reachable admin is selected and audited; `notify_structures` is what leaves it out. `--limit` counts the structures kept here, so some of them may end up with no anomaly or nobody to notify.

Every publicly exposed service of a selected structure goes to the checks. The thématiques check extracts all their texts, then creates no anomaly for a service that has a `model_id` or carries fewer than two categories; such a service counts as assessed, so a pending anomaly it had is removed.

France Travail agencies are not excluded.

Ranking, `recent_activity`:

1. week of the most recent `modification_date` among all the structure's services, publicly exposed or not (templates themselves excluded), descending;
2. week of the most recent `last_login` among the structure's members, descending;
3. structure id, to make the order deterministic.

Dates are truncated to the week (`TruncWeek`), so the last edit weighs more and the last login breaks ties within a week. A structure whose members never logged in sorts last on that key.

The ranking is one function, called directly by the selection. A registry of rankings and a `--ranking` option existed and were removed: there was a single ranking, and none other planned.

## The `thematiques` check

Adapted from `thematiques.py`, keeping the latest design (ratings, section 15 of `specs/tasks.md`):

- `category.md` is copied into the check's package, unchanged: the 16 category descriptions. DORA's `ServiceCategory` values use the same slugs.
- The model receives `name`, `description` and the category descriptions; never the carried categories.
- It returns whether the text is informative, a rating `clear`, `plausible` or `none` for each category, and verbatim quotes for `clear` and `plausible`.
- Kept from the script: system prompt, user template, output schema, result parsing, quote location, batch requests identified by position.
- Dropped: sampling and seeds, SQLite, `show`, `review`, `compare.py`, importance levels.

Text hash: SHA-256 of the user message built from the normalised name and description (whitespace stripped). An extraction is unique per text hash, model and prompt hash, the prompt hash covering the system prompt, the schema and `category.md`. Changing any of them triggers new extractions.

Batch: texts without a stored extraction are submitted in one batch. The check polls until the batch ends, then stores all results in one transaction. No batch id is kept: an interrupted run starts over and resubmits. A failed extraction is stored with its error, counted, and retried on the next run.

Comparison, per service:

- a service whose extraction failed is not assessed: its anomalies are left as they are;
- a service whose text is uninformative is assessed and has no anomaly;
- a carried category rated `none` is an anomaly, keyed by the category slug;
- `plausible` clears a carried category.

Two services with the same text and different categories share one extraction and get different results.

Dry run: no API call, no write. The check reports the distinct texts, those already stored and those to extract, and the anomalies that stored extractions already give.

Wet run summary: distinct texts, extracted in this run and reused, failed extractions, uninformative texts, and token usage of the batch.

Without `ANTHROPIC_API_KEY`, the check stops with a clear message when extractions are needed.

## Data model

`Anomaly`: one row per problem found by a check on a service. Generic.

- `check`: name of the check;
- `service` (cascade);
- `key`: what the anomaly is about within the service, set by the check (the category slug for `thematiques`);
- `check`, `service` and `key` unique together;
- `details`: JSON set by the check, for the admin and the email (for `thematiques`: extraction id, thématiques carried in the category at detection);
- `detected_at`: first detection;
- `last_seen_at`: last audit that detected it again; equal to `detected_at` at creation;
- `reported_at`, null until emailed;
- `recipients`: JSON list of the ids of the users emailed, never their addresses, which would outlive a deleted or anonymised account;
- `viewed_at`, `viewed_by`: first time the review page was opened for it, and the user who opened it; null otherwise (`viewed_by` also null if that user is deleted);
- `resolution`: null, or `removal_confirmed`, `kept` (answered on the review page), `dismissed` (by the team, in the admin);
- `resolved_at`, `resolved_by` (user, null if deleted).

An anomaly is pending while `reported_at` and `resolution` are both null. It can be resolved before or after being reported.

`ThematiquesExtraction`: one row per text, model and prompt. Private to the thématiques check.

- `text_hash`, `model`, `prompt_hash`, unique together;
- `informative`;
- `ratings`: JSON, category slug to `clear` or `plausible`; a category rated `none` is absent;
- `quotes`: JSON, list of category, quote, offsets, found flag;
- `error`, `created_at`.

Refresh, done by the anomaly store after a check's wet run, for the services the check assessed: create the anomalies newly detected; set `last_seen_at` on the pending ones detected again; delete the pending ones no longer detected. Reported and resolved anomalies are never deleted nor recreated, which is what prevents a second report and makes a decision last. Anomalies of other checks, and of services not assessed, are untouched.

Service texts are not copied into these tables.

## Admin

- `Anomaly`: list with check, structure, service, key, detected and reported dates; filters on check, pending or reported, structure; search on service and structure names. The list also shows the viewed date, who viewed and who resolved, and the resolution, and filters on both, which gives the follow-up of a campaign: reported, viewed, removal confirmed, kept. The detail page shows the service name and description and the anomaly's details. Read-only, except an action to dismiss the selected anomalies, which is how a reviewer keeps a wrong detection out of the emails for good.
- `ThematiquesExtraction`: read-only list, filters on model, informative, error.

## Email

- One function in the app's `emails.py` builds and sends the email of a check to a structure from its pending anomalies, following `send_structure_activation_notification`.
- The email belongs to the check: its subject (`email_subject`), a complete MJML template extending `email-base.mjml` (`email_template`) and its context (`email_context`). The thématiques one is `thematiques-email.mjml`. Nothing is shared between checks but the two buttons of an anomaly (`anomaly-actions.mjml`).
- All reachable admins are in `to` (`send_mail` takes a list), sorted by address, so they see who else received it. `bcc` was considered and rejected.
- The message is shared, so it carries nothing specific to one person: no greeting by name, and the login link has no `login_hint`. It keeps the Matomo campaign parameters of the other notifications.
- Mail goes through Django's SMTP backend and the Brevo relay, one connection per message, synchronously. `tags=["notification"]` is passed for consistency, but `send_mail` ignores it: nothing relies on it for tracking.
- With `--to`, the override address replaces the whole list.
- Anomalies are marked as reported once the structure's email is sent. A failure on one structure is logged and counted; the others still go out.
- User-facing text follows the project's typography rules (curly apostrophe, narrow no-break space).

### Content

Draft, to be reviewed by the team. One block per anomaly, grouped by service; `[…]` are variables.

> **Objet :** Améliorez la visibilité de vos services sur DORA et la plateforme de l’inclusion
>
> **Aperçu :** Certaines thématiques sélectionnées sur vos services sont à vérifier
>
> Bonjour,
>
> Afin d’aider les accompagnateurs à trouver plus facilement vos offres, nous analysons régulièrement la cohérence entre la description des services et les thématiques sélectionnées.
>
> En relisant les fiches des services de votre structure [Nom de la structure], il nous semble que certaines thématiques actuellement sélectionnées sur ces fiches ne correspondent pas à leur description. Des thématiques bien ciblées permettent de mieux faire ressortir vos services dans les recherches. Qu’en pensez-vous ?
>
> **[Nom du service]**
> Thématique actuellement sélectionnée sur cette fiche : [Catégorie] (besoins : [sous-catégories portées dans cette catégorie])
> [ Elle ne correspond pas ]   [ Elle correspond bien ]
>
> Vous pouvez modifier vos informations à tout moment directement depuis votre espace DORA.
>
> Merci de votre contribution !

- Both buttons open the anomaly's review page through the login page, with the answer preselected: `/auth/connexion?next=/audit/[anomaly id]?action=retirer` and `…?action=conserver` (see Review page). Nothing is changed by the click itself.
- The labels ask for an opinion and promise no change, since confirming only records the answer. "Elle ne correspond pas" leads to `removal_confirmed`, "Elle correspond bien" to `kept`. The review page uses the same wording.
- Both links are built by the email from the anomaly, not by the check, so every check gets them; the check's template provides the button labels.
- The wording says twice that the thématiques in question are the ones currently selected on the service ("actuellement sélectionnées sur ces fiches", "actuellement sélectionnée sur cette fiche"), so that nobody reads them as suggestions of thématiques to add.
- The preview is the line mail clients show after the subject. The title block of the base template is left empty, as in several other DORA emails.
- Not in the draft sent by the team: a suggested replacement thématique (the check suggests nothing), the first name, and the sentence on changes applied within 3 days.

Still to decide: whether the list is capped for structures with many anomalies.

## Review page

A small page of the front, behind DORA's login, where a member of the structure confirms what to do with one anomaly.

Front, `/audit/[anomaly id]?action=retirer|conserver`:

- shows the service's name, description and current thématiques, with the thématique in question highlighted;
- asks to confirm the action carried by the link: remove the thématique, or keep it. The other action stays reachable from the page, so a misclick in the email is not a dead end;
- after confirmation, says what was done and links to the service;
- an anomaly already resolved shows its outcome and no action;
- calls go through `src/lib/requests/`; Svelte 5 in runes mode; typography rules apply.

API, authenticated, in the app:

- `GET` on an anomaly: returns the service's name, description and thématiques, the anomaly's key and label, and its resolution. It sets `viewed_at` and `viewed_by` if they are null.
- `POST` of a decision, `removal_confirmed` or `kept`: sets `resolution`, `resolved_at` and `resolved_by`. Posting on an anomaly already resolved changes nothing and returns its outcome.
- Permission: the user must be allowed to edit the service (`service.can_write(user)`); otherwise the anomaly is not found.

Neither decision changes the service: the API only records the answer.

- **Kept**: the structure says the thématique is right.
- **Removal confirmed**: the structure agrees the thématique should go. The answer is recorded on the anomaly (`resolution`, `resolved_at`, `resolved_by`) and nothing else happens: no job, no edit. The team reviews the answers in the admin before deciding what to do with them. The page thanks the user, says the answer was recorded without claiming the thématique was removed, and links to the service's edit form.

This adds one method to the check interface, used only by the review API: `describe(anomaly)`, the label and highlighted thématiques shown on the page.

Not confirmed:

- **Stale anomaly**: if the service was edited after the audit, the page still shows its current state, and the decision is recorded all the same.
- **First opening only**: `viewed_at` and `viewed_by` record the first opening. Later openings, by the same user or another, are not stored.

## Settings and dependencies

- `anthropic` added to `requirements/base.in`, requirements recompiled.
- `ANTHROPIC_API_KEY` read from the environment in `config/settings/base.py`.
- `dora.audit_content` added to `INSTALLED_APPS`.
- `envs-example` updated.

## Layout

```
dora/audit_content/
    models.py            Anomaly, ThematiquesExtraction
    admin.py
    selection.py         exclusions, publicly exposed services, ranking
    anomalies.py          anomaly store: refresh, pending by structure, mark as reported
    emails.py
    review.py            marking as viewed, resolving an anomaly
    views.py, urls.py, serializers.py    review API
    checks/
        __init__.py      the list of checks
        base.py          what a check offers, detected anomaly, check result
        thematiques/
            __init__.py  ThematiquesCheck
            category.md
            extraction.py    prompt, schema, batch, parsing, quote location
            comparison.py    hashing, carried categories, comparison
    management/commands/audit.py
    management/commands/notify_structures.py
    migrations/
    templates/audit_content/
        anomaly-actions.mjml
        thematiques-email.mjml
    tests/

front/src/routes/audit/[id]/          review page
front/src/lib/requests/audit.ts       its API calls
```

## Tests

pytest, with a fake Anthropic client and a fake check; no network.

- Selection: each exclusion; ranking order, week binning, tie-break, determinism; an edit on a non-eligible service counts for the ranking; `--limit`; `--structure` on both commands, including an excluded structure and an unknown slug.
- Selection of services: unpublished and suspended services are left out; templated and single-category services are kept, and a structure with only such services is selected.
- Thématiques, services set aside: templated and single-category services (including several subcategories in one category) are extracted, assessed, and get no anomaly.
- List of checks: a duck-typed fake check put in the list by a test runs through both commands, the email and the review API without any change to them.
- Anomaly store: anomalies created; `last_seen_at` moved when a pending one is detected again; a pending one removed once no longer detected; a reported one kept and not recreated; anomalies of another check and of unassessed services untouched.
- Thématiques, dedup: two services with the same text give one request; a stored extraction gives none; a new prompt hash gives one.
- Thématiques, parsing: valid output, invalid output stored as an error, quote not found.
- Thématiques, comparison: `none` flagged, `plausible` and `clear` cleared, uninformative assessed without anomaly, failed extraction not assessed, same text with different categories.
- `audit`: the dry run calls no API and writes nothing; `--wet-run` stores extractions and anomalies and sends no email; a second `--wet-run` submits no request; every check of the list runs, in order.
- `notify_structures`: the dry run sends nothing and writes nothing; `--wet-run` sends one email per structure and per check with all the reachable admins of the structure as recipients, and sets `reported_at`; a second `--wet-run` sends nothing; `--limit` caps the emails sent and the next run reaches the following structures; anomalies of a check no longer in the list stay pending; anomalies of a service updated since `last_seen_at` are not sent, stay pending, and are sent after a new audit confirms them; anomalies of a service no longer eligible are not sent; a structure with only stale anomalies gets no email; `--to` redirects and leaves anomalies pending; `--to` without `--wet-run` is refused; `--wet-run` without `--to` is refused outside production.
- Email: subject, template and context come from the check; snapshot of the rendered email of the fake check and of the thématiques check; each anomaly has its two review links, one per action.
- Review API: anonymous access refused; a user who cannot edit the service gets a not found; `GET` sets `viewed_at` and `viewed_by` once, a later opening by another user does not overwrite them, and nothing else changes; `kept` and `removal_confirmed` each resolve the anomaly and leave the service unchanged; a second decision changes nothing; a resolved anomaly is not recreated by the next audit and not sent by `notify_structures`; the admin action dismisses.
- Front: the page shows the service and the preselected action, confirms each action, and handles a resolved or unknown anomaly.

Back: `make quality` and `make test`. Front: `npm run format:check`, `npm run lint`, `npm run test`, `npm run build`.

## Steps

1. App skeleton, models, migration, settings, dependency.
2. Selection and ranking, with tests.
3. Checks and anomaly store, tested with a fake check.
4. `audit` command, with its summary.
5. Thématiques check: prompt and schema ported, batch, parsing, storage, comparison, with tests.
6. Admin, with the dismiss action.
7. Review: API, check method describing an anomaly, front page.
8. Email, templates and `notify_structures`.
9. Trial on staging: `audit --wet-run` with a small `--limit`; review in the admin; test send with `--to`; both buttons tried from the received email.
10. Production: `audit` dry run then `--wet-run` on 1000 structures, review in the admin, `notify_structures` dry run (rerun `audit --wet-run` first if many anomalies are left out as stale), then `--wet-run` with `--limit` 20, 100, and without limit.

## Open points

- Email wording to be reviewed, and a cap on long lists (see Email).
- Review page: stale anomalies, first opening only (see Review page).
- Carried categories: assumption to confirm (see Decisions).
- Wrong detections: the exploration's wrong items were not reviewed in full, so the share of false positives in emails is unknown. A review of the first run in the admin should come before any send.
- Service names and descriptions are sent to the Anthropic API. They are public data, but the team should be aware of it.

## Later

- Other checks.
- Missing categories, thématique-level checks.
- Acting on confirmed removals, once the team has reviewed the recorded answers.
- Single-category services: bring them back once the check can confidently suggest a replacement category.
- Templated services: report once to the template's owner.
- Reminders for anomalies still present.
- Scheduling: the target is a weekly run, auditing the services changed during the previous week and notifying their structures. Until then the commands handle the stock, by hand. If the first batch is satisfying, the first step is options selecting services by time period; they also let the operator split the stock into several runs, each under the limits of a batch (100,000 requests or 256 MB).

## Implementation notes

Where the code differs from the text above, or settles something it left open.

- Thématiques extraction: a failed extraction is stored and retried at the next run, replacing its row. Quotes given for a category rated `none` are dropped. The field of a located quote is `name` or `description`.
- No cost is computed or printed. A price table and a dry-run estimate existed and were removed: a run costs well under a dollar per thousand services with Haiku 5.5 (about $0.45 in the exploration), and the table had to follow the price list. The dry run prints the number of texts to extract, the wet run the tokens used.
- `describe` and the email show the subcategories the service carries now in the category, not those recorded at detection.
- The prompt hash covers the system prompt template, the schema and `category.md`, not the user template.
- The thématiques check is instantiated in the `CHECKS` list of `checks/__init__.py`; nothing happens in `AuditContentConfig.ready()`.

- `Anomaly.check_name`, not `check`: Django refuses a model field named `check`.
- `ThematiquesExtraction.informative` is null when the extraction failed.
- Carried categories ignore obsolete categories and subcategories. They have a single definition, in the thématiques check (`comparison.py`), next to the two rules that set a service aside.
- `audit --limit` counts non-obsolete structures with at least one publicly exposed service.
- The thématiques check's summary counts the services set aside (templated, single category).
- The anomaly store also replaces the `details` of a pending anomaly detected again.
- `detected_at` and `last_seen_at` are the time `audit` started, taken before the services are read, not the time the results are stored: a check can run for hours, and a service edited meanwhile must not look up to date to `notify_structures`.
- A carried category the model does not rate (absent from `category.md`) is never an anomaly.
- `prompt_hash` and `parse_categories` are new code, not ported from the exploration.
- Checks: `describe` returns a label and the values of the categories and subcategories to highlight. The anomalies given to `email_context` already carry their two review links; a shared partial, `anomaly-actions.mjml`, renders the two buttons from the labels the check provides.
- Admin: the structure filter is set by clicking a structure's name and only shows when active. The dismiss action applies to any anomaly not yet resolved, reported or not: a detection found wrong after the email can still be closed, and its review page then says so. The list and the anomaly page link to the anomaly's review page on the front, as the structure sees it. The anomaly page shows what justifies a thématiques anomaly: a link to its extraction, and the model's rating and quotes for each category the service carries.
- Review API: one route, `audit/anomalies/<id>/`, `GET` and `POST`. An anomaly whose check is no longer in the list is not found. An opening by a staff user is not recorded as viewed: the team checking a campaign would skew the follow-up and take the place of the structure's first opening. A staff user can still answer.
- Review links are `/auth/connexion?next=<encoded /audit/<id>?action=…>&mtm_campaign=MailsTransactionnels&mtm_kwd=AuditContenus`.
- Email: the two buttons are styled links side by side; the base template's "Le saviez-vous ?" block is left out.
- `notify_structures`: an anomaly left out is counted under the first reason that applies (service updated, service no longer publicly exposed, no reachable admin); `--limit` counts structures that would actually get an email.
- Review page: its tests cover the request module, `load` and the page's logic, not the rendering: the front has no component test setup.
