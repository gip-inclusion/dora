<script lang="ts">
  import Button from "#lib/components/display/button.svelte";
  import CenteredGrid from "#lib/components/display/centered-grid.svelte";
  import LinkButton from "#lib/components/display/link-button.svelte";
  import MarkdownRenderer from "#lib/components/display/markdown-renderer.svelte";
  import Notice from "#lib/components/display/notice.svelte";
  import Tag from "#lib/components/display/tag.svelte";
  import RadioButtons from "#lib/components/inputs/radio-buttons.svelte";
  import {
    postAnomalyDecision,
    type AnomalyDecision,
    type AnomalyReview,
  } from "#lib/requests/audit-content.ts";

  import type { PageData } from "./$types";
  import {
    DECISION_CHOICES,
    describeCategories,
    serviceEditPath,
  } from "./review";

  interface Props {
    data: PageData;
  }

  let { data }: Props = $props();

  // L'anomalie telle que l'API la rend après la réponse, s'il vient d'en recevoir une.
  let answered = $state<AnomalyReview | null>(null);
  const anomaly = $derived(answered ?? data.anomaly);
  const categories = $derived(describeCategories(anomaly));

  // La réponse portée par le lien de l'e-mail est présélectionnée ; l'autre
  // reste proposée, pour qu'un clic malencontreux ne soit pas une impasse.
  let chosen = $state<AnomalyDecision | null>(null);
  const decision = $derived(chosen ?? data.preselectedDecision);

  let submitting = $state(false);
  let failed = $state(false);

  function handleChoice(event: Event) {
    chosen = (event.currentTarget as HTMLInputElement).value as AnomalyDecision;
  }

  async function handleConfirm() {
    if (!decision || submitting) {
      return;
    }
    submitting = true;
    failed = false;
    try {
      answered = await postAnomalyDecision(anomaly.id, decision);
    } catch {
      failed = true;
    } finally {
      submitting = false;
    }
  }
</script>

<CenteredGrid>
  <h1 class="text-france-blue text-center">Vérifier une thématique</h1>

  <div class="gap-s32 mx-auto flex max-w-3xl flex-col">
    {#if answered}
      <Notice type="success" title="Merci&#8239;!" titleLevel="h2">
        <div class="gap-s8 flex flex-col">
          <p class="mb-s0">Votre réponse a bien été enregistrée.</p>
          {#if answered.resolution === "removal_confirmed"}
            <p class="mb-s0">
              Vous nous indiquez que la thématique «&#8239;{anomaly.label}&#8239;»
              ne correspond pas à ce service. L’équipe DORA en tiendra compte
              prochainement.
            </p>
            <p class="mb-s0">
              Vous pouvez aussi mettre à jour les thématiques du service depuis
              son formulaire de modification.
            </p>
          {:else if answered.resolution === "kept"}
            <p class="mb-s0">
              Vous nous indiquez que la thématique «&#8239;{anomaly.label}&#8239;»
              correspond bien à ce service. Vous pouvez modifier les
              informations du service à tout moment.
            </p>
          {/if}
        </div>
        {#snippet button()}
          <LinkButton
            to={serviceEditPath(anomaly.service.slug)}
            label="Modifier le service"
          />
        {/snippet}
      </Notice>
    {:else if anomaly.resolution}
      <Notice title="Ce signalement a déjà reçu une réponse" titleLevel="h2">
        {#if anomaly.resolution === "removal_confirmed"}
          <p class="mb-s0">
            Votre structure a indiqué que la thématique «&#8239;{anomaly.label}&#8239;»
            ne correspond pas à ce service. L’équipe DORA en tiendra compte
            prochainement.
          </p>
        {:else if anomaly.resolution === "kept"}
          <p class="mb-s0">
            Votre structure a indiqué que la thématique «&#8239;{anomaly.label}&#8239;»
            correspond bien à ce service.
          </p>
        {:else}
          <p class="mb-s0">Ce signalement a été clôturé par l’équipe DORA.</p>
        {/if}
      </Notice>
    {:else}
      <p class="text-f16 mb-s0">
        En relisant la fiche de ce service, il semble que la thématique «&#8239;<strong>
          {anomaly.label}
        </strong>&#8239;» ne corresponde pas à sa description. Des thématiques
        bien ciblées permettent de mieux faire ressortir vos services dans les
        recherches. Qu’en pensez-vous&#8239;?
      </p>
    {/if}

    <section
      class="border-gray-03 p-s24 gap-s16 flex flex-col rounded-2xl border"
    >
      <div>
        <h2 class="text-f21 text-france-blue mb-s0">{anomaly.service.name}</h2>
        <p class="legend mb-s0">{anomaly.service.structureName}</p>
      </div>

      <div class="prose max-w-full">
        {#if anomaly.service.description}
          <MarkdownRenderer
            content={anomaly.service.description}
            titleLevel={3}
          />
        {:else}
          <p>Description non renseignée</p>
        {/if}
      </div>

      <div>
        <h3 class="text-f16 mb-s8">Thématiques du service</h3>
        <ul class="gap-s8 flex flex-col">
          {#each categories as category (category.value)}
            <li
              class={[
                "gap-s8 p-s8 flex flex-row flex-wrap items-center rounded",
                { "bg-info-light": category.highlighted },
              ]}
            >
              <span class="text-f16 text-gray-text font-bold">
                {category.label}
              </span>
              {#if category.highlighted}
                <Tag variant="info">Thématique à vérifier</Tag>
              {/if}
              {#if category.subcategories.length}
                <span class="legend basis-full">
                  Besoins&#8239;: {category.subcategories.join(", ")}
                </span>
              {/if}
            </li>
          {/each}
        </ul>
      </div>
    </section>

    {#if !anomaly.resolution}
      <section class="gap-s16 flex flex-col">
        <h2 class="text-f21 text-france-blue mb-s0" id="decision-label">
          La thématique «&#8239;{anomaly.label}&#8239;» correspond-elle à ce
          service&#8239;?
        </h2>

        <div role="radiogroup" aria-labelledby="decision-label">
          <RadioButtons
            id="decision"
            group={decision}
            choices={DECISION_CHOICES}
            disabled={submitting}
            onchange={handleChoice}
          />
        </div>

        {#if failed}
          <Notice
            type="error"
            title="Votre réponse n’a pas pu être enregistrée"
          >
            <p class="mb-s0">Veuillez réessayer dans quelques instants.</p>
          </Notice>
        {/if}

        <div>
          <Button
            label="Confirmer ma réponse"
            disabled={!decision}
            loading={submitting}
            onclick={handleConfirm}
          />
        </div>
      </section>
    {/if}
  </div>
</CenteredGrid>
