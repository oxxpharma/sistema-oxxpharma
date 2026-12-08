import React, { useEffect, useState, useMemo } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft, Calendar, Clock, Eye, Share2, Check, MessageSquare,
  List, Tag, Loader2, Send, User, ChevronRight
} from 'lucide-react';
import { api } from '../../lib/api';
import { useAuth } from '../../contexts/AuthContext';
import SEOHead from '../../components/SEOHead';
import BlogBlockRenderer from '../../components/blog/BlogBlockRenderer';
import { toast } from 'sonner';

const FALLBACK_IMG = 'https://images.unsplash.com/photo-1587854692152-cbe660dbde88?w=900';

function fmtDateBr(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleDateString('pt-BR', { day: '2-digit', month: 'long', year: 'numeric' });
  } catch { return ''; }
}

export default function BlogPostPage() {
  const { slug } = useParams();
  const [searchParams] = useSearchParams();
  const isPreview = searchParams.get('preview') === 'true' || searchParams.get('preview') === '1';
  const { user, isAdmin } = useAuth();

  const [post, setPost] = useState(null);
  const [productsMap, setProductsMap] = useState({});
  const [related, setRelated] = useState([]);
  const [comments, setComments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);

  // Comentário
  const [cName, setCName] = useState(user?.name || '');
  const [cEmail, setCEmail] = useState(user?.email || '');
  const [cText, setCText] = useState('');
  const [submittingComment, setSubmittingComment] = useState(false);

  useEffect(() => {
    if (user) {
      setCName(prev => user.name || prev);
      setCEmail(prev => user.email || prev);
    }
  }, [user]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const qs = isPreview ? '?preview=true' : '';
        const r = await api.get(`/api/blog/posts/${slug}${qs}`);
        setPost(r.post);
        setProductsMap(r.products_map || {});
        setRelated(r.related || []);
        setComments(r.comments || []);
      } catch {
        setPost(null);
      } finally {
        setLoading(false);
      }
    })();
  }, [slug, isPreview]);

  // JSON-LD avançado para indexação no Google (BlogPosting + BreadcrumbList + FAQPage se houver bloco FAQ)
  const structuredData = useMemo(() => {
    if (!post) return null;
    const origin = typeof window !== 'undefined' ? window.location.origin : 'https://oxxpharma.com.br';
    const postUrl = `${origin}/blog/${post.slug}`;
    const graph = [
      {
        '@type': post.schema_type || 'BlogPosting',
        '@id': `${postUrl}#article`,
        mainEntityOfPage: { '@type': 'WebPage', '@id': postUrl },
        headline: post.seo_title || post.title,
        description: post.seo_description || post.excerpt || post.title,
        image: post.og_image || post.featured_image ? [post.og_image || post.featured_image] : undefined,
        datePublished: post.published_at || post.created_at,
        dateModified: post.updated_at || post.published_at || post.created_at,
        wordCount: post.word_count || undefined,
        keywords: post.seo_keywords || (post.tags || []).join(', ') || undefined,
        articleSection: post.category_name || 'Blog',
        author: {
          '@type': 'Person',
          name: post.author_name || 'Equipe OxxPharma',
        },
        publisher: {
          '@type': 'Organization',
          name: 'OxxPharma',
          url: origin,
        },
      },
      {
        '@type': 'BreadcrumbList',
        itemListElement: [
          { '@type': 'ListItem', position: 1, name: 'Início', item: `${origin}/` },
          { '@type': 'ListItem', position: 2, name: 'Blog', item: `${origin}/blog` },
          ...(post.category_name && post.category_slug
            ? [{ '@type': 'ListItem', position: 3, name: post.category_name, item: `${origin}/blog/categoria/${post.category_slug}` }]
            : []),
          {
            '@type': 'ListItem',
            position: post.category_name && post.category_slug ? 4 : 3,
            name: post.title,
            item: postUrl,
          },
        ],
      },
    ];

    // Se houver bloco FAQ no artigo, adiciona Schema FAQPage para rich results no Google
    const faqItems = [];
    (post.blocks || []).forEach(b => {
      if (b?.type === 'faq' && Array.isArray(b.data?.items)) {
        b.data.items.forEach(it => {
          if (it?.question && it?.answer) {
            faqItems.push({
              '@type': 'Question',
              name: it.question,
              acceptedAnswer: { '@type': 'Answer', text: it.answer },
            });
          }
        });
      }
    });
    if (faqItems.length > 0) {
      graph.push({ '@type': 'FAQPage', mainEntity: faqItems });
    }

    return { '@context': 'https://schema.org', '@graph': graph };
  }, [post]);

  const shareWhatsApp = () => {
    const url = typeof window !== 'undefined' ? window.location.href : '';
    const msg = `${post.title} — Leia no Blog OxxPharma: ${url}`;
    window.open(`https://wa.me/?text=${encodeURIComponent(msg)}`, '_blank', 'noopener,noreferrer');
  };

  const copyLink = () => {
    if (typeof window === 'undefined') return;
    navigator.clipboard?.writeText(window.location.href);
    setCopied(true);
    toast.success('Link copiado!');
    setTimeout(() => setCopied(false), 2000);
  };

  const submitComment = async (e) => {
    e.preventDefault();
    if (!cName.trim() || cText.trim().length < 3) {
      toast.error('Preencha seu nome e escreva um comentário.');
      return;
    }
    setSubmittingComment(true);
    try {
      const r = await api.post(`/api/blog/posts/${post.post_id}/comments`, {
        author_name: cName.trim(),
        author_email: cEmail.trim() || null,
        content: cText.trim(),
      });
      toast.success(r.message || 'Comentário enviado!');
      setCText('');
      if (r.comment?.status === 'approved') {
        setComments(prev => [r.comment, ...prev]);
      }
    } catch (err) {
      toast.error(err.message || 'Erro ao enviar comentário');
    } finally {
      setSubmittingComment(false);
    }
  };

  if (loading) {
    return <div className="py-32 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>;
  }

  if (!post) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-20 text-center space-y-4">
        <h1 className="font-heading font-black text-2xl text-txt-primary">Artigo não encontrado</h1>
        <p className="text-sm text-txt-secondary">O artigo que você procura pode ter sido movido ou ainda não foi publicado.</p>
        <Link to="/blog" className="inline-flex items-center gap-1.5 text-sm font-bold text-brand-main hover:underline">
          <ArrowLeft className="w-4 h-4" /> Voltar para o Blog
        </Link>
      </div>
    );
  }

  const toc = Array.isArray(post.toc) ? post.toc : [];

  return (
    <div className="bg-white min-h-screen" data-testid="blog-post-page">
      <SEOHead
        title={post.seo_title || `${post.title} | Blog OxxPharma`}
        description={post.seo_description || post.excerpt || post.title}
        keywords={post.seo_keywords || (post.tags || []).join(', ')}
        canonical={post.canonical_url || `/blog/${post.slug}`}
        image={post.og_image || post.featured_image || undefined}
        type="article"
        noindex={Boolean(post.noindex) || post.status !== 'published'}
        jsonLd={structuredData}
      />

      {/* Aviso de Preview Admin */}
      {post.status !== 'published' && (
        <div className="bg-amber-50 border-b border-amber-200 px-4 py-3 text-xs text-amber-950 flex items-center justify-center gap-3 flex-wrap">
          <span className="font-bold uppercase bg-amber-200 px-2 py-0.5 rounded">Modo Pré-visualização ({post.status})</span>
          <span>Este artigo ainda não está visível para visitantes públicos.</span>
          {isAdmin && (
            <Link to={`/backoffice/blog/${post.post_id}`} className="font-bold underline text-amber-900">
              Voltar para o editor
            </Link>
          )}
        </div>
      )}

      {/* Breadcrumb + Cabeçalho Editorial */}
      <header className="bg-bg-secondary/50 border-b border-border">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 md:py-12">
          <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-txt-secondary flex-wrap mb-4">
            <Link to="/" className="hover:text-brand-main">Início</Link>
            <ChevronRight className="w-3.5 h-3.5" />
            <Link to="/blog" className="hover:text-brand-main">Blog</Link>
            {post.category_name && post.category_slug && (
              <>
                <ChevronRight className="w-3.5 h-3.5" />
                <Link to={`/blog/categoria/${post.category_slug}`} className="hover:text-brand-main font-semibold">
                  {post.category_name}
                </Link>
              </>
            )}
          </nav>

          {post.category_name && (
            <Link
              to={post.category_slug ? `/blog/categoria/${post.category_slug}` : '/blog'}
              className="inline-block text-xs font-bold uppercase tracking-wider px-3 py-1 rounded-full text-white mb-3"
              style={{ backgroundColor: post.category_color || '#f97316' }}
            >
              {post.category_name}
            </Link>
          )}

          <h1 className="font-heading font-black text-3xl md:text-5xl text-txt-primary leading-tight tracking-tight" data-testid="blog-post-h1">
            {post.title}
          </h1>

          {post.subtitle && (
            <p className="text-base md:text-xl text-txt-secondary mt-3 leading-relaxed">
              {post.subtitle}
            </p>
          )}

          {/* Meta do artigo + Compartilhar */}
          <div className="mt-6 pt-5 border-t border-border/80 flex flex-wrap items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-4 text-xs text-txt-secondary">
              <div className="flex items-center gap-2">
                <div className="w-8 h-8 rounded-full bg-brand-light text-brand-main font-black flex items-center justify-center">
                  {(post.author_name || 'O')[0].toUpperCase()}
                </div>
                <div>
                  <div className="font-bold text-txt-primary">{post.author_name || 'Equipe OxxPharma'}</div>
                  <div className="text-[11px] flex items-center gap-1">
                    <Calendar className="w-3 h-3" /> {fmtDateBr(post.published_at || post.created_at)}
                  </div>
                </div>
              </div>
              <span className="flex items-center gap-1"><Clock className="w-3.5 h-3.5" /> {post.reading_time_min || 1} min de leitura</span>
              {post.views_count > 0 && (
                <span className="flex items-center gap-1"><Eye className="w-3.5 h-3.5" /> {post.views_count} visualizações</span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={shareWhatsApp}
                className="px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 text-xs font-bold inline-flex items-center gap-1.5 transition"
              >
                <Share2 className="w-3.5 h-3.5" /> WhatsApp
              </button>
              <button
                type="button"
                onClick={copyLink}
                className="px-3 py-1.5 rounded-xl bg-white hover:bg-bg-secondary border border-border text-xs font-bold inline-flex items-center gap-1.5 transition"
              >
                {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Share2 className="w-3.5 h-3.5" />}
                {copied ? 'Copiado' : 'Copiar link'}
              </button>
              {isAdmin && (
                <Link
                  to={`/backoffice/blog/${post.post_id}`}
                  className="px-3 py-1.5 rounded-xl bg-brand-light text-brand-main text-xs font-bold hover:bg-orange-100"
                >
                  Editar
                </Link>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Corpo do Artigo + Sumário Sticky */}
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 md:py-12">
        {post.featured_image && (
          <figure className="mb-8 md:mb-10">
            <img
              src={post.featured_image}
              alt={post.featured_image_alt || post.title}
              className="w-full max-h-[520px] object-cover rounded-3xl border border-border/60 shadow-sm"
            />
            {post.featured_image_caption && (
              <figcaption className="text-xs text-txt-secondary text-center mt-2.5 italic">
                {post.featured_image_caption}
              </figcaption>
            )}
          </figure>
        )}

        <div className={`grid grid-cols-1 ${toc.length >= 2 ? 'lg:grid-cols-12 gap-10' : ''} items-start`}>
          {/* Sumário / Índice Automático (SEO + UX) */}
          {toc.length >= 2 && (
            <aside className="lg:col-span-3 lg:sticky lg:top-24 bg-bg-secondary/50 border border-border rounded-2xl p-4 space-y-2.5">
              <div className="text-xs font-black uppercase tracking-wider text-txt-primary flex items-center gap-1.5">
                <List className="w-4 h-4 text-brand-main" /> Neste artigo
              </div>
              <nav className="space-y-1.5">
                {toc.map((item, idx) => (
                  <a
                    key={idx}
                    href={`#${item.id}`}
                    className={`block text-xs hover:text-brand-main transition leading-snug ${
                      item.level === 3 ? 'pl-3 text-txt-secondary' : 'font-semibold text-txt-primary'
                    }`}
                  >
                    {item.text}
                  </a>
                ))}
              </nav>
            </aside>
          )}

          {/* Conteúdo principal */}
          <article className={toc.length >= 2 ? 'lg:col-span-9 min-w-0' : 'max-w-3xl mx-auto w-full'}>
            <BlogBlockRenderer
              blocks={post.blocks}
              productsMap={productsMap}
              fallbackHtml={post.content_html}
            />

            {/* Tags */}
            {Array.isArray(post.tags) && post.tags.length > 0 && (
              <div className="mt-10 pt-6 border-t border-border flex flex-wrap items-center gap-2">
                <Tag className="w-4 h-4 text-txt-secondary" />
                {post.tags.map(t => (
                  <Link
                    key={t}
                    to={`/blog?tag=${encodeURIComponent(t)}`}
                    className="text-xs font-semibold px-3 py-1 rounded-full bg-bg-secondary hover:bg-brand-light hover:text-brand-main text-txt-secondary transition"
                  >
                    #{t}
                  </Link>
                ))}
              </div>
            )}

            {/* Box do Autor */}
            <div className="mt-8 p-5 rounded-2xl bg-bg-secondary/50 border border-border flex items-start gap-4">
              <div className="w-12 h-12 rounded-full bg-brand-main text-white font-heading font-black text-lg flex items-center justify-center shrink-0">
                {(post.author_name || 'O')[0].toUpperCase()}
              </div>
              <div>
                <div className="text-[11px] font-bold uppercase tracking-wider text-brand-main">Escrito por</div>
                <div className="font-heading font-black text-base text-txt-primary">{post.author_name || 'Equipe OxxPharma'}</div>
                {post.author_bio && <p className="text-xs text-txt-secondary mt-1 leading-relaxed">{post.author_bio}</p>}
              </div>
            </div>

            {/* Comentários */}
            {post.allow_comments !== false && post.status === 'published' && (
              <section className="mt-12 pt-8 border-t border-border space-y-6" data-testid="blog-comments-section">
                <h2 className="font-heading font-black text-xl text-txt-primary flex items-center gap-2">
                  <MessageSquare className="w-5 h-5 text-brand-main" />
                  Comentários ({comments.length})
                </h2>

                <form onSubmit={submitComment} className="bg-bg-secondary/40 border border-border rounded-2xl p-4 md:p-5 space-y-3">
                  <div className="text-sm font-bold text-txt-primary">Deixe seu comentário ou dúvida</div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <input
                      type="text"
                      required
                      value={cName}
                      onChange={e => setCName(e.target.value)}
                      placeholder="Seu nome *"
                      className="px-3.5 py-2 border border-border rounded-xl text-sm bg-white"
                    />
                    <input
                      type="email"
                      value={cEmail}
                      onChange={e => setCEmail(e.target.value)}
                      placeholder="Seu e-mail (não será exibido)"
                      className="px-3.5 py-2 border border-border rounded-xl text-sm bg-white"
                    />
                  </div>
                  <textarea
                    rows={3}
                    required
                    value={cText}
                    onChange={e => setCText(e.target.value)}
                    placeholder="Escreva seu comentário..."
                    className="w-full px-3.5 py-2.5 border border-border rounded-xl text-sm bg-white"
                  />
                  <button
                    type="submit"
                    disabled={submittingComment}
                    className="px-5 py-2.5 rounded-xl bg-brand-main hover:bg-orange-600 text-white font-bold text-sm inline-flex items-center gap-2 transition disabled:opacity-50"
                  >
                    {submittingComment ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                    Enviar comentário
                  </button>
                </form>

                {comments.length > 0 && (
                  <div className="space-y-3">
                    {comments.map(c => (
                      <div key={c.comment_id} className="p-4 rounded-2xl border border-border bg-white space-y-1.5">
                        <div className="flex items-center gap-2 text-xs">
                          <span className="w-7 h-7 rounded-full bg-bg-secondary flex items-center justify-center text-txt-secondary">
                            <User className="w-3.5 h-3.5" />
                          </span>
                          <strong className="text-txt-primary text-sm">{c.author_name}</strong>
                          <span className="text-txt-secondary">· {fmtDateBr(c.created_at)}</span>
                        </div>
                        <p className="text-sm text-txt-primary leading-relaxed whitespace-pre-line pl-9">{c.content}</p>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}
          </article>
        </div>

        {/* Artigos Relacionados */}
        {related.length > 0 && (
          <section className="mt-16 pt-10 border-t border-border">
            <div className="flex items-center justify-between mb-6">
              <h2 className="font-heading font-black text-2xl text-txt-primary">Continue lendo</h2>
              <Link to="/blog" className="text-sm font-bold text-brand-main hover:underline">Ver todo o blog →</Link>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              {related.map(r => (
                <Link
                  key={r.post_id}
                  to={`/blog/${r.slug}`}
                  className="group bg-white rounded-2xl border border-border overflow-hidden hover:shadow-md hover:border-brand-main/30 transition flex flex-col"
                >
                  <div className="aspect-[16/10] bg-bg-secondary overflow-hidden">
                    <img
                      src={r.featured_image || FALLBACK_IMG}
                      alt={r.featured_image_alt || r.title}
                      loading="lazy"
                      className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                    />
                  </div>
                  <div className="p-4 flex-1 flex flex-col">
                    <div className="text-[11px] text-txt-secondary mb-1">{fmtDateBr(r.published_at || r.created_at)} · {r.reading_time_min || 1} min</div>
                    <h3 className="font-heading font-bold text-base text-txt-primary group-hover:text-brand-main line-clamp-2">{r.title}</h3>
                  </div>
                </Link>
              ))}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
