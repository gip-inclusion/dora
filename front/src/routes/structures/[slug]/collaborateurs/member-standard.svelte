<script lang="ts">
  import UserLineUserFaces from "svelte-remix/UserLineUserFaces.svelte";
  import User2LineUserFaces from "svelte-remix/User2LineUserFaces.svelte";
  import Settings4LineSystem from "svelte-remix/Settings4LineSystem.svelte";
  import Forbid2LineSystem from "svelte-remix/Forbid2LineSystem.svelte";
  import { toast } from "@zerodevx/svelte-toast";

  import { goto } from "$app/navigation";
  import Button from "#lib/components/display/button.svelte";
  import Label from "#lib/components/display/label.svelte";
  import { deleteMember } from "#lib/requests/structures.ts";
  import { refreshUserInfo } from "#lib/utils/auth.ts";

  import Member from "./member.svelte";
  import ModalChangeUser from "./modal-change-user.svelte";

  interface Props {
    member: any;
    onRefresh: any;
    readOnly?: boolean;
    structureSlug: string;
    isMyself: any;
  }

  let {
    member = $bindable(),
    onRefresh,
    readOnly = true,
    structureSlug,
    isMyself,
  }: Props = $props();

  let modalChangeUserIsOpen = $state(false);
  let userLevel = $derived(member.isAdmin ? "Admin" : "Utilisateur");
  let userLevelIcon = $derived(
    member.isAdmin ? User2LineUserFaces : UserLineUserFaces
  );

  async function handleDelete() {
    const confirmText = isMyself
      ? "Quitter la structure\u202f?"
      : `Supprimer l’utilisateur ${member.user.fullName}\u202f?`;

    if (confirm(confirmText)) {
      const result = await deleteMember(member.id);
      if (!result.ok) {
        // ex. : le dernier administrateur ne peut pas quitter la structure
        toast.push(
          result.error?.detail?.message ??
            "La suppression a échoué, veuillez réessayer."
        );
        return;
      }
      if (isMyself) {
        await refreshUserInfo();
        // Force la réactualisation de toute la structure
        goto(`/structures/${structureSlug}`);
      } else {
        await onRefresh();
      }
    }
  }
</script>

<ModalChangeUser bind:isOpen={modalChangeUserIsOpen} bind:member {onRefresh} />
<Member {member} {isMyself} {readOnly}>
  {#snippet label()}
    <div>
      <Label label={userLevel} smallIcon icon={userLevelIcon} />
    </div>
  {/snippet}

  {#snippet actions({ onCloseParent })}
    <div>
      <div class="flex flex-col items-end">
        <Button
          label="Modifier"
          onclick={() => {
            modalChangeUserIsOpen = true;
            onCloseParent();
          }}
          icon={Settings4LineSystem}
          iconOnRight
          small
          noBackground
        />

        <Button
          label={isMyself ? "Quitter la structure" : "Révoquer"}
          onclick={() => {
            handleDelete();
            onCloseParent();
          }}
          icon={Forbid2LineSystem}
          iconOnRight
          small
          noBackground
        />
      </div>
    </div>
  {/snippet}
</Member>
