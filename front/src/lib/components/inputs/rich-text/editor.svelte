<script lang="ts">
  import { onDestroy, onMount, tick } from "svelte";

  import BoldEditor from "svelte-remix/BoldEditor.svelte";
  import H1Editor from "svelte-remix/H1Editor.svelte";
  import H2Editor from "svelte-remix/H2Editor.svelte";
  import ItalicEditor from "svelte-remix/ItalicEditor.svelte";
  import ListUnorderedEditor from "svelte-remix/ListUnorderedEditor.svelte";
  import LinkEditor from "svelte-remix/LinkEditor.svelte";
  import ParagraphEditor from "svelte-remix/ParagraphEditor.svelte";

  import { Editor } from "@tiptap/core";
  import Link from "@tiptap/extension-link";
  import Placeholder from "@tiptap/extension-placeholder";
  import StarterKit from "@tiptap/starter-kit";

  import { htmlToMarkdown } from "#lib/utils/html-to-markdown.ts";
  import { markdownToHTML } from "#lib/utils/markdown.ts";

  import Button from "./button.svelte";
  import Separator from "./separator.svelte";

  interface Props {
    id: string;
    name: string;
    htmlContent?: string;
    initialContent?: string;
    placeholder?: string;
    disabled?: boolean;
    readonly?: boolean;
    ariaDescribedBy?: string;
  }

  let {
    id,
    name,
    // eslint-disable-next-line @typescript-eslint/no-unused-vars -- prop $bindable() : écrite ici, lue par le parent via le binding (faux positif, cf. @typescript-eslint 8.71.1)
    htmlContent = $bindable(""),
    initialContent = "",
    placeholder = "",
    disabled = false,
    readonly = false,
    ariaDescribedBy = "",
  }: Props = $props();

  let element = $state();
  let editor = $state();
  let linkDialogIsOpen = $state(false);
  let linkDialogHref = $state();
  let linkDialogHrefPrev = $state();
  let linkDialogText = $state();
  let linkDialogHasSelection = $state();
  let linkDialogTextInput = $state();
  let linkDialogUrlInput = $state();

  function toString(bool: boolean) {
    return bool ? "true" : "false";
  }

  onMount(() => {
    editor = new Editor({
      element,
      extensions: [
        StarterKit,
        Placeholder.configure({ placeholder }),
        Link.configure({
          HTMLAttributes: { class: "underline" },
          openOnClick: false,
        }),
      ],
      content: markdownToHTML(initialContent),
      injectCSS: false,
      onTransaction: ({ editor: editorInstance }) => {
        // force re-render so `editor.isActive` works as expected
        htmlContent = htmlToMarkdown(editorInstance.getHTML());
      },
      editorProps: {
        attributes: {
          id: name,
          name,
          disabled: toString(disabled),
          readonly: toString(readonly),
          class: `prose bg-white p-s16 whitespace-pre-wrap w-full max-w-none overflow-auto focus:outline-hidden min-h-[160px]`,
        },
      },
    });
  });

  onDestroy(() => {
    if (editor) {
      editor.destroy();
    }
  });

  let linkDialogButtonIsActive = $derived(
    linkDialogHref !== linkDialogHrefPrev &&
      !(linkDialogHref === "" && linkDialogHrefPrev === undefined) &&
      (linkDialogHasSelection || linkDialogText)
  );

  let linkDialogButtontext = $derived.by(() => {
    if (!linkDialogHrefPrev) {
      return "Ajouter le lien";
    }
    if (!linkDialogHref) {
      return "Supprimer le lien";
    }
    return "Modifier le lien";
  });

  export function updateValue(value) {
    editor.commands.setContent(markdownToHTML(value));
  }

  async function linkDialogOpen() {
    linkDialogHref = linkDialogHrefPrev = editor.getAttributes("link").href;
    linkDialogHasSelection = !editor.state.selection.empty;
    linkDialogIsOpen = true;

    await tick();

    if (linkDialogHasSelection) {
      linkDialogUrlInput.focus();
    } else {
      linkDialogTextInput.focus();
    }
  }

  function linkDialogClose() {
    linkDialogIsOpen = false;
  }

  function linkDialogToggle() {
    if (linkDialogIsOpen) {
      linkDialogClose();
    } else {
      linkDialogOpen();
    }
  }

  function setLink() {
    if (linkDialogHref === "") {
      editor.chain().focus().extendMarkRange("link").unsetLink().run();
    } else if (!editor.state.selection.empty) {
      editor
        .chain()
        .focus()
        .extendMarkRange("link")
        .setLink({ href: linkDialogHref })
        .run();
    } else {
      editor
        .chain()
        .focus()
        .insertContent(` ${linkDialogText}`)
        .setTextSelection({
          from: editor.state.selection.from + 1,
          to: editor.state.selection.from + 1 + linkDialogText.length,
        })
        .extendMarkRange("link")
        .setLink({ href: linkDialogHref })
        .run();
    }

    linkDialogIsOpen = false;
  }
