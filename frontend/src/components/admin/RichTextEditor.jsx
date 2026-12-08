import React, { useEffect, useState } from 'react';
import { useEditor, EditorContent } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import {
  Bold, Italic, Underline, Strikethrough, List, ListOrdered,
  Heading1, Heading2, Heading3, Quote, Link2, Undo2, Redo2, RemoveFormatting,
} from 'lucide-react';

/**
 * Editor de texto rico reutilizavel (TipTap v3) — OxxPharma.
 *
 * Props:
 *  - value: string HTML
 *  - onChange: (html) => void
 *  - minHeight: altura minima em px (default 220)
 *  - placeholder: texto de dica
 */
export default function RichTextEditor({ value = '', onChange, minHeight = 220, placeholder }) {
  const [, setTick] = useState(0);

  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        heading: { levels: [1, 2, 3] },
        link: {
          openOnClick: false,
          HTMLAttributes: { class: 'text-brand-main underline' },
        },
      }),
    ],
    content: value || '',
    onUpdate: ({ editor: ed }) => {
      if (onChange) onChange(ed.getHTML());
      setTick(t => t + 1);
    },
    onSelectionUpdate: () => setTick(t => t + 1),
    editorProps: {
      attributes: {
        class: 'prose prose-sm max-w-none focus:outline-none px-4 py-3 text-txt-primary',
        style: `min-height: ${minHeight}px`,
      },
    },
  });

  useEffect(() => {
    if (!editor || value === undefined) return;
    if (editor.isFocused) return;
    const current = editor.getHTML();
    if (value !== current) {
      try {
        editor.commands.setContent(value || '', { emitUpdate: false });
      } catch {
        // Fallback para compatibilidade de assinatura
        editor.commands.setContent(value || '');
      }
    }
  }, [value, editor]);

  if (!editor) {
    return (
      <div className="border border-border rounded-xl bg-white overflow-hidden">
        <textarea
          value={String(value || '').replace(/<[^>]+>/g, '')}
          onChange={(e) => onChange && onChange(`<p>${e.target.value}</p>`)}
          placeholder={placeholder || 'Escreva seu texto aqui...'}
          style={{ minHeight }}
          className="w-full p-3 text-sm text-txt-primary focus:outline-none resize-y"
        />
      </div>
    );
  }

  const insertLink = () => {
    const prev = editor.getAttributes('link').href;
    const url = window.prompt('URL:', prev || 'https://');
    if (url === null) return;
    if (url === '') {
      editor.chain().focus().extendMarkRange('link').unsetLink().run();
      return;
    }
    editor.chain().focus().extendMarkRange('link').setLink({ href: url }).run();
  };

  const toggleUnderlineSafe = () => {
    if (editor.commands.toggleUnderline) {
      editor.chain().focus().toggleUnderline().run();
    } else if (editor.schema.marks.underline) {
      editor.chain().focus().toggleMark('underline').run();
    }
  };

  const btn = (active, onClick, Icon, title, testId) => (
    <button
      type="button"
      title={title}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
      data-testid={testId}
      className={`p-1.5 rounded transition ${
        active
          ? 'bg-brand-main/15 text-brand-main'
          : 'hover:bg-bg-secondary text-txt-secondary hover:text-txt-primary'
      }`}
    >
      <Icon className="w-4 h-4" />
    </button>
  );

  const isEmpty = !editor.getText().trim();

  return (
    <div className="border border-border rounded-xl bg-white overflow-hidden focus-within:ring-2 focus-within:ring-brand-main/30 focus-within:border-brand-main">
      <div className="flex flex-wrap items-center gap-0.5 px-2 py-1.5 border-b border-border bg-bg-secondary/70">
        {btn(editor.isActive('bold'), () => editor.chain().focus().toggleBold().run(), Bold, 'Negrito (Ctrl+B)', 'rte-bold')}
        {btn(editor.isActive('italic'), () => editor.chain().focus().toggleItalic().run(), Italic, 'Itálico (Ctrl+I)', 'rte-italic')}
        {btn(editor.isActive('underline'), toggleUnderlineSafe, Underline, 'Sublinhado (Ctrl+U)', 'rte-underline')}
        {btn(editor.isActive('strike'), () => editor.chain().focus().toggleStrike().run(), Strikethrough, 'Tachado', 'rte-strike')}
        <div className="w-px h-5 bg-border mx-1" />
        {btn(editor.isActive('heading', { level: 1 }), () => editor.chain().focus().toggleHeading({ level: 1 }).run(), Heading1, 'Título grande (H1)', 'rte-h1')}
        {btn(editor.isActive('heading', { level: 2 }), () => editor.chain().focus().toggleHeading({ level: 2 }).run(), Heading2, 'Subtítulo (H2)', 'rte-h2')}
        {btn(editor.isActive('heading', { level: 3 }), () => editor.chain().focus().toggleHeading({ level: 3 }).run(), Heading3, 'Título 3 (H3)', 'rte-h3')}
        <div className="w-px h-5 bg-border mx-1" />
        {btn(editor.isActive('bulletList'), () => editor.chain().focus().toggleBulletList().run(), List, 'Lista com marcadores', 'rte-ul')}
        {btn(editor.isActive('orderedList'), () => editor.chain().focus().toggleOrderedList().run(), ListOrdered, 'Lista numerada', 'rte-ol')}
        {btn(editor.isActive('blockquote'), () => editor.chain().focus().toggleBlockquote().run(), Quote, 'Citação', 'rte-quote')}
        <div className="w-px h-5 bg-border mx-1" />
        {btn(editor.isActive('link'), insertLink, Link2, 'Inserir/editar link', 'rte-link')}
        {btn(false, () => editor.chain().focus().unsetAllMarks().clearNodes().run(), RemoveFormatting, 'Limpar formatação', 'rte-clear')}
        <div className="ml-auto flex gap-0.5">
          {btn(false, () => editor.chain().focus().undo().run(), Undo2, 'Desfazer', 'rte-undo')}
          {btn(false, () => editor.chain().focus().redo().run(), Redo2, 'Refazer', 'rte-redo')}
        </div>
      </div>

      <div
        className="relative text-sm text-txt-primary cursor-text bg-white"
        style={{ minHeight }}
        onClick={() => {
          if (!editor.isFocused) editor.chain().focus().run();
        }}
        data-testid="rte-editable-area"
      >
        {placeholder && isEmpty && (
          <div className="pointer-events-none absolute top-3 left-4 right-4 text-txt-secondary/50 text-sm select-none">
            {placeholder}
          </div>
        )}
        <EditorContent editor={editor} />
      </div>
    </div>
  );
}
