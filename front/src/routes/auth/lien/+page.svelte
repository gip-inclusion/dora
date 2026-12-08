<script lang="ts">
  import { page } from "$app/state";

  import Button from "#lib/components/display/button.svelte";
  import CenteredGrid from "#lib/components/display/centered-grid.svelte";

  // Le sésame est dans le fragment de l’URL, que le navigateur n’envoie à
  // aucun serveur ; il n’est transmis que dans le corps du formulaire
  const sesame = page.url.hash.slice(1);

  // Un second envoi poserait un autre `state` alors que le premier a pu
  // consommer le sésame, à usage unique
  let submitting = $state(false);
</script>

<!-- Page restaurée depuis le cache du navigateur (retour arrière) -->
<svelte:window
  onpageshow={(event) => {
    if (event.persisted) {
      submitting = false;
    }
  }}
/>

<CenteredGrid>
  <h1 class="mb-s24 text-france-blue">Connexion à DORA</h1>

  {#if sesame}
    <p>
      Vous avez demandé un lien de connexion à DORA. Pour vous connecter,
      cliquez sur le bouton ci-dessous.
    </p>
    <p>
      Si vous n’avez pas demandé ce lien, ne cliquez pas sur le bouton et fermez
      cette page&#8239;: il peut s’agir d’une tentative de fraude.
    </p>
    <form
      method="POST"
      action="/auth/lien"
      onsubmit={() => (submitting = true)}
    >
      <input type="hidden" name="sesame" value={sesame} />
      <Button type="submit" label="Se connecter" disabled={submitting} />
    </form>
  {:else}
    <p>
      Ce lien de connexion est incomplet.
      <a class="text-magenta-cta underline" href="/auth/connexion">
        Demandez-en un nouveau
      </a>.
    </p>
  {/if}
</CenteredGrid>