</script>

<div class="border-gray-03 flex w-full flex-col border">
  {#if editor}
    <div class="gap-s8 bg-gray-03 p-s12 flex flex-row items-center">
      <Button
        onclick={() => editor.chain().focus().toggleBold().run()}
        active={editor.isActive("bold")}
        icon={BoldEditor}
        label="Gras"
      />

      <Button
        onclick={() => editor.chain().focus().toggleItalic().run()}
        active={editor.isActive("italic")}
        icon={ItalicEditor}
        label="Italique"
      />

      <Separator />

      <Button
        onclick={() => editor.chain().focus().setParagraph().run()}
        active={editor.isActive("paragraph")}
        icon={ParagraphEditor}
        label="Paragraphe"
      />

      <Button
        onclick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}
        active={editor.isActive("heading", { level: 1 })}
        icon={H1Editor}
        label="Titre de niveau 1"
      />

      <Button
        onclick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
        active={editor.isActive("heading", { level: 2 })}
        icon={H2Editor}
        label="Titre de niveau 2"
      />

      <Separator />

      <Button
        onclick={() => editor.chain().focus().toggleBulletList().run()}
        active={editor.isActive("bulletList")}
        icon={ListUnorderedEditor}
        label="Liste à puces"
      />

      <Separator />

      <Button
        onclick={linkDialogToggle}
        active={editor.isActive("link")}
        icon={LinkEditor}
        label="Lien"
      />
    </div>
  {/if}
  <div class="relative">
    {#if linkDialogIsOpen}
      <div class="inset-x-s0 gap-s12 bg-gray-01 p-s12 absolute flex">
        {#if !linkDialogHasSelection}
          <input
            bind:this={linkDialogTextInput}
            type="text"
            placeholder="lien"
            class="px-s8 py-s4 flex-1"
            bind:value={linkDialogText}
          />
        {/if}
        <input
          bind:this={linkDialogUrlInput}
          type="text"
          placeholder="https://example.com"
          class="px-s8 py-s4 flex-1"
          bind:value={linkDialogHref}
        />
        <button
          class="border-gray-text px-s8 py-s4 text-f12 hover:bg-gray-text disabled:border-gray-03 disabled:bg-gray-01 disabled:text-gray-03 rounded-lg border font-bold hover:text-white"
          onclick={setLink}
          disabled={!linkDialogButtonIsActive}
        >
          {linkDialogButtontext}
        </button>
        <button
          class="border-gray-text px-s8 py-s4 text-f12 hover:bg-gray-text rounded-lg border font-bold hover:text-white"
          onclick={linkDialogClose}
        >
          Annuler
        </button>
      </div>
    {/if}
    <div {id} aria-describedby={ariaDescribedBy} bind:this={element}></div>
  </div>
</div>

<style lang="postcss">
  @reference "../../../../app.css";

  :global(.ProseMirror p.is-editor-empty:first-child::before) {
    content: attr(data-placeholder);

    @apply h-s0 text-gray-text-alt2 pointer-events-none float-left;
  }
</style>
