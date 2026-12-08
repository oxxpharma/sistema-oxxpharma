import React, { useEffect, useState, useCallback } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import {
  Search, Clock, Calendar, ArrowRight, Newspaper, Tag, Loader2, X, Sparkles
} from 'lucide-react';
import { api } from '../../lib/api';
import SEOHead from '../../components/SEOHead';

const FALLBACK_IMG = 'https://images.unsplash.com/photo-1587854692152-cbe660dbde88?w=900';

function fmtDateBr(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleDateString('pt-BR', { day: '2-digit', month: 'short', year: 'numeric' });
  } catch { return ''; }
}

export default function BlogHome() {
  const { slug: categorySlug } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const tagParam = searchParams.get('tag') || '';
  const qParam = searchParams.get('q') || '';
  const pageParam = Math.max(1, parseInt(searchParams.get('page') || '1', 10) || 1);

  const [posts, setPosts] = useState([]);
  const [featured, setFeatured] = useState(null);
  const [activeCategory, setActiveCategory] = useState(null);
  const [categories, setCategories] = useState([]);
  const [tags, setTags] = useState([]);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [searchInput, setSearchInput] = useState(qParam);

  useEffect(() => {
    setSearchInput(qParam);
  }, [qParam]);

  useEffect(() => {
    Promise.all([
      api.get('/api/blog/categories').catch(() => ({ categories: [] })),
      api.get('/api/blog/tags').catch(() => ({ tags: [] })),
    ]).then(([c, t]) => {
      setCategories(c.categories || []);
      setTags(t.tags || []);
    });
  }, []);

  const loadPosts = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams({ page: String(pageParam), limit: '12' });
      if (categorySlug) qs.set('category', categorySlug);
      if (tagParam) qs.set('tag', tagParam);
      if (qParam) qs.set('search', qParam);
      const r = await api.get(`/api/blog/posts?${qs.toString()}`);
      setPosts(r.posts || []);
      setFeatured(r.featured_post || null);
      setActiveCategory(r.active_category || null);
      setTotal(r.total || 0);
      setPages(r.pages || 1);
    } catch {
      setPosts([]);
    } finally {
      setLoading(false);
    }
  }, [categorySlug, tagParam, qParam, pageParam]);

  useEffect(() => { loadPosts(); }, [loadPosts]);

  const onSearchSubmit = (e) => {
    e.preventDefault();
    const next = new URLSearchParams(searchParams);
    if (searchInput.trim()) next.set('q', searchInput.trim());
    else next.delete('q');
    next.delete('page');
    setSearchParams(next);
  };

  const toggleTag = (t) => {
    const next = new URLSearchParams(searchParams);
    if (tagParam === t) next.delete('tag');
    else next.set('tag', t);
    next.delete('page');
    setSearchParams(next);
  };

  const goPage = (p) => {
    const next = new URLSearchParams(searchParams);
    next.set('page', String(p));
    setSearchParams(next);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const pageTitle = activeCategory
    ? (activeCategory.seo_title || `${activeCategory.name} | Blog OxxPharma`)
    : tagParam
    ? `Artigos sobre #${tagParam} | Blog OxxPharma`
    : 'Blog OxxPharma | Saúde, Bem-estar, Óleos Ozonizados e Suplementação';

  const pageDesc = activeCategory?.seo_description
    || activeCategory?.description
    || 'Artigos especializados da equipe farmacêutica OxxPharma sobre saúde, bem-estar, óleos ozonizados, suplementos e qualidade de vida.';

  const canonical = activeCategory ? `/blog/categoria/${activeCategory.slug}` : '/blog';

  const gridPosts = featured && !categorySlug && !tagParam && !qParam && pageParam === 1
    ? posts.filter(p => p.post_id !== featured.post_id)
    : posts;

  return (
    <div className="min-h-[70vh] bg-bg-secondary/50" data-testid="blog-home-page">
      <SEOHead
        title={pageTitle}
        description={pageDesc}
        canonical={canonical}
        type="website"
        jsonLd={{
          '@context': 'https://schema.org',
          '@type': 'Blog',
          name: 'Blog OxxPharma',
          description: pageDesc,
          url: typeof window !== 'undefined' ? window.location.href : undefined,
        }}
      />

      {/* Hero editorial */}
      <section className="bg-white border-b border-border">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 md:py-14">
          <div className="max-w-3xl">
            <div className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-brand-main bg-orange-50 border border-orange-200 px-3 py-1 rounded-full mb-3">
              <Sparkles className="w-3.5 h-3.5" /> Conteúdo & Saúde
            </div>
            <h1 className="font-heading font-black text-3xl md:text-5xl text-txt-primary tracking-tight leading-tight">
              {activeCategory ? activeCategory.name : 'Blog OxxPharma'}
            </h1>
            <p className="text-sm md:text-base text-txt-secondary mt-3 leading-relaxed">
              {activeCategory?.description || 'Guias completos, dicas práticas e conteúdos baseados em ciência sobre saúde, bem-estar, óleos ozonizados e suplementação.'}
            </p>
          </div>

          {/* Busca + Categorias */}
          <div className="mt-6 flex flex-col md:flex-row gap-4 items-stretch md:items-center justify-between">
            <div className="flex flex-wrap gap-2">
              <Link
                to="/blog"
                className={`px-3.5 py-1.5 rounded-full text-xs font-bold border transition ${
                  !categorySlug
                    ? 'bg-brand-main text-white border-brand-main shadow-xs'
                    : 'bg-white border-border text-txt-secondary hover:border-brand-main/50 hover:text-txt-primary'
                }`}
              >
                Todos os artigos
              </Link>
              {categories.map(c => (
                <Link
                  key={c.category_id}
                  to={`/blog/categoria/${c.slug}`}
                  className={`px-3.5 py-1.5 rounded-full text-xs font-bold border transition ${
                    categorySlug === c.slug
                      ? 'bg-brand-main text-white border-brand-main shadow-xs'
                      : 'bg-white border-border text-txt-secondary hover:border-brand-main/50 hover:text-txt-primary'
                  }`}
                >
                  {c.name} {c.posts_count > 0 ? `(${c.posts_count})` : ''}
                </Link>
              ))}
            </div>

            <form onSubmit={onSearchSubmit} className="relative w-full md:w-72">
              <Search className="w-4 h-4 text-txt-secondary absolute left-3.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchInput}
                onChange={e => setSearchInput(e.target.value)}
                placeholder="Pesquisar no blog..."
                className="w-full pl-10 pr-8 py-2 rounded-full border border-border bg-bg-secondary/50 text-sm focus:bg-white focus:outline-none focus:border-brand-main"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput('');
                    const next = new URLSearchParams(searchParams);
                    next.delete('q');
                    setSearchParams(next);
                  }}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-txt-secondary hover:text-txt-primary"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </form>
          </div>

          {(tagParam || qParam) && (
            <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
              <span className="text-txt-secondary">Filtros ativos:</span>
              {tagParam && (
                <button
                  type="button"
                  onClick={() => toggleTag(tagParam)}
                  className="inline-flex items-center gap-1 bg-orange-50 text-brand-main border border-orange-200 px-2.5 py-1 rounded-full font-bold"
                >
                  #{tagParam} <X className="w-3 h-3" />
                </button>
              )}
              {qParam && (
                <span className="bg-gray-100 text-txt-primary px-2.5 py-1 rounded-full font-semibold">
                  Busca: "{qParam}" ({total} resultado{total === 1 ? '' : 's'})
                </span>
              )}
            </div>
          )}
        </div>
      </section>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 md:py-10 space-y-10">
        {loading ? (
          <div className="py-20 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>
        ) : posts.length === 0 ? (
          <div className="bg-white rounded-2xl border border-border p-12 text-center space-y-3">
            <Newspaper className="w-12 h-12 text-gray-300 mx-auto" />
            <h2 className="font-heading font-bold text-xl text-txt-primary">Nenhum artigo encontrado</h2>
            <p className="text-sm text-txt-secondary max-w-md mx-auto">
              Ainda não há artigos publicados com os filtros selecionados. Em breve teremos novidades incríveis por aqui!
            </p>
            {(categorySlug || tagParam || qParam) && (
              <Link to="/blog" className="inline-flex items-center gap-1.5 text-sm font-bold text-brand-main hover:underline">
                Ver todos os artigos
              </Link>
            )}
          </div>
        ) : (
          <>
            {/* Artigo em Destaque */}
            {featured && !categorySlug && !tagParam && !qParam && pageParam === 1 && (
              <Link
                to={`/blog/${featured.slug}`}
                className="group grid grid-cols-1 lg:grid-cols-12 bg-white rounded-3xl border border-border overflow-hidden shadow-sm hover:shadow-xl hover:border-brand-main/30 transition-all"
                data-testid="blog-featured-card"
              >
                <div className="lg:col-span-7 relative min-h-[260px] lg:min-h-[380px] bg-bg-secondary overflow-hidden">
                  <img
                    src={featured.featured_image || FALLBACK_IMG}
                    alt={featured.featured_image_alt || featured.title}
                    className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                  />
                  <span className="absolute top-4 left-4 bg-brand-main text-white text-[11px] font-black uppercase tracking-wider px-3 py-1 rounded-full shadow">
                    Destaque
                  </span>
                </div>
                <div className="lg:col-span-5 p-6 md:p-8 flex flex-col justify-center">
                  {featured.category_name && (
                    <span
                      className="inline-block self-start text-[11px] font-bold px-2.5 py-0.5 rounded-full text-white mb-3"
                      style={{ backgroundColor: featured.category_color || '#f97316' }}
                    >
                      {featured.category_name}
                    </span>
                  )}
                  <h2 className="font-heading font-black text-2xl md:text-3xl text-txt-primary group-hover:text-brand-main transition leading-tight">
                    {featured.title}
                  </h2>
                  {featured.excerpt && (
                    <p className="text-sm text-txt-secondary mt-3 line-clamp-3 leading-relaxed">
                      {featured.excerpt}
                    </p>
                  )}
                  <div className="flex items-center gap-4 text-xs text-txt-secondary mt-5 pt-4 border-t border-border/70">
                    <span className="flex items-center gap-1"><Calendar className="w-3.5 h-3.5" /> {fmtDateBr(featured.published_at || featured.created_at)}</span>
                    <span className="flex items-center gap-1"><Clock className="w-3.5 h-3.5" /> {featured.reading_time_min || 1} min</span>
                  </div>
                  <div className="mt-4 inline-flex items-center gap-1.5 text-sm font-bold text-brand-main">
                    Ler artigo completo <ArrowRight className="w-4 h-4 group-hover:translate-x-1 transition-transform" />
                  </div>
                </div>
              </Link>
            )}

            {/* Grid de Artigos */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {gridPosts.map(post => (
                <article
                  key={post.post_id}
                  className="group bg-white rounded-2xl border border-border overflow-hidden hover:shadow-lg hover:border-brand-main/30 transition-all flex flex-col"
                >
                  <Link to={`/blog/${post.slug}`} className="relative aspect-[16/10] bg-bg-secondary overflow-hidden block">
                    <img
                      src={post.featured_image || FALLBACK_IMG}
                      alt={post.featured_image_alt || post.title}
                      loading="lazy"
                      className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                    />
                    {post.category_name && (
                      <span
                        className="absolute top-3 left-3 text-[10px] font-bold uppercase tracking-wider px-2.5 py-1 rounded-full text-white shadow-xs"
                        style={{ backgroundColor: post.category_color || '#f97316' }}
                      >
                        {post.category_name}
                      </span>
                    )}
                  </Link>
                  <div className="p-5 flex-1 flex flex-col">
                    <div className="flex items-center gap-3 text-[11px] text-txt-secondary mb-2">
                      <span className="flex items-center gap-1"><Calendar className="w-3 h-3" /> {fmtDateBr(post.published_at || post.created_at)}</span>
                      <span className="flex items-center gap-1"><Clock className="w-3 h-3" /> {post.reading_time_min || 1} min</span>
                    </div>
                    <Link to={`/blog/${post.slug}`} className="font-heading font-black text-lg text-txt-primary group-hover:text-brand-main transition line-clamp-2 leading-snug">
                      {post.title}
                    </Link>
                    {post.excerpt && (
                      <p className="text-xs text-txt-secondary mt-2 line-clamp-3 leading-relaxed flex-1">
                        {post.excerpt}
                      </p>
                    )}
                    <div className="mt-4 pt-3 border-t border-border/60 flex items-center justify-between">
                      <span className="text-xs font-semibold text-txt-secondary truncate">{post.author_name || 'Equipe OxxPharma'}</span>
                      <Link to={`/blog/${post.slug}`} className="text-xs font-bold text-brand-main inline-flex items-center gap-1 hover:underline shrink-0">
                        Ler mais <ArrowRight className="w-3.5 h-3.5" />
                      </Link>
                    </div>
                  </div>
                </article>
              ))}
            </div>

            {/* Paginação */}
            {pages > 1 && (
              <div className="flex justify-center gap-2 pt-4">
                {Array.from({ length: pages }, (_, i) => i + 1).map(p => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => goPage(p)}
                    className={`w-10 h-10 rounded-xl font-bold text-sm border transition ${
                      p === pageParam
                        ? 'bg-brand-main text-white border-brand-main shadow-xs'
                        : 'bg-white border-border text-txt-primary hover:border-brand-main'
                    }`}
                  >
                    {p}
                  </button>
                ))}
              </div>
            )}
          </>
        )}

        {/* Nuvem de Tags */}
        {tags.length > 0 && (
          <div className="bg-white rounded-2xl border border-border p-5">
            <div className="text-xs font-bold uppercase tracking-wider text-txt-secondary mb-3 flex items-center gap-1.5">
              <Tag className="w-3.5 h-3.5 text-brand-main" /> Assuntos populares
            </div>
            <div className="flex flex-wrap gap-2">
              {tags.map(t => (
                <button
                  key={t.tag}
                  type="button"
                  onClick={() => toggleTag(t.tag)}
                  className={`text-xs px-3 py-1 rounded-full border font-semibold transition ${
                    tagParam === t.tag
                      ? 'bg-brand-main text-white border-brand-main'
                      : 'bg-bg-secondary/60 border-border text-txt-secondary hover:border-brand-main hover:text-brand-main'
                  }`}
                >
                  #{t.tag} ({t.count})
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
