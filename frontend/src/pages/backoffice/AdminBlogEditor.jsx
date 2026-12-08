import React, { useEffect, useState, useMemo, useCallback } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft, Save, Eye, Upload, Loader2, Trash2, Plus, ArrowUp, ArrowDown, Copy,
  Heading, AlignLeft, Image as ImageIcon, Columns, LayoutGrid, Quote, Lightbulb,
  ListChecks, Video, Megaphone, ShoppingBag, HelpCircle, Minus, Code2, Sparkles,
  Search, CheckCircle2, AlertTriangle, XCircle, Globe, Tag, X
} from 'lucide-react';
import { api } from '../../lib/api';
import { Button } from '../../components/ui/Button';
import RichTextEditor from '../../components/admin/RichTextEditor';
import BlogBlockRenderer from '../../components/blog/BlogBlockRenderer';
import { optimizeImageFile } from '../../lib/imageOptimizer';
import { useAuth } from '../../contexts/AuthContext';
import { toast } from 'sonner';

function genBlockId() {
  return 'blk_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
}

function slugifyLocal(s) {
  return String(s || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/(^-|-$)/g, '')
    .slice(0, 120);
}

function stripTags(htmlStr) {
  return String(htmlStr || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

const BLOCK_CATALOG = [
  { type: 'heading', label: 'Título (H1-H4)', icon: Heading, color: 'text-orange-600' },
  { type: 'paragraph', label: 'Texto / Corpo', icon: AlignLeft, color: 'text-gray-700' },
  { type: 'image', label: 'Imagem (WebP)', icon: ImageIcon, color: 'text-emerald-600' },
  { type: 'columns', label: 'Colunas (2/3)', icon: Columns, color: 'text-indigo-600' },
  { type: 'gallery', label: 'Galeria', icon: LayoutGrid, color: 'text-teal-600' },
  { type: 'quote', label: 'Citação', icon: Quote, color: 'text-amber-600' },
  { type: 'callout', label: 'Destaque / Dica', icon: Lightbulb, color: 'text-yellow-600' },
  { type: 'list', label: 'Lista / Check', icon: ListChecks, color: 'text-sky-600' },
  { type: 'video', label: 'Vídeo', icon: Video, color: 'text-red-600' },
  { type: 'cta', label: 'Banner CTA', icon: Megaphone, color: 'text-brand-main' },
  { type: 'product_showcase', label: 'Produtos Loja', icon: ShoppingBag, color: 'text-purple-600' },
  { type: 'faq', label: 'FAQ (SEO)', icon: HelpCircle, color: 'text-blue-600' },
  { type: 'divider', label: 'Divisor', icon: Minus, color: 'text-gray-500' },
  { type: 'html', label: 'HTML Livre', icon: Code2, color: 'text-slate-700' },
];

function createEmptyBlock(type) {
  const id = genBlockId();
  switch (type) {
    case 'heading':
      return { id, type, data: { level: 2, text: '', align: 'left' } };
    case 'paragraph':
      return { id, type, data: { html: '' } };
    case 'image':
      return { id, type, data: { url: '', alt: '', caption: '', width: 'normal', link: '' } };
    case 'columns':
      return {
        id,
        type,
        data: {
          layout: '50-50',
          columns: [
            { title: '', image: '', image_alt: '', caption: '', html: '' },
            { title: '', image: '', image_alt: '', caption: '', html: '' },
          ],
        },
      };
    case 'gallery':
      return { id, type, data: { columns: 3, images: [] } };
    case 'quote':
      return { id, type, data: { text: '', author: '' } };
    case 'callout':
      return { id, type, data: { variant: 'tip', title: 'Dica importante', text: '' } };
    case 'list':
      return { id, type, data: { style: 'check', items: [''] } };
    case 'video':
      return { id, type, data: { url: '', caption: '' } };
    case 'cta':
      return { id, type, data: { title: 'Conheça nossos produtos', text: 'Fórmulas desenvolvidas com qualidade farmacêutica.', button_text: 'Ver loja', button_url: '/produtos' } };
    case 'product_showcase':
      return { id, type, data: { title: 'Produtos recomendados neste artigo', product_ids: [] } };
    case 'faq':
      return { id, type, data: { title: 'Perguntas Frequentes', items: [{ question: '', answer: '' }] } };
    case 'divider':
      return { id, type, data: {} };
    case 'html':
      return { id, type, data: { code: '' } };
    default:
      return { id, type: 'paragraph', data: { html: '' } };
  }
}

export default function AdminBlogEditor() {
  const { postId } = useParams();
  const isEdit = Boolean(postId);
  const navigate = useNavigate();
  const { user } = useAuth();

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [previewMode, setPreviewMode] = useState(false);

  const [categories, setCategories] = useState([]);
  const [storeProducts, setStoreProducts] = useState([]);
  const [newCatName, setNewCatName] = useState('');
  const [tagInput, setTagInput] = useState('');
  const [uploadingCover, setUploadingCover] = useState(false);

  const [form, setForm] = useState({
    title: '',
    slug: '',
    subtitle: '',
    excerpt: '',
    featured_image: '',
    featured_image_alt: '',
    featured_image_caption: '',
    blocks: [createEmptyBlock('paragraph')],
    category_id: '',
    tags: [],
    author_name: user?.name || 'Equipe OxxPharma',
    author_bio: 'Equipe editorial e farmacêutica OxxPharma.',
    status: 'draft',
    scheduled_for: '',
    featured: false,
    pinned: false,
    allow_comments: true,
    focus_keyword: '',
    seo_title: '',
    seo_description: '',
    seo_keywords: '',
    canonical_url: '',
    og_image: '',
    noindex: false,
    schema_type: 'BlogPosting',
  });

  const loadInitial = useCallback(async () => {
    setLoading(true);
    try {
      const [catsRes, prodsRes] = await Promise.all([
        api.get('/api/admin/blog/categories').catch(() => ({ categories: [] })),
        api.get('/api/admin/products?limit=250').catch(() => api.get('/api/products?limit=250')).catch(() => ({ products: [] })),
      ]);
      setCategories(catsRes.categories || []);
      setStoreProducts(prodsRes.products || []);

      if (isEdit) {
        const res = await api.get(`/api/admin/blog/posts/${postId}`);
        const p = res.post;
        if (p) {
          setForm({
            title: p.title || '',
            slug: p.slug || '',
            subtitle: p.subtitle || '',
            excerpt: p.excerpt || '',
            featured_image: p.featured_image || '',
            featured_image_alt: p.featured_image_alt || '',
            featured_image_caption: p.featured_image_caption || '',
            blocks: Array.isArray(p.blocks) && p.blocks.length ? p.blocks : [createEmptyBlock('paragraph')],
            category_id: p.category_id || '',
            tags: Array.isArray(p.tags) ? p.tags : [],
            author_name: p.author_name || user?.name || 'Equipe OxxPharma',
            author_bio: p.author_bio || '',
            status: p.status || 'draft',
            scheduled_for: p.scheduled_for ? p.scheduled_for.slice(0, 16) : '',
            featured: Boolean(p.featured),
            pinned: Boolean(p.pinned),
            allow_comments: p.allow_comments !== false,
            focus_keyword: p.focus_keyword || '',
            seo_title: p.seo_title || '',
            seo_description: p.seo_description || '',
            seo_keywords: p.seo_keywords || '',
            canonical_url: p.canonical_url || '',
            og_image: p.og_image || '',
            noindex: Boolean(p.noindex),
            schema_type: p.schema_type || 'BlogPosting',
          });
        }
      }
    } catch (e) {
      toast.error(e.message || 'Erro ao carregar editor');
      if (isEdit) navigate('/backoffice/blog');
    } finally {
      setLoading(false);
    }
  }, [isEdit, postId, navigate, user?.name]);

  useEffect(() => { loadInitial(); }, [loadInitial]);

  // Otimizador de imagem WebP compartilhado do site
  const optimizeAndRead = async (file, opts = {}) => {
    if (!file) return null;
    if (file.size > 12 * 1024 * 1024) {
      toast.error('A imagem deve ter no máximo 12MB.');
      return null;
    }
    const res = await optimizeImageFile(file, {
      maxWidth: opts.maxWidth || 1600,
      maxHeight: opts.maxHeight || 1200,
      quality: opts.quality || 0.84,
    });
    toast.success(`Imagem otimizada em ${res.savedPercent}% (${res.readableOriginal} → ${res.readableOptimized} WebP)`);
    return res.dataUrl;
  };

  const uploadCover = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingCover(true);
    try {
      const dataUrl = await optimizeAndRead(file, { maxWidth: 1600, maxHeight: 1000 });
      if (dataUrl) {
        setForm(f => ({
          ...f,
          featured_image: dataUrl,
          featured_image_alt: f.featured_image_alt || f.title || '',
        }));
      }
    } catch {
      toast.error('Erro ao otimizar imagem destacada');
    } finally {
      setUploadingCover(false);
      e.target.value = '';
    }
  };

  // Manipuladores de Blocos Gutenberg
  const addBlock = (type, atIndex = null) => {
    const nb = createEmptyBlock(type);
    setForm(f => {
      const next = [...(f.blocks || [])];
      if (atIndex === null || atIndex >= next.length) next.push(nb);
      else next.splice(atIndex + 1, 0, nb);
      return { ...f, blocks: next };
    });
  };

  const updateBlockData = (idx, patch) => {
    setForm(f => {
      const next = [...f.blocks];
      next[idx] = { ...next[idx], data: { ...(next[idx].data || {}), ...patch } };
      return { ...f, blocks: next };
    });
  };

  const moveBlock = (idx, dir) => {
    setForm(f => {
      const target = idx + dir;
      if (target < 0 || target >= f.blocks.length) return f;
      const next = [...f.blocks];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return { ...f, blocks: next };
    });
  };

  const duplicateBlock = (idx) => {
    setForm(f => {
      const next = [...f.blocks];
      const cloned = JSON.parse(JSON.stringify(next[idx]));
      cloned.id = genBlockId();
      next.splice(idx + 1, 0, cloned);
      return { ...f, blocks: next };
    });
  };

  const removeBlock = (idx) => {
    setForm(f => {
      const next = f.blocks.filter((_, i) => i !== idx);
      return { ...f, blocks: next.length ? next : [createEmptyBlock('paragraph')] };
    });
  };

  // Criar categoria rápida na sidebar
  const quickCreateCategory = async () => {
    const name = newCatName.trim();
    if (!name) return;
    try {
      const r = await api.post('/api/admin/blog/categories', { name });
      const created = r.category;
      if (created) {
        setCategories(prev => [...prev, created]);
        setForm(f => ({ ...f, category_id: created.category_id }));
        setNewCatName('');
        toast.success(`Categoria "${name}" criada!`);
      }
    } catch (e) { toast.error(e.message); }
  };

  // Tags
  const addTag = () => {
    const raw = tagInput.trim().toLowerCase();
    if (!raw) return;
    const parts = raw.split(',').map(x => x.trim()).filter(Boolean);
    setForm(f => {
      const set = new Set(f.tags || []);
      parts.forEach(p => set.add(p));
      return { ...f, tags: [...set] };
    });
    setTagInput('');
  };

  // Análise de SEO em tempo real (Estilo Yoast/RankMath)
  const seoAnalysis = useMemo(() => {
    const plainParts = [form.title, form.subtitle];
    let hasH2OrH3 = false;
    let hasImageWithoutAlt = false;
    let imageCount = form.featured_image ? 1 : 0;

    if (form.featured_image && !form.featured_image_alt?.trim()) hasImageWithoutAlt = true;

    for (const blk of (form.blocks || [])) {
      const d = blk.data || {};
      if (blk.type === 'heading') {
        plainParts.push(d.text || '');
        if (Number(d.level) === 2 || Number(d.level) === 3) hasH2OrH3 = true;
      } else if (blk.type === 'paragraph') {
        plainParts.push(stripTags(d.html));
        if (/<h[23]\b/i.test(d.html || '')) hasH2OrH3 = true;
      } else if (blk.type === 'columns') {
        for (const c of (d.columns || [])) {
          plainParts.push(c.title || '', stripTags(c.html));
          if (c.image) {
            imageCount += 1;
            if (!c.image_alt?.trim()) hasImageWithoutAlt = true;
          }
        }
      } else if (blk.type === 'image') {
        if (d.url) {
          imageCount += 1;
          if (!d.alt?.trim()) hasImageWithoutAlt = true;
        }
        plainParts.push(d.caption || '');
      } else if (blk.type === 'quote') {
        plainParts.push(d.text || '');
      } else if (blk.type === 'callout') {
        plainParts.push(d.title || '', d.text || '');
      } else if (blk.type === 'list') {
        plainParts.push((d.items || []).join(' '));
      } else if (blk.type === 'faq') {
        (d.items || []).forEach(i => plainParts.push(i.question || '', i.answer || ''));
      }
    }

    const fullText = plainParts.join(' ').trim();
    const wordCount = fullText ? fullText.split(/\s+/).filter(Boolean).length : 0;
    const readingMin = Math.max(1, Math.ceil(wordCount / 200));

    const kw = (form.focus_keyword || '').trim().toLowerCase();
    const effectiveTitle = (form.seo_title || form.title || '').trim();
    const effectiveDesc = (form.seo_description || form.excerpt || '').trim();
    const effectiveSlug = (form.slug || slugifyLocal(form.title)).trim();

    const checks = [
      {
        label: 'Título SEO entre 35 e 65 caracteres',
        ok: effectiveTitle.length >= 35 && effectiveTitle.length <= 65,
        warn: effectiveTitle.length > 0 && (effectiveTitle.length < 35 || effectiveTitle.length > 65),
        detail: `${effectiveTitle.length} caracteres`,
      },
      {
        label: 'Meta descrição entre 110 e 160 caracteres',
        ok: effectiveDesc.length >= 110 && effectiveDesc.length <= 160,
        warn: effectiveDesc.length > 0 && (effectiveDesc.length < 110 || effectiveDesc.length > 160),
        detail: `${effectiveDesc.length} caracteres`,
      },
      {
        label: 'Estrutura com subtítulos (H2 / H3)',
        ok: hasH2OrH3,
        warn: false,
        detail: hasH2OrH3 ? 'Ótima hierarquia para o Google' : 'Adicione blocos de Título H2 ou H3',
      },
      {
        label: 'Conteúdo aprofundado (mín. 300 palavras)',
        ok: wordCount >= 300,
        warn: wordCount >= 120 && wordCount < 300,
        detail: `${wordCount} palavras (~${readingMin} min)`,
      },
      {
        label: 'Imagem destacada e texto alternativo (ALT)',
        ok: Boolean(form.featured_image) && !hasImageWithoutAlt,
        warn: Boolean(form.featured_image) && hasImageWithoutAlt,
        detail: !form.featured_image ? 'Adicione uma capa WebP' : hasImageWithoutAlt ? 'Preencha o campo ALT das imagens' : `${imageCount} imagem(ns) com ALT`,
      },
      {
        label: 'Palavra-chave foco no título, URL e texto',
        ok: Boolean(kw) && effectiveTitle.toLowerCase().includes(kw) && fullText.toLowerCase().includes(kw),
        warn: Boolean(kw),
        detail: !kw ? 'Defina uma palavra-chave foco' : (effectiveTitle.toLowerCase().includes(kw) ? 'Presente no título e conteúdo' : 'Inclua a palavra-chave no título SEO'),
      },
      {
        label: 'Categoria e Tags definidas',
        ok: Boolean(form.category_id) && (form.tags || []).length > 0,
        warn: Boolean(form.category_id) || (form.tags || []).length > 0,
        detail: `${form.category_id ? 'Com categoria' : 'Sem categoria'} · ${(form.tags || []).length} tag(s)`,
      },
    ];

    let score = 0;
    checks.forEach(c => {
      if (c.ok) score += 100 / checks.length;
      else if (c.warn) score += 50 / checks.length;
    });
    return {
      score: Math.round(score),
      wordCount,
      readingMin,
      effectiveTitle: effectiveTitle || 'Título do seu artigo | Blog OxxPharma',
      effectiveDesc: effectiveDesc || 'Resumo que aparecerá nos resultados de busca do Google...',
      effectiveSlug: effectiveSlug || 'meu-artigo',
      checks,
    };
  }, [form]);

  const autoGenerateSeo = () => {
    const firstPara = (form.blocks || []).find(b => b.type === 'paragraph' && b.data?.html);
    const plainIntro = stripTags(firstPara?.data?.html || form.excerpt || form.subtitle || '');
    const autoSlug = slugifyLocal(form.title);
    const autoTitle = form.title ? `${form.title} | Blog OxxPharma`.slice(0, 65) : '';
    const autoDesc = (form.excerpt || plainIntro || `Leia "${form.title}" no Blog oficial da OxxPharma.`).slice(0, 158);
    const autoKws = [form.focus_keyword, ...(form.tags || []), 'oxxpharma', 'blog'].filter(Boolean).join(', ');
    setForm(f => ({
      ...f,
      slug: f.slug || autoSlug,
      seo_title: autoTitle || f.seo_title,
      seo_description: autoDesc || f.seo_description,
      seo_keywords: autoKws || f.seo_keywords,
      excerpt: f.excerpt || plainIntro.slice(0, 220),
    }));
    toast.success('Campos de SEO preenchidos automaticamente!');
  };

  const productsMapPreview = useMemo(() => {
    const m = {};
    storeProducts.forEach(p => { m[p.product_id] = p; });
    return m;
  }, [storeProducts]);

  const savePost = async (overrideStatus = null) => {
    if (!form.title.trim()) {
      toast.error('Digite o título do artigo antes de salvar.');
      return;
    }
    setSaving(true);
    try {
      const targetStatus = overrideStatus || form.status || 'draft';
      const payload = {
        ...form,
        status: targetStatus,
        slug: form.slug.trim() || slugifyLocal(form.title),
        scheduled_for: targetStatus === 'scheduled' && form.scheduled_for ? new Date(form.scheduled_for).toISOString() : null,
      };
      let res;
      if (isEdit) {
        res = await api.put(`/api/admin/blog/posts/${postId}`, payload);
        toast.success(targetStatus === 'published' ? 'Artigo publicado e atualizado!' : 'Alterações salvas!');
      } else {
        res = await api.post('/api/admin/blog/posts', payload);
        toast.success(targetStatus === 'published' ? 'Artigo publicado com sucesso!' : 'Rascunho criado!');
      }
      const saved = res.post;
      if (saved) {
        setForm(f => ({ ...f, status: saved.status, slug: saved.slug }));
        if (!isEdit && saved.post_id) {
          navigate(`/backoffice/blog/${saved.post_id}`, { replace: true });
        }
      }
    } catch (e) {
      toast.error(e.message || 'Erro ao salvar artigo');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return <div className="p-16 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>;
  }

  return (
    <div className="max-w-7xl mx-auto pb-24" data-testid="admin-blog-editor">
      {/* Sticky Topbar estilo WordPress */}
      <div className="sticky top-0 z-20 bg-bg-secondary/95 backdrop-blur-sm py-3 mb-5 border-b border-border flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => navigate('/backoffice/blog')}
            className="p-2 rounded-xl bg-white border border-border hover:bg-bg-secondary"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="font-heading font-black text-lg text-txt-primary leading-tight">
              {isEdit ? 'Editar Artigo' : 'Novo Artigo do Blog'}
            </div>
            <div className="text-xs text-txt-secondary flex items-center gap-2">
              <span>{seoAnalysis.wordCount} palavras · {seoAnalysis.readingMin} min leitura</span>
              <span>·</span>
              <span className={`font-bold ${seoAnalysis.score >= 80 ? 'text-emerald-600' : seoAnalysis.score >= 50 ? 'text-amber-600' : 'text-red-500'}`}>
                SEO: {seoAnalysis.score}/100
              </span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setPreviewMode(p => !p)}
            className={`px-3.5 py-2 rounded-xl border text-xs font-bold inline-flex items-center gap-1.5 transition ${
              previewMode ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-white border-border text-txt-primary hover:bg-bg-secondary'
            }`}
          >
            <Eye className="w-4 h-4" /> {previewMode ? 'Voltar ao Editor' : 'Pré-visualizar'}
          </button>
          {isEdit && form.slug && (
            <a
              href={`/blog/${form.slug}?preview=true`}
              target="_blank"
              rel="noreferrer"
              className="px-3 py-2 rounded-xl border border-border bg-white hover:bg-bg-secondary text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <Globe className="w-3.5 h-3.5 text-sky-600" /> Abrir na loja
            </a>
          )}
          <Button type="button" variant="outline" size="sm" loading={saving} onClick={() => savePost('draft')}>
            Salvar Rascunho
          </Button>
          <Button type="button" size="sm" loading={saving} onClick={() => savePost(form.status === 'scheduled' ? 'scheduled' : 'published')} data-testid="blog-publish-btn">
            <Save className="w-4 h-4" /> {form.status === 'published' ? 'Atualizar' : form.status === 'scheduled' ? 'Agendar' : 'Publicar'}
          </Button>
        </div>
      </div>

      {/* MODO PRÉ-VISUALIZAÇÃO AO VIVO */}
      {previewMode ? (
        <div className="max-w-4xl mx-auto bg-white rounded-2xl border border-border p-6 md:p-10 shadow-sm space-y-6">
          <div className="text-xs font-bold uppercase tracking-wider text-brand-main">Pré-visualização do Artigo</div>
          <h1 className="font-heading font-black text-3xl md:text-4xl text-txt-primary leading-tight">
            {form.title || 'Sem título'}
          </h1>
          {form.subtitle && <p className="text-lg text-txt-secondary">{form.subtitle}</p>}
          {form.featured_image && (
            <figure>
              <img src={form.featured_image} alt={form.featured_image_alt || form.title} className="w-full max-h-[460px] object-cover rounded-2xl" />
              {form.featured_image_caption && <figcaption className="text-xs text-txt-secondary text-center mt-2 italic">{form.featured_image_caption}</figcaption>}
            </figure>
          )}
          <BlogBlockRenderer blocks={form.blocks} productsMap={productsMapPreview} />
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* COLUNA PRINCIPAL: CANVAS GUTENBERG + SEO */}
          <div className="lg:col-span-8 space-y-5">
            {/* Título H1 + Permalink + Subtítulo */}
            <div className="bg-white rounded-2xl border border-border p-5 space-y-3 shadow-xs">
              <div>
                <label className="text-[11px] font-bold uppercase tracking-wider text-txt-secondary block mb-1">
                  Título principal do artigo (H1) *
                </label>
                <input
                  type="text"
                  value={form.title}
                  onChange={e => {
                    const val = e.target.value;
                    setForm(f => ({
                      ...f,
                      title: val,
                      slug: (!isEdit && (!f.slug || f.slug === slugifyLocal(f.title))) ? slugifyLocal(val) : f.slug,
                    }));
                  }}
                  placeholder="Digite o título do seu artigo aqui..."
                  className="w-full text-2xl md:text-3xl font-heading font-black text-txt-primary border-0 border-b border-border/80 pb-2 focus:outline-none focus:border-brand-main bg-transparent"
                  data-testid="blog-title-input"
                />
              </div>

              {/* Permalink / Slug */}
              <div className="flex items-center gap-2 text-xs bg-bg-secondary/60 px-3 py-1.5 rounded-lg">
                <Globe className="w-3.5 h-3.5 text-txt-secondary shrink-0" />
                <span className="text-txt-secondary shrink-0">Permalink:</span>
                <span className="font-mono text-txt-secondary shrink-0">/blog/</span>
                <input
                  type="text"
                  value={form.slug}
                  onChange={e => setForm(f => ({ ...f, slug: slugifyLocal(e.target.value) }))}
                  placeholder="url-amigavel-do-artigo"
                  className="flex-1 bg-transparent font-mono font-semibold text-brand-main focus:outline-none"
                  data-testid="blog-slug-input"
                />
              </div>

              <div>
                <input
                  type="text"
                  value={form.subtitle}
                  onChange={e => setForm(f => ({ ...f, subtitle: e.target.value }))}
                  placeholder="Subtítulo / linha fina do artigo (opcional)..."
                  className="w-full text-sm text-txt-secondary border border-border/70 rounded-xl px-3 py-2 focus:outline-none focus:border-brand-main"
                />
              </div>
            </div>

            {/* Paleta de Blocos Gutenberg */}
            <div className="bg-white rounded-2xl border border-border p-4 shadow-xs">
              <div className="text-xs font-bold uppercase tracking-wider text-txt-secondary mb-2.5 flex items-center gap-1.5">
                <Plus className="w-3.5 h-3.5 text-brand-main" /> Adicionar Bloco ao Artigo
              </div>
              <div className="flex flex-wrap gap-1.5">
                {BLOCK_CATALOG.map(b => (
                  <button
                    key={b.type}
                    type="button"
                    onClick={() => addBlock(b.type)}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-border bg-bg-secondary/40 hover:bg-brand-light hover:border-brand-main/40 text-xs font-semibold text-txt-primary transition"
                    data-testid={`add-block-${b.type}`}
                  >
                    <b.icon className={`w-3.5 h-3.5 ${b.color}`} />
                    {b.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Lista de Blocos Editáveis */}
            <div className="space-y-4">
              {(form.blocks || []).map((blk, idx) => {
                const meta = BLOCK_CATALOG.find(b => b.type === blk.type) || { label: blk.type, icon: AlignLeft, color: 'text-gray-600' };
                const Icon = meta.icon;
                return (
                  <div key={blk.id || idx} className="bg-white rounded-2xl border border-border shadow-xs overflow-hidden">
                    {/* Cabeçalho do Bloco */}
                    <div className="px-4 py-2 bg-bg-secondary/60 border-b border-border flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-bold text-txt-primary">
                        <Icon className={`w-3.5 h-3.5 ${meta.color}`} />
                        <span>{meta.label}</span>
                        <span className="text-[10px] font-normal text-txt-secondary">#{idx + 1}</span>
                      </div>
                      <div className="flex items-center gap-1">
                        <button type="button" disabled={idx === 0} onClick={() => moveBlock(idx, -1)} className="p-1 rounded hover:bg-white disabled:opacity-30" title="Mover para cima">
                          <ArrowUp className="w-3.5 h-3.5" />
                        </button>
                        <button type="button" disabled={idx === form.blocks.length - 1} onClick={() => moveBlock(idx, 1)} className="p-1 rounded hover:bg-white disabled:opacity-30" title="Mover para baixo">
                          <ArrowDown className="w-3.5 h-3.5" />
                        </button>
                        <button type="button" onClick={() => duplicateBlock(idx)} className="p-1 rounded hover:bg-white" title="Duplicar bloco">
                          <Copy className="w-3.5 h-3.5" />
                        </button>
                        <button type="button" onClick={() => removeBlock(idx)} className="p-1 rounded hover:bg-red-50 text-red-500" title="Remover bloco">
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Corpo do Bloco */}
                    <div className="p-4">
                      <BlockEditorBody
                        block={blk}
                        onChange={(patch) => updateBlockData(idx, patch)}
                        optimizeAndRead={optimizeAndRead}
                        storeProducts={storeProducts}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            {/* PAINEL DE SEO ESTILO YOAST / RANKMATH */}
            <div className="bg-white rounded-2xl border border-border p-5 space-y-4 shadow-xs" data-testid="blog-seo-panel">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                <div className="flex items-center gap-2">
                  <Search className="w-5 h-5 text-brand-main" />
                  <div>
                    <h2 className="font-heading font-black text-base text-txt-primary">SEO & Indexação no Google</h2>
                    <p className="text-xs text-txt-secondary">Configure título, meta descrição, palavra-chave foco e Schema.org para ranquear no Google.</p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`px-3 py-1 rounded-full text-xs font-black ${
                    seoAnalysis.score >= 80 ? 'bg-emerald-100 text-emerald-800' :
                    seoAnalysis.score >= 50 ? 'bg-amber-100 text-amber-800' : 'bg-red-100 text-red-700'
                  }`}>
                    Nota SEO: {seoAnalysis.score}/100
                  </span>
                  <Button type="button" size="sm" variant="outline" onClick={autoGenerateSeo}>
                    <Sparkles className="w-3.5 h-3.5" /> Auto-preencher SEO
                  </Button>
                </div>
              </div>

              {/* Preview do Google SERP */}
              <div className="p-4 rounded-xl bg-gray-50 border border-border space-y-1">
                <div className="text-[11px] font-bold uppercase tracking-wider text-txt-secondary mb-1">Prévia no Google</div>
                <div className="text-xs text-emerald-800 font-mono truncate">
                  https://oxxpharma.com.br/blog/{seoAnalysis.effectiveSlug}
                </div>
                <div className="text-lg text-[#1a0dab] font-medium leading-snug line-clamp-1">
                  {seoAnalysis.effectiveTitle}
                </div>
                <div className="text-xs text-gray-600 line-clamp-2 leading-relaxed">
                  {seoAnalysis.effectiveDesc}
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold block mb-1">Palavra-chave foco (Focus Keyword)</label>
                  <input
                    type="text"
                    value={form.focus_keyword}
                    onChange={e => setForm(f => ({ ...f, focus_keyword: e.target.value }))}
                    placeholder="Ex: óleo ozonizado benefícios"
                    className="w-full px-3 py-2 border border-border rounded-xl text-sm"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold block mb-1">Tipo de Schema (JSON-LD)</label>
                  <select
                    value={form.schema_type}
                    onChange={e => setForm(f => ({ ...f, schema_type: e.target.value }))}
                    className="w-full px-3 py-2 border border-border rounded-xl text-sm bg-white"
                  >
                    <option value="BlogPosting">BlogPosting (Artigo de Blog — Recomendado)</option>
                    <option value="Article">Article (Artigo Geral / Científico)</option>
                    <option value="NewsArticle">NewsArticle (Notícia / Novidade)</option>
                    <option value="HowTo">HowTo (Guia / Passo a Passo)</option>
                  </select>
                </div>
              </div>

              <div>
                <div className="flex justify-between text-xs font-bold mb-1">
                  <label>SEO Title (Título para o Google)</label>
                  <span className={(form.seo_title || '').length > 65 ? 'text-red-500' : 'text-txt-secondary'}>
                    {(form.seo_title || '').length}/65
                  </span>
                </div>
                <input
                  type="text"
                  value={form.seo_title}
                  onChange={e => setForm(f => ({ ...f, seo_title: e.target.value }))}
                  placeholder="Título otimizado para cliques no Google..."
                  className="w-full px-3 py-2 border border-border rounded-xl text-sm"
                />
              </div>

              <div>
                <div className="flex justify-between text-xs font-bold mb-1">
                  <label>Meta Description (Resumo para o Google)</label>
                  <span className={(form.seo_description || '').length > 160 ? 'text-red-500' : 'text-txt-secondary'}>
                    {(form.seo_description || '').length}/160
                  </span>
                </div>
                <textarea
                  rows={2}
                  value={form.seo_description}
                  onChange={e => setForm(f => ({ ...f, seo_description: e.target.value }))}
                  placeholder="Descrição atrativa com sua palavra-chave principal (110 a 160 caracteres)..."
                  className="w-full px-3 py-2 border border-border rounded-xl text-sm"
                />
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold block mb-1">Palavras-chave (separadas por vírgula)</label>
                  <input
                    type="text"
                    value={form.seo_keywords}
                    onChange={e => setForm(f => ({ ...f, seo_keywords: e.target.value }))}
                    placeholder="ozonioterapia, pele, saúde, oxxpharma"
                    className="w-full px-3 py-2 border border-border rounded-xl text-sm"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold block mb-1">URL Canônica (opcional)</label>
                  <input
                    type="text"
                    value={form.canonical_url}
                    onChange={e => setForm(f => ({ ...f, canonical_url: e.target.value }))}
                    placeholder="/blog/slug-do-artigo"
                    className="w-full px-3 py-2 border border-border rounded-xl text-sm font-mono"
                  />
                </div>
              </div>

              <label className="flex items-center gap-2 text-xs text-txt-secondary cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.noindex}
                  onChange={e => setForm(f => ({ ...f, noindex: e.target.checked }))}
                />
                <span>Não indexar no Google (`noindex`) — marque apenas para artigos internos ou restritos</span>
              </label>

              {/* Checklist de SEO */}
              <div className="pt-3 border-t border-border space-y-1.5">
                <div className="text-xs font-bold text-txt-primary mb-1">Checklist de Otimização SEO</div>
                {seoAnalysis.checks.map((c, i) => (
                  <div key={i} className="flex items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2">
                      {c.ok ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                      ) : c.warn ? (
                        <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0" />
                      ) : (
                        <XCircle className="w-4 h-4 text-red-400 shrink-0" />
                      )}
                      <span className="text-txt-primary">{c.label}</span>
                    </div>
                    <span className="text-[11px] text-txt-secondary shrink-0">{c.detail}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* SIDEBAR DIREITA: CONFIGURAÇÕES DO POST (ESTILO WORDPRESS) */}
          <div className="lg:col-span-4 space-y-4">
            {/* Publicação */}
            <div className="bg-white rounded-2xl border border-border p-4 space-y-3 shadow-xs">
              <div className="font-heading font-bold text-sm text-txt-primary">Publicação</div>
              <div>
                <label className="text-xs font-bold block mb-1">Status</label>
                <select
                  value={form.status}
                  onChange={e => setForm(f => ({ ...f, status: e.target.value }))}
                  className="w-full px-3 py-2 border border-border rounded-xl text-sm bg-white font-semibold"
                >
                  <option value="draft">Rascunho</option>
                  <option value="published">Publicado</option>
                  <option value="scheduled">Agendado</option>
                  <option value="archived">Arquivado</option>
                </select>
              </div>
              {form.status === 'scheduled' && (
                <div>
                  <label className="text-xs font-bold block mb-1">Publicar automaticamente em:</label>
                  <input
                    type="datetime-local"
                    value={form.scheduled_for}
                    onChange={e => setForm(f => ({ ...f, scheduled_for: e.target.value }))}
                    className="w-full px-3 py-2 border border-border rounded-xl text-sm"
                  />
                </div>
              )}
              <div className="space-y-2 pt-1 text-xs">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="checkbox" checked={form.featured} onChange={e => setForm(f => ({ ...f, featured: e.target.checked }))} />
                  <span><strong>Destaque principal</strong> na capa do Blog</span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="checkbox" checked={form.pinned} onChange={e => setForm(f => ({ ...f, pinned: e.target.checked }))} />
                  <span><strong>Fixar no topo</strong> da listagem</span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input type="checkbox" checked={form.allow_comments} onChange={e => setForm(f => ({ ...f, allow_comments: e.target.checked }))} />
                  <span>Permitir comentários (com moderação)</span>
                </label>
              </div>
            </div>

            {/* Imagem Destacada (Otimizada WebP) */}
            <div className="bg-white rounded-2xl border border-border p-4 space-y-3 shadow-xs">
              <div className="font-heading font-bold text-sm text-txt-primary">Imagem Destacada (Capa WebP)</div>
              {form.featured_image ? (
                <div className="relative group rounded-xl overflow-hidden border border-border">
                  <img src={form.featured_image} alt={form.featured_image_alt || ''} className="w-full h-44 object-cover" />
                  <div className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 transition flex items-center justify-center gap-2">
                    <label className="px-3 py-1.5 rounded-lg bg-white text-txt-primary text-xs font-bold cursor-pointer">
                      Trocar
                      <input type="file" accept="image/*" className="hidden" onChange={uploadCover} />
                    </label>
                    <button
                      type="button"
                      onClick={() => setForm(f => ({ ...f, featured_image: '' }))}
                      className="px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-bold"
                    >
                      Remover
                    </button>
                  </div>
                </div>
              ) : (
                <label className="w-full h-36 rounded-xl border-2 border-dashed border-border hover:border-brand-main/60 cursor-pointer flex flex-col items-center justify-center gap-1.5 text-xs text-txt-secondary bg-bg-secondary/30 transition">
                  {uploadingCover ? <Loader2 className="w-6 h-6 animate-spin text-brand-main" /> : <Upload className="w-6 h-6 text-brand-main" />}
                  <span className="font-semibold">Clique para enviar capa</span>
                  <span className="text-[10px]">Otimização automática para WebP</span>
                  <input type="file" accept="image/*" className="hidden" onChange={uploadCover} data-testid="blog-cover-upload" />
                </label>
              )}
              <div>
                <label className="text-[11px] font-bold block mb-1">Texto Alternativo (ALT — importante p/ Google)</label>
                <input
                  type="text"
                  value={form.featured_image_alt}
                  onChange={e => setForm(f => ({ ...f, featured_image_alt: e.target.value }))}
                  placeholder="Descreva a imagem para SEO..."
                  className="w-full px-2.5 py-1.5 border border-border rounded-lg text-xs"
                />
              </div>
              <div>
                <label className="text-[11px] font-bold block mb-1">Legenda da capa (opcional)</label>
                <input
                  type="text"
                  value={form.featured_image_caption}
                  onChange={e => setForm(f => ({ ...f, featured_image_caption: e.target.value }))}
                  placeholder="Crédito ou legenda..."
                  className="w-full px-2.5 py-1.5 border border-border rounded-lg text-xs"
                />
              </div>
            </div>

            {/* Categoria */}
            <div className="bg-white rounded-2xl border border-border p-4 space-y-2.5 shadow-xs">
              <div className="font-heading font-bold text-sm text-txt-primary">Categoria</div>
              <select
                value={form.category_id}
                onChange={e => setForm(f => ({ ...f, category_id: e.target.value }))}
                className="w-full px-3 py-2 border border-border rounded-xl text-sm bg-white"
              >
                <option value="">Sem categoria</option>
                {categories.map(c => <option key={c.category_id} value={c.category_id}>{c.name}</option>)}
              </select>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={newCatName}
                  onChange={e => setNewCatName(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && (e.preventDefault(), quickCreateCategory())}
                  placeholder="Criar nova categoria..."
                  className="flex-1 px-2.5 py-1.5 border border-border rounded-lg text-xs"
                />
                <button
                  type="button"
                  onClick={quickCreateCategory}
                  className="px-2.5 py-1.5 rounded-lg bg-bg-secondary hover:bg-brand-light hover:text-brand-main text-xs font-bold"
                >
                  + Criar
                </button>
              </div>
            </div>

            {/* Tags */}
            <div className="bg-white rounded-2xl border border-border p-4 space-y-2.5 shadow-xs">
              <div className="font-heading font-bold text-sm text-txt-primary flex items-center gap-1.5">
                <Tag className="w-4 h-4 text-brand-main" /> Tags
              </div>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={tagInput}
                  onChange={e => setTagInput(e.target.value)}
                  onKeyDown={e => e.key === 'Enter' && (e.preventDefault(), addTag())}
                  placeholder="Ex: ozonio, imunidade (Enter)"
                  className="flex-1 px-2.5 py-1.5 border border-border rounded-lg text-xs"
                />
                <button type="button" onClick={addTag} className="px-2.5 py-1.5 rounded-lg bg-brand-main text-white text-xs font-bold">
                  Adicionar
                </button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(form.tags || []).map(t => (
                  <span key={t} className="inline-flex items-center gap-1 text-xs bg-orange-50 text-brand-main border border-orange-200 px-2 py-0.5 rounded-full font-semibold">
                    #{t}
                    <button type="button" onClick={() => setForm(f => ({ ...f, tags: f.tags.filter(x => x !== t) }))}>
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            </div>

            {/* Resumo (Excerpt) */}
            <div className="bg-white rounded-2xl border border-border p-4 space-y-2 shadow-xs">
              <div className="font-heading font-bold text-sm text-txt-primary">Resumo (Excerpt)</div>
              <textarea
                rows={3}
                value={form.excerpt}
                onChange={e => setForm(f => ({ ...f, excerpt: e.target.value }))}
                placeholder="Resumo exibido nos cards do blog (se vazio, gera automaticamente do texto)..."
                className="w-full px-3 py-2 border border-border rounded-xl text-xs"
              />
            </div>

            {/* Autor */}
            <div className="bg-white rounded-2xl border border-border p-4 space-y-2 shadow-xs">
              <div className="font-heading font-bold text-sm text-txt-primary">Autor do Artigo</div>
              <input
                type="text"
                value={form.author_name}
                onChange={e => setForm(f => ({ ...f, author_name: e.target.value }))}
                placeholder="Nome do autor"
                className="w-full px-3 py-1.5 border border-border rounded-lg text-xs"
              />
              <textarea
                rows={2}
                value={form.author_bio}
                onChange={e => setForm(f => ({ ...f, author_bio: e.target.value }))}
                placeholder="Breve bio/credenciais (ex: Farmacêutico CRF...)"
                className="w-full px-3 py-1.5 border border-border rounded-lg text-xs"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ==================== RENDERIZADOR DE CADA BLOCO NO EDITOR ==================== */

function BlockEditorBody({ block, onChange, optimizeAndRead, storeProducts }) {
  const d = block.data || {};
  const [uploading, setUploading] = useState(false);

  switch (block.type) {
    case 'heading':
      return (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            {[1, 2, 3, 4].map(lvl => (
              <button
                key={lvl}
                type="button"
                onClick={() => onChange({ level: lvl })}
                className={`px-2.5 py-1 rounded-lg text-xs font-black border transition ${
                  Number(d.level || 2) === lvl ? 'bg-brand-main text-white border-brand-main' : 'bg-white border-border text-txt-secondary'
                }`}
              >
                H{lvl}
              </button>
            ))}
            <div className="w-px h-5 bg-border mx-1" />
            {['left', 'center', 'right'].map(al => (
              <button
                key={al}
                type="button"
                onClick={() => onChange({ align: al })}
                className={`px-2.5 py-1 rounded-lg text-xs font-semibold border ${
                  (d.align || 'left') === al ? 'bg-gray-900 text-white border-gray-900' : 'bg-white border-border text-txt-secondary'
                }`}
              >
                {al === 'left' ? 'Esq.' : al === 'center' ? 'Centro' : 'Dir.'}
              </button>
            ))}
          </div>
          <input
            type="text"
            value={d.text || ''}
            onChange={e => onChange({ text: e.target.value })}
            placeholder={`Digite o título H${d.level || 2}...`}
            className={`w-full px-3 py-2 border border-border rounded-xl font-heading font-black focus:outline-none focus:border-brand-main ${
              Number(d.level || 2) === 1 ? 'text-2xl' : Number(d.level || 2) === 2 ? 'text-xl' : 'text-lg'
            }`}
          />
        </div>
      );

    case 'paragraph':
      return (
        <RichTextEditor
          value={d.html || ''}
          onChange={(htmlVal) => onChange({ html: htmlVal })}
          minHeight={160}
          placeholder="Escreva o conteúdo do parágrafo com formatação rica..."
        />
      );

    case 'image':
      return (
        <div className="space-y-3">
          <div className="flex flex-col sm:flex-row gap-3 items-start">
            {d.url ? (
              <div className="relative w-full sm:w-52 h-36 rounded-xl overflow-hidden border border-border bg-bg-secondary shrink-0">
                <img src={d.url} alt={d.alt || ''} className="w-full h-full object-cover" />
              </div>
            ) : null}
            <div className="flex-1 w-full space-y-2">
              <div className="flex flex-wrap gap-2 items-center">
                <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-brand-main hover:bg-orange-600 text-white text-xs font-bold cursor-pointer">
                  {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                  Enviar Imagem (Otimização WebP)
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={async (e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      setUploading(true);
                      try {
                        const url = await optimizeAndRead(f);
                        if (url) onChange({ url });
                      } finally {
                        setUploading(false);
                        e.target.value = '';
                      }
                    }}
                  />
                </label>
                <select
                  value={d.width || 'normal'}
                  onChange={e => onChange({ width: e.target.value })}
                  className="px-2.5 py-2 border border-border rounded-xl text-xs bg-white"
                >
                  <option value="compact">Compacta</option>
                  <option value="normal">Largura normal</option>
                  <option value="wide">Ampla</option>
                  <option value="full">Largura total</option>
                </select>
              </div>
              <input
                type="text"
                value={d.url || ''}
                onChange={e => onChange({ url: e.target.value })}
                placeholder="Ou cole a URL da imagem..."
                className="w-full px-3 py-1.5 border border-border rounded-lg text-xs font-mono"
              />
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <input
                  type="text"
                  value={d.alt || ''}
                  onChange={e => onChange({ alt: e.target.value })}
                  placeholder="Texto alternativo ALT (SEO) *"
                  className="px-3 py-1.5 border border-border rounded-lg text-xs"
                />
                <input
                  type="text"
                  value={d.caption || ''}
                  onChange={e => onChange({ caption: e.target.value })}
                  placeholder="Legenda da imagem (opcional)"
                  className="px-3 py-1.5 border border-border rounded-lg text-xs"
                />
              </div>
              <input
                type="text"
                value={d.link || ''}
                onChange={e => onChange({ link: e.target.value })}
                placeholder="Link ao clicar na imagem (opcional)"
                className="w-full px-3 py-1.5 border border-border rounded-lg text-xs"
              />
            </div>
          </div>
        </div>
      );

    case 'columns': {
      const cols = Array.isArray(d.columns) ? d.columns : [];
      const setLayout = (layout) => {
        const needed = layout === '3-equal' ? 3 : 2;
        const nextCols = [...cols];
        while (nextCols.length < needed) nextCols.push({ title: '', image: '', image_alt: '', caption: '', html: '' });
        onChange({ layout, columns: nextCols.slice(0, needed) });
      };
      const updateCol = (ci, patch) => {
        const nextCols = [...cols];
        nextCols[ci] = { ...nextCols[ci], ...patch };
        onChange({ columns: nextCols });
      };
      return (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="font-bold text-txt-secondary mr-1">Proporção:</span>
            {[
              { key: '50-50', label: '2 Colunas (50% / 50%)' },
              { key: '60-40', label: '2 Colunas (60% / 40%)' },
              { key: '40-60', label: '2 Colunas (40% / 60%)' },
              { key: '3-equal', label: '3 Colunas Iguais' },
            ].map(l => (
              <button
                key={l.key}
                type="button"
                onClick={() => setLayout(l.key)}
                className={`px-2.5 py-1 rounded-lg border font-semibold ${
                  (d.layout || '50-50') === l.key ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-white border-border text-txt-secondary'
                }`}
              >
                {l.label}
              </button>
            ))}
          </div>
          <div className={`grid grid-cols-1 ${cols.length === 3 ? 'md:grid-cols-3' : 'md:grid-cols-2'} gap-3`}>
            {cols.map((col, ci) => (
              <div key={ci} className="border border-border rounded-xl p-3 bg-bg-secondary/30 space-y-2">
                <div className="text-[11px] font-bold uppercase text-indigo-700">Coluna {ci + 1}</div>
                <input
                  type="text"
                  value={col.title || ''}
                  onChange={e => updateCol(ci, { title: e.target.value })}
                  placeholder="Subtítulo da coluna (opcional)"
                  className="w-full px-2.5 py-1.5 border border-border rounded-lg text-xs bg-white font-bold"
                />
                {col.image ? (
                  <div className="relative rounded-lg overflow-hidden border border-border">
                    <img src={col.image} alt={col.image_alt || ''} className="w-full h-28 object-cover" />
                    <button
                      type="button"
                      onClick={() => updateCol(ci, { image: '' })}
                      className="absolute top-1 right-1 p-1 rounded bg-red-600 text-white"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                ) : (
                  <label className="w-full py-2 px-2.5 rounded-lg border border-dashed border-border bg-white hover:border-brand-main text-[11px] font-semibold text-txt-secondary flex items-center justify-center gap-1.5 cursor-pointer">
                    <Upload className="w-3.5 h-3.5 text-brand-main" /> Imagem WebP (opcional)
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={async (e) => {
                        const f = e.target.files?.[0];
                        if (!f) return;
                        const url = await optimizeAndRead(f, { maxWidth: 1000, maxHeight: 1000 });
                        if (url) updateCol(ci, { image: url });
                        e.target.value = '';
                      }}
                    />
                  </label>
                )}
                {col.image && (
                  <input
                    type="text"
                    value={col.image_alt || ''}
                    onChange={e => updateCol(ci, { image_alt: e.target.value })}
                    placeholder="ALT da imagem (SEO)"
                    className="w-full px-2 py-1 border border-border rounded text-[11px] bg-white"
                  />
                )}
                <RichTextEditor
                  value={col.html || ''}
                  onChange={(v) => updateCol(ci, { html: v })}
                  minHeight={110}
                  placeholder={`Texto da coluna ${ci + 1}...`}
                />
              </div>
            ))}
          </div>
        </div>
      );
    }

    case 'gallery': {
      const imgs = d.images || [];
      return (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-brand-main hover:bg-orange-600 text-white text-xs font-bold cursor-pointer">
              {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
              Adicionar fotos à galeria (WebP)
              <input
                type="file"
                accept="image/*"
                multiple
                className="hidden"
                onChange={async (e) => {
                  const files = Array.from(e.target.files || []);
                  if (!files.length) return;
                  setUploading(true);
                  try {
                    const added = [];
                    for (const f of files) {
                      const url = await optimizeAndRead(f, { maxWidth: 1200, maxHeight: 1000 });
                      if (url) added.push({ url, alt: '', caption: '' });
                    }
                    onChange({ images: [...imgs, ...added] });
                  } finally {
                    setUploading(false);
                    e.target.value = '';
                  }
                }}
              />
            </label>
            <select
              value={d.columns || 3}
              onChange={e => onChange({ columns: Number(e.target.value) })}
              className="px-2.5 py-1.5 border border-border rounded-lg text-xs bg-white"
            >
              <option value={2}>2 colunas</option>
              <option value={3}>3 colunas</option>
              <option value={4}>4 colunas</option>
            </select>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
            {imgs.map((im, ii) => (
              <div key={ii} className="border border-border rounded-xl p-2 space-y-1.5 bg-bg-secondary/30">
                <div className="relative h-28 rounded-lg overflow-hidden">
                  <img src={im.url} alt="" className="w-full h-full object-cover" />
                  <button
                    type="button"
                    onClick={() => onChange({ images: imgs.filter((_, idx) => idx !== ii) })}
                    className="absolute top-1 right-1 p-1 rounded bg-red-600 text-white"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
                <input
                  type="text"
                  value={im.alt || ''}
                  onChange={e => {
                    const next = [...imgs];
                    next[ii] = { ...next[ii], alt: e.target.value };
                    onChange({ images: next });
                  }}
                  placeholder="ALT (SEO)"
                  className="w-full px-2 py-1 border border-border rounded text-[11px] bg-white"
                />
                <input
                  type="text"
                  value={im.caption || ''}
                  onChange={e => {
                    const next = [...imgs];
                    next[ii] = { ...next[ii], caption: e.target.value };
                    onChange({ images: next });
                  }}
                  placeholder="Legenda"
                  className="w-full px-2 py-1 border border-border rounded text-[11px] bg-white"
                />
              </div>
            ))}
          </div>
        </div>
      );
    }

    case 'quote':
      return (
        <div className="space-y-2">
          <textarea
            rows={3}
            value={d.text || ''}
            onChange={e => onChange({ text: e.target.value })}
            placeholder="Texto da citação..."
            className="w-full px-3 py-2 border border-border rounded-xl text-sm italic"
          />
          <input
            type="text"
            value={d.author || ''}
            onChange={e => onChange({ author: e.target.value })}
            placeholder="Autor / Fonte (opcional)"
            className="w-full px-3 py-1.5 border border-border rounded-lg text-xs"
          />
        </div>
      );

    case 'callout':
      return (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-1.5">
            {[
              { key: 'tip', label: '💡 Dica' },
              { key: 'info', label: 'ℹ️ Informação' },
              { key: 'warning', label: '⚠️ Atenção' },
              { key: 'science', label: '🧪 Estudo Científico' },
            ].map(v => (
              <button
                key={v.key}
                type="button"
                onClick={() => onChange({ variant: v.key })}
                className={`px-2.5 py-1 rounded-lg border text-xs font-bold ${
                  (d.variant || 'tip') === v.key ? 'bg-brand-main text-white border-brand-main' : 'bg-white border-border text-txt-secondary'
                }`}
              >
                {v.label}
              </button>
            ))}
          </div>
          <input
            type="text"
            value={d.title || ''}
            onChange={e => onChange({ title: e.target.value })}
            placeholder="Título da caixa de destaque"
            className="w-full px-3 py-1.5 border border-border rounded-lg text-sm font-bold"
          />
          <textarea
            rows={3}
            value={d.text || ''}
            onChange={e => onChange({ text: e.target.value })}
            placeholder="Conteúdo do destaque..."
            className="w-full px-3 py-2 border border-border rounded-xl text-sm"
          />
        </div>
      );

    case 'list': {
      const items = d.items || [''];
      return (
        <div className="space-y-2">
          <div className="flex gap-1.5">
            {[
              { key: 'check', label: 'Checklist ✓' },
              { key: 'bullet', label: 'Marcadores •' },
              { key: 'ordered', label: 'Numerada 1.' },
            ].map(s => (
              <button
                key={s.key}
                type="button"
                onClick={() => onChange({ style: s.key })}
                className={`px-2.5 py-1 rounded-lg border text-xs font-bold ${
                  (d.style || 'check') === s.key ? 'bg-brand-main text-white border-brand-main' : 'bg-white border-border text-txt-secondary'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>
          {items.map((it, ii) => (
            <div key={ii} className="flex gap-2">
              <input
                type="text"
                value={it}
                onChange={e => {
                  const next = [...items];
                  next[ii] = e.target.value;
                  onChange({ items: next });
                }}
                placeholder={`Item ${ii + 1}`}
                className="flex-1 px-3 py-1.5 border border-border rounded-lg text-sm"
              />
              <button
                type="button"
                onClick={() => onChange({ items: items.filter((_, i) => i !== ii) })}
                className="p-1.5 text-red-500 hover:bg-red-50 rounded-lg"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={() => onChange({ items: [...items, ''] })}
            className="text-xs font-bold text-brand-main hover:underline"
          >
            + Adicionar item
          </button>
        </div>
      );
    }

    case 'video':
      return (
        <div className="space-y-2">
          <input
            type="url"
            value={d.url || ''}
            onChange={e => onChange({ url: e.target.value })}
            placeholder="Cole a URL do YouTube ou Vimeo (ex: https://www.youtube.com/watch?v=...)"
            className="w-full px-3 py-2 border border-border rounded-xl text-sm"
          />
          <input
            type="text"
            value={d.caption || ''}
            onChange={e => onChange({ caption: e.target.value })}
            placeholder="Legenda do vídeo (opcional)"
            className="w-full px-3 py-1.5 border border-border rounded-lg text-xs"
          />
        </div>
      );

    case 'cta':
      return (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <input
            type="text"
            value={d.title || ''}
            onChange={e => onChange({ title: e.target.value })}
            placeholder="Título da chamada (CTA)"
            className="sm:col-span-2 px-3 py-2 border border-border rounded-xl text-sm font-bold"
          />
          <input
            type="text"
            value={d.text || ''}
            onChange={e => onChange({ text: e.target.value })}
            placeholder="Subtítulo / benefício"
            className="sm:col-span-2 px-3 py-1.5 border border-border rounded-lg text-xs"
          />
          <input
            type="text"
            value={d.button_text || ''}
            onChange={e => onChange({ button_text: e.target.value })}
            placeholder="Texto do botão (ex: Comprar agora)"
            className="px-3 py-1.5 border border-border rounded-lg text-xs"
          />
          <input
            type="text"
            value={d.button_url || ''}
            onChange={e => onChange({ button_url: e.target.value })}
            placeholder="Link (ex: /categoria/oleos-ozonizados)"
            className="px-3 py-1.5 border border-border rounded-lg text-xs font-mono"
          />
        </div>
      );

    case 'product_showcase': {
      const selectedIds = d.product_ids || [];
      return (
        <div className="space-y-2.5">
          <input
            type="text"
            value={d.title || ''}
            onChange={e => onChange({ title: e.target.value })}
            placeholder="Título da vitrine (ex: Produtos citados neste artigo)"
            className="w-full px-3 py-1.5 border border-border rounded-lg text-sm font-bold"
          />
          <select
            value=""
            onChange={e => {
              const pid = e.target.value;
              if (pid && !selectedIds.includes(pid)) {
                onChange({ product_ids: [...selectedIds, pid] });
              }
            }}
            className="w-full px-3 py-2 border border-border rounded-xl text-xs bg-white"
          >
            <option value="">+ Selecione um produto da loja para adicionar...</option>
            {storeProducts.map(p => (
              <option key={p.product_id} value={p.product_id}>{p.name}</option>
            ))}
          </select>
          <div className="flex flex-wrap gap-2">
            {selectedIds.map(pid => {
              const prod = storeProducts.find(p => p.product_id === pid);
              return (
                <span key={pid} className="inline-flex items-center gap-1.5 text-xs bg-purple-50 text-purple-900 border border-purple-200 px-2.5 py-1 rounded-lg font-semibold">
                  {prod?.name || pid}
                  <button type="button" onClick={() => onChange({ product_ids: selectedIds.filter(x => x !== pid) })}>
                    <X className="w-3.5 h-3.5" />
                  </button>
                </span>
              );
            })}
          </div>
        </div>
      );
    }

    case 'faq': {
      const items = d.items || [{ question: '', answer: '' }];
      return (
        <div className="space-y-2.5">
          <div className="text-[11px] text-sky-700 bg-sky-50 border border-sky-200 px-3 py-1.5 rounded-lg">
            ⚡ Este bloco gera automaticamente <strong>Schema FAQPage</strong> para destacar perguntas e respostas diretamente no Google!
          </div>
          <input
            type="text"
            value={d.title || ''}
            onChange={e => onChange({ title: e.target.value })}
            placeholder="Título do bloco de FAQ"
            className="w-full px-3 py-1.5 border border-border rounded-lg text-sm font-bold"
          />
          {items.map((fq, ii) => (
            <div key={ii} className="p-3 rounded-xl border border-border bg-bg-secondary/30 space-y-2">
              <div className="flex gap-2">
                <input
                  type="text"
                  value={fq.question || ''}
                  onChange={e => {
                    const next = [...items];
                    next[ii] = { ...next[ii], question: e.target.value };
                    onChange({ items: next });
                  }}
                  placeholder={`Pergunta ${ii + 1}`}
                  className="flex-1 px-2.5 py-1.5 border border-border rounded-lg text-xs font-bold bg-white"
                />
                <button
                  type="button"
                  onClick={() => onChange({ items: items.filter((_, i) => i !== ii) })}
                  className="p-1.5 text-red-500 hover:bg-red-50 rounded-lg"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
              <textarea
                rows={2}
                value={fq.answer || ''}
                onChange={e => {
                  const next = [...items];
                  next[ii] = { ...next[ii], answer: e.target.value };
                  onChange({ items: next });
                }}
                placeholder="Resposta clara e direta..."
                className="w-full px-2.5 py-1.5 border border-border rounded-lg text-xs bg-white"
              />
            </div>
          ))}
          <button
            type="button"
            onClick={() => onChange({ items: [...items, { question: '', answer: '' }] })}
            className="text-xs font-bold text-brand-main hover:underline"
          >
            + Adicionar pergunta
          </button>
        </div>
      );
    }

    case 'divider':
      return <div className="py-2"><hr className="border-border" /></div>;

    case 'html':
      return (
        <textarea
          rows={5}
          value={d.code || ''}
          onChange={e => onChange({ code: e.target.value })}
          placeholder="<div>Cole seu HTML personalizado ou tabela aqui...</div>"
          className="w-full px-3 py-2 border border-border rounded-xl text-xs font-mono bg-gray-950 text-emerald-300"
        />
      );

    default:
      return null;
  }
}
