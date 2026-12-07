<script lang="ts">
  import Modal from "#lib/components/hoc/modal.svelte";
  import Form from "#lib/components/forms/form.svelte";
  import FormErrors from "#lib/components/forms/form-errors.svelte";
  import * as v from "#lib/validation/schema-utils.ts";
  import Button from "#lib/components/display/button.svelte";
  import TextareaField from "#lib/components/forms/fields/textarea-field.svelte";
  import { denyOrientation } from "#lib/utils/orientation.ts";
  import CheckboxesField from "#lib/components/forms/fields/checkboxes-field.svelte";
  import type { Orientation } from "#lib/types.ts";
  import ConfirmationBloc from "./confirmation-bloc.svelte";
  import { renderRejectMessage } from "#lib/utils/orientation-templates.ts";
  import { formatPhoneNumber } from "#lib/utils/misc.ts";

  interface Props {
    isOpen?: boolean;
    onClose?: () => void;
    onRefresh: any;
    orientation: Orientation;
    queryHash: string;
  }

  let {
    isOpen = $bindable(false),
    onClose = undefined,
    onRefresh,
    orientation,
    queryHash,
  }: Props = $props();

  let showConfirmation = $state(false);

  let message = $state("");
  let reasons: string[] = $state([]);
  let requesting = $state(false);
  let messageTouched = false;

  const denyOrientationSchema: v.Schema = {
    reasons: {
      label: "Merci de cocher le ou les motifs de refus de la demande",
      default: [],
      required: true,
      rules: [v.isArray([v.isString(), v.maxStrLength(255)])],
    },
    message: {
      label: "Détaillez ici le motif du refus",
      default: "",
      rules: [v.isString(), v.maxStrLength(1000)],
      required: true,
      maxLength: 1000,
    },
  };
  const reasonChoices = [
    {
      value: "bénéficiaire-non-joignable",
      label: "Bénéficiaire non joignable",
    },
    {
      value: "bénéficiaire-absent",
      label: "Bénéficiaire ne s’étant pas présenté à l’entretien",
    },
    {
      value: "bénéficiaire-en-emploi",
      label: "Bénéficiaire indisponible : en emploi",
    },
    {
      value: "bénéficiaire-en-formation",
      label: "Bénéficiaire indisponible : en formation",
    },
    {
      value: "bénéficiaire-non-éligible",
      label: "Bénéficiaire non éligible (ne répond pas aux pré-requis)",
    },
    {
      value: "bénéficiaire-non-mobile",
      label: "Bénéficiaire non mobile",
    },
    {
      value: "bénéficiaire-non-intéressé",
      label: "Bénéficiaire non intéressé",
    },
    {
      value: "freins-périphériques",
      label:
        "Un ou plusieurs freins périphériques empêchent le bénéficiaire de poursuivre",
    },
    {
      value: "session-complète",
      label: "Session complète",
    },
    {
      value: "orientation-en-doublon",
      label: "Orientation en doublon",
    },
    {
      value: "autre",
      label: "Autre (détails dans le message ci-dessous)",
    },
  ];

  function handleChange(_validatedData, fieldName) {
    if (fieldName === "message") {
      messageTouched = message !== "";
    } else if (fieldName === "reasons" && !messageTouched) {
      message = renderRejectMessage(reasons, reasonChoices, {
        beneficiaryFirstName: orientation.beneficiaryFirstName,
        beneficiaryLastName: orientation.beneficiaryLastName,
        serviceName: orientation.service?.name,
        serviceStructureName: orientation.service?.structureName,
        serviceContactName: orientation.service?.contactName,
        serviceContactPhone: orientation.service?.contactPhone
          ? formatPhoneNumber(orientation.service?.contactPhone)
          : undefined,
        serviceContactEmail: orientation.service?.contactEmail,
      });
    }
  }

  async function handleSubmit(validatedData) {
    const response = await denyOrientation(orientation.queryId, queryHash, {
      ...validatedData,
      message: validatedData.message,
    });
    if (response.status === 409) {
      // Décision déjà prise ailleurs : on affiche le statut à jour
      await onRefresh();
    }
    return response;
  }

  async function handleSuccess(_jsonResult) {
    await onRefresh();

    showConfirmation = true;
  }

  let formData = $derived({ reasons, message });
</script>

<Modal
  bind:isOpen
  {onClose}
  title="Refuser la demande"
  width="medium"
  hideTitle={showConfirmation}
>
  {#snippet subtitle()}
    <div>
      Vous êtes sur le point de refuser une demande de prescription de service
      qui vous a été adressée par {orientation.prescriber?.name} de la structure
      {orientation.prescriberStructure?.name}
      pour le service «&nbsp;<a
        class="text-magenta-cta"
        href="/services/{orientation.service?.slug}"
      >
        {orientation.service?.name}
      </a>&nbsp;».<br />
      <div class="mt-s16">
        L’usager {orientation.beneficiaryFirstName}
        {orientation.beneficiaryLastName} recevra la décision par e-mail. Pour des
        raisons de confidentialité, le motif et le détail du refus ne lui seront pas
        transmis.
      </div>
    </div>
  {/snippet}

  {#if showConfirmation}
    <ConfirmationBloc
      title="Votre réponse a été transmise"
      subtitle="Le prescripteur sera informé par e-mail de votre décision."
      withThunder
    />
  {:else}
    <div class="pr-s16">
      <FormErrors />

      <Form
        bind:data={formData}
        schema={denyOrientationSchema}
        onSubmit={handleSubmit}
        onChange={handleChange}
        onSuccess={handleSuccess}
        bind:requesting
      >
        <div class="mx-s4 mb-s20">
          <CheckboxesField
            id="reasons"
            choices={reasonChoices}
            bind:value={reasons}
            vertical
          />
        </div>

        <div class="mx-s4">
          <TextareaField
            id="message"
            bind:value={message}
            vertical
            description="Commentaire privé à destination du prescripteur (n’est pas envoyé au candidat)."
          />
        </div>

        <div class="mt-s32 text-right">
          <Button
            name="validate"
            type="submit"
            label="Refuser la demande"
            disabled={requesting}
          />
        </div>
      </Form>
    </div>
  {/if}
</Modal>
