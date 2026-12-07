<script lang="ts">
  import Modal from "#lib/components/hoc/modal.svelte";
  import Form from "#lib/components/forms/form.svelte";
  import FormErrors from "#lib/components/forms/form-errors.svelte";
  import * as v from "#lib/validation/schema-utils.ts";
  import Button from "#lib/components/display/button.svelte";
  import TextareaField from "#lib/components/forms/fields/textarea-field.svelte";
  import { acceptOrientation } from "#lib/utils/orientation.ts";
  import type { Orientation } from "#lib/types.ts";
  import ConfirmationBloc from "./confirmation-bloc.svelte";
  import {
    renderBeneficiaryAcceptMessage,
    renderPrescriberAcceptMessage,
  } from "#lib/utils/orientation-templates.ts";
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

  let requesting = $state(false);

  const acceptOrientationSchema: v.Schema = {
    message: {
      label: "Message de réponse",
      default: "",
      required: true,
      rules: [v.maxStrLength(1000)],
      maxLength: 1000,
    },
    beneficiaryMessage: {
      label: "Message pour le ou la bénéficiaire",
      default: "",
      rules: [v.maxStrLength(1000)],
      required: true,
      maxLength: 1000,
    },
  };

  async function handleSubmit(validatedData) {
    const response = await acceptOrientation(
      orientation.queryId,
      queryHash,
      validatedData
    );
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

  const message = renderPrescriberAcceptMessage({
    beneficiaryFirstName: orientation.beneficiaryFirstName,
    beneficiaryLastName: orientation.beneficiaryLastName,
    serviceStructureName: orientation.service?.structureName,
    serviceContactName: orientation.service?.contactName,
    serviceContactPhone: orientation.service?.contactPhone
      ? formatPhoneNumber(orientation.service?.contactPhone)
      : undefined,
    serviceContactEmail: orientation.service?.contactEmail,
    serviceName: orientation.service?.name,
  });

  const beneficiaryMessage = renderBeneficiaryAcceptMessage({
    referentFirstName: orientation.referentFirstName,
    referentLastName: orientation.referentLastName,
    serviceName: orientation.service?.name,
    structurePhone: orientation.service?.contactPhone,
    serviceStructureName: orientation.service?.structureName,
    serviceContactName: orientation.service?.contactName,
  });

  let formData = $derived({ message, beneficiaryMessage });
</script>

<Modal
  bind:isOpen
  {onClose}
  title="Valider la demande"
  hideTitle={showConfirmation}
  width="medium"
>
  {#snippet subtitle()}
    <div>
      Vous êtes sur le point de valider une demande d’orientation qui vous a été
      adressée par {orientation.prescriber?.name} pour le service «&nbsp;<a
        class="text-magenta-cta"
        href="/services/{orientation.service?.slug}"
      >
        {orientation.service?.name}
      </a>&nbsp;»
    </div>
  {/snippet}

  {#if showConfirmation}
    <ConfirmationBloc
      title="Votre réponse a été transmise"
      subtitle="Le prescripteur et le bénéficiaire seront informés par e-mail de votre décision. "
      withThunder
    />
  {:else}
    <div class="pr-s16">
      <FormErrors />

      <Form
        bind:data={formData}
        schema={acceptOrientationSchema}
        onSubmit={handleSubmit}
        onSuccess={handleSuccess}
        bind:requesting
      >
        <TextareaField
          id="message"
          description="Commentaire privé à destination du prescripteur ou de la prescriptrice, ainsi que du conseiller ou de la conseillère référente s’il ne s’agit pas de la même personne. Ce message n’est pas envoyé au bénéficiaire."
          bind:value={formData.message}
          vertical
        />

        {#if orientation.beneficiaryEmail}
          <div class="mt-s20">
            <TextareaField
              id="beneficiaryMessage"
              description="Commentaire privé à destination du ou de la bénéficiaire."
              bind:value={formData.beneficiaryMessage}
              vertical
            />
          </div>
        {/if}

        <div class="mt-s32 text-right">
          <Button
            name="validate"
            type="submit"
            label="Valider la demande"
            disabled={requesting}
          />
        </div>
      </Form>
    </div>
  {/if}
</Modal>
