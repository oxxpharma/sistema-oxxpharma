import React, { useEffect, useState, useCallback } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Newspaper, Plus, Search, Edit3, Trash2, Copy, Eye, CheckCircle2,
  XCircle, Clock, FolderTree, MessageSquare, Loader2, Pin, Star, BarChart3
} from 'lucide-react';
import { api } from '../../lib/api';
import { Button } from '../../components/ui/Button';
import { toast } from 'sonner';

const STATUS_BADGE = {
  published: { label: 'Publicado', cls: 'bg-emerald-100 text-emerald-800 border-emerald-200' },
  draft: { label: 'Rascunho', cls: 'bg-gray-100 text-gray-700 border-gray-200' },
  scheduled: { label: 'Agendado', cls: 'bg-sky-100 text-sky-800 border-sky-200' },
  archived: { label: 'Arquivado', cls: 'bg-amber-100 text-amber-800 border-amber-200' },
};

function fmtDate(iso) {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch { return iso; }
}

export default function AdminBlogList() {
  const navigate = useNavigate();
  const [tab, setTab] = useState('posts'); // posts | categories | comments

  // Posts
  const [posts, setPosts] = useState([]);
  const [kpis, setKpis] = useState({});
  const [loadingPosts, setLoadingPosts] = useState(true);
  const [statusFilter, setStatusFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [search, setSearch] = useState('');

  // Categories
  const [categories, setCategories] = useState([]);
  const [catForm, setCatForm] = useState({ category_id: null, name: '', slug: '', description: '', color: '#f97316', order: 0 });
  const [savingCat, setSavingCat] = useState(false);

  // Comments
  const [comments, setComments] = useState([]);
  const [commentFilter, setCommentFilter] = useState('pending');
  const [loadingComments, setLoadingComments] = useState(false);

  const loadCategories = useCallback(async () => {
    try {
      const r = await api.get('/api/admin/blog/categories');
      setCategories(r.categories || []);
    } catch { /* ignore */ }
  }, []);

  const loadPosts = useCallback(async () => {
    setLoadingPosts(true);
    try {
      const qs = new URLSearchParams({ status: statusFilter, limit: '50' });
      if (categoryFilter) qs.set('category_id', categoryFilter);
      if (search.trim()) qs.set('search', search.trim());
      const r = await api.get(`/api/admin/blog/posts?${qs.toString()}`);
      setPosts(r.posts || []);
      setKpis(r.kpis || {});
    } catch (e) {
      toast.error(e.message || 'Erro ao carregar artigos');
    } finally {
      setLoadingPosts(false);
    }
  }, [statusFilter, categoryFilter, search]);

  const loadComments = useCallback(async () => {
    setLoadingComments(true);
    try {
      const r = await api.get(`/api/admin/blog/comments?status=${commentFilter}`);
      setComments(r.comments || []);
    } catch (e) {
      toast.error(e.message || 'Erro ao carregar comentários');
    } finally {
      setLoadingComments(false);
    }
  }, [commentFilter]);

  useEffect(() => { loadCategories(); }, [loadCategories]);
  useEffect(() => { if (tab === 'posts') loadPosts(); }, [tab, loadPosts]);
  useEffect(() => { if (tab === 'comments') loadComments(); }, [tab, loadComments]);

  const duplicatePost = async (postId) => {
    try {
      const r = await api.post(`/api/admin/blog/posts/${postId}/duplicate`, {});
      toast.success('Artigo duplicado como rascunho!');
      if (r.post?.post_id) navigate(`/backoffice/blog/${r.post.post_id}`);
      else loadPosts();
    } catch (e) { toast.error(e.message); }
  };

  const deletePost = async (post) => {
    if (!window.confirm(`Excluir permanentemente o artigo "${post.title}"?`)) return;
    try {
      await api.del(`/api/admin/blog/posts/${post.post_id}`);
      toast.success('Artigo excluído');
      loadPosts();
    } catch (e) { toast.error(e.message); }
  };

  const saveCategory = async (e) => {
    e.preventDefault();
    if (!catForm.name.trim()) { toast.error('Informe o nome da categoria'); return; }
    setSavingCat(true);
    try {
      if (catForm.category_id) {
        await api.put(`/api/admin/blog/categories/${catForm.category_id}`, catForm);
        toast.success('Categoria atualizada');
      } else {
        await api.post('/api/admin/blog/categories', catForm);
        toast.success('Categoria criada');
      }
      setCatForm({ category_id: null, name: '', slug: '', description: '', color: '#f97316', order: 0 });
      loadCategories();
    } catch (err) { toast.error(err.message); }
    finally { setSavingCat(false); }
  };

  const deleteCategory = async (cat) => {
    if (!window.confirm(`Excluir a categoria "${cat.name}"? Os artigos continuarão existindo sem categoria.`)) return;
    try {
      await api.del(`/api/admin/blog/categories/${cat.category_id}`);
      toast.success('Categoria removida');
      loadCategories();
    } catch (e) { toast.error(e.message); }
  };

  const moderateComment = async (cid, nextStatus) => {
    try {
      await api.put(`/api/admin/blog/comments/${cid}`, { status: nextStatus });
      toast.success(nextStatus === 'approved' ? 'Comentário aprovado!' : 'Comentário rejeitado');
      loadComments();
      loadPosts();
    } catch (e) { toast.error(e.message); }
  };

  const deleteComment = async (cid) => {
    if (!window.confirm('Excluir este comentário permanentemente?')) return;
    try {
      await api.del(`/api/admin/blog/comments/${cid}`);
      toast.success('Comentário excluído');
      loadComments();
    } catch (e) { toast.error(e.message); }
  };

  return (
    <div className="space-y-6" data-testid="admin-blog-list">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-heading font-black text-2xl md:text-3xl text-txt-primary flex items-center gap-2.5">
            <Newspaper className="w-7 h-7 text-brand-main" />
            Blog & Artigos (SEO)
          </h1>
          <p className="text-sm text-txt-secondary mt-0.5">
            Gerencie postagens estilo WordPress com editor de blocos, otimização de imagens WebP, categorias, comentários e SEO completo para o Google.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <a
            href="/blog"
            target="_blank"
            rel="noreferrer"
            className="px-3.5 py-2 rounded-xl border border-border bg-white hover:bg-bg-secondary text-sm font-semibold inline-flex items-center gap-1.5"
          >
            <Eye className="w-4 h-4 text-brand-main" /> Ver Blog
          </a>
          <Button onClick={() => navigate('/backoffice/blog/novo')} data-testid="new-blog-post-btn">
            <Plus className="w-4 h-4" /> Novo Artigo
          </Button>
        </div>
      </div>

      {/* KPIs */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <KpiCard icon={CheckCircle2} label="Publicados" value={kpis.published ?? 0} color="text-emerald-600" />
        <KpiCard icon={Edit3} label="Rascunhos" value={kpis.draft ?? 0} color="text-gray-600" />
        <KpiCard icon={Clock} label="Agendados" value={kpis.scheduled ?? 0} color="text-sky-600" />
        <KpiCard icon={BarChart3} label="Visualizações" value={kpis.total_views ?? 0} color="text-brand-main" />
        <KpiCard icon={MessageSquare} label="Coment. pendentes" value={kpis.pending_comments ?? 0} color="text-amber-600" />
      </div>

      {/* Tabs estilo WordPress */}
      <div className="flex gap-2 border-b border-border">
        {[
          { key: 'posts', label: 'Todos os Artigos', icon: Newspaper },
          { key: 'categories', label: `Categorias (${categories.length})`, icon: FolderTree },
          { key: 'comments', label: `Comentários${kpis.pending_comments ? ` (${kpis.pending_comments})` : ''}`, icon: MessageSquare },
        ].map(t => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={`px-4 py-2.5 text-sm font-bold border-b-2 flex items-center gap-2 transition ${
              tab === t.key ? 'border-brand-main text-brand-main' : 'border-transparent text-txt-secondary hover:text-txt-primary'
            }`}
          >
            <t.icon className="w-4 h-4" /> {t.label}
          </button>
        ))}
      </div>

      {/* TAB 1: POSTS */}
      {tab === 'posts' && (
        <div className="bg-white rounded-2xl border border-border overflow-hidden">
          <div className="p-4 border-b border-border flex flex-wrap items-center justify-between gap-3">
            <div className="relative flex-1 min-w-[220px] max-w-sm">
              <Search className="w-4 h-4 text-txt-secondary absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={e => setSearch(e.target.value)}
                placeholder="Buscar por título, slug, tag..."
                className="w-full pl-9 pr-3 py-2 border border-border rounded-xl text-sm"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <select
                value={statusFilter}
                onChange={e => setStatusFilter(e.target.value)}
                className="px-3 py-2 border border-border rounded-xl text-sm bg-white"
              >
                <option value="all">Todos os status</option>
                <option value="published">Publicados</option>
                <option value="draft">Rascunhos</option>
                <option value="scheduled">Agendados</option>
                <option value="archived">Arquivados</option>
              </select>
              <select
                value={categoryFilter}
                onChange={e => setCategoryFilter(e.target.value)}
                className="px-3 py-2 border border-border rounded-xl text-sm bg-white"
              >
                <option value="">Todas as categorias</option>
                {categories.map(c => <option key={c.category_id} value={c.category_id}>{c.name}</option>)}
              </select>
            </div>
          </div>

          {loadingPosts ? (
            <div className="p-12 text-center"><Loader2 className="w-6 h-6 animate-spin inline text-brand-main" /></div>
          ) : posts.length === 0 ? (
            <div className="p-12 text-center space-y-3">
              <Newspaper className="w-10 h-10 text-gray-300 mx-auto" />
              <div className="font-bold text-txt-primary">Nenhum artigo encontrado</div>
              <p className="text-xs text-txt-secondary">Crie seu primeiro artigo otimizado para o Google clicando em "Novo Artigo".</p>
              <Button size="sm" onClick={() => navigate('/backoffice/blog/novo')}><Plus className="w-4 h-4" /> Criar Artigo</Button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-bg-secondary/60 text-xs uppercase text-txt-secondary">
                  <tr>
                    <th className="text-left px-4 py-3">Artigo</th>
                    <th className="text-left px-4 py-3">Categoria</th>
                    <th className="text-center px-4 py-3">Status</th>
                    <th className="text-center px-4 py-3">SEO / Leitura</th>
                    <th className="text-center px-4 py-3">Views</th>
                    <th className="text-left px-4 py-3">Atualizado</th>
                    <th className="text-right px-4 py-3">Ações</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {posts.map(p => {
                    const st = STATUS_BADGE[p.status] || STATUS_BADGE.draft;
                    return (
                      <tr key={p.post_id} className="hover:bg-bg-secondary/30">
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-3">
                            {p.featured_image ? (
                              <img src={p.featured_image} alt="" className="w-14 h-10 rounded-lg object-cover border border-border shrink-0" />
                            ) : (
                              <div className="w-14 h-10 rounded-lg bg-bg-secondary flex items-center justify-center shrink-0 text-txt-secondary">
                                <Newspaper className="w-4 h-4" />
                              </div>
                            )}
                            <div className="min-w-0">
                              <Link to={`/backoffice/blog/${p.post_id}`} className="font-bold text-txt-primary hover:text-brand-main line-clamp-1 flex items-center gap-1.5">
                                {p.pinned && <Pin className="w-3.5 h-3.5 text-brand-main shrink-0" title="Fixado no topo" />}
                                {p.featured && <Star className="w-3.5 h-3.5 text-amber-500 fill-amber-400 shrink-0" title="Destaque na capa" />}
                                <span className="truncate">{p.title}</span>
                              </Link>
                              <div className="text-[11px] font-mono text-txt-secondary truncate">/blog/{p.slug}</div>
                            </div>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-xs">
                          {p.category_name ? (
                            <span
                              className="inline-block px-2 py-0.5 rounded-full font-bold text-white"
                              style={{ backgroundColor: p.category_color || '#f97316' }}
                            >
                              {p.category_name}
                            </span>
                          ) : <span className="text-txt-secondary">Sem categoria</span>}
                        </td>
                        <td className="px-4 py-3 text-center">
                          <span className={`inline-block text-[11px] font-bold px-2.5 py-0.5 rounded-full border ${st.cls}`}>
                            {st.label}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-center text-xs text-txt-secondary">
                          <div>{p.word_count || 0} palavras</div>
                          <div className="text-[11px]">{p.reading_time_min || 1} min leitura</div>
                        </td>
                        <td className="px-4 py-3 text-center font-mono font-bold text-xs">{p.views_count || 0}</td>
                        <td className="px-4 py-3 text-xs text-txt-secondary whitespace-nowrap">
                          {fmtDate(p.updated_at || p.created_at)}
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1">
                            <a
                              href={`/blog/${p.slug}${p.status !== 'published' ? '?preview=true' : ''}`}
                              target="_blank"
                              rel="noreferrer"
                              className="p-1.5 rounded-lg hover:bg-sky-50 text-sky-600"
                              title="Visualizar artigo"
                            >
                              <Eye className="w-4 h-4" />
                            </a>
                            <button
                              type="button"
                              onClick={() => navigate(`/backoffice/blog/${p.post_id}`)}
                              className="p-1.5 rounded-lg hover:bg-brand-light text-brand-main"
                              title="Editar"
                            >
                              <Edit3 className="w-4 h-4" />
                            </button>
                            <button
                              type="button"
                              onClick={() => duplicatePost(p.post_id)}
                              className="p-1.5 rounded-lg hover:bg-bg-secondary text-txt-secondary"
                              title="Duplicar artigo"
                            >
                              <Copy className="w-4 h-4" />
                            </button>
                            <button
                              type="button"
                              onClick={() => deletePost(p)}
                              className="p-1.5 rounded-lg hover:bg-red-50 text-red-500"
                              title="Excluir"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 2: CATEGORIES */}
      {tab === 'categories' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <form onSubmit={saveCategory} className="lg:col-span-5 bg-white rounded-2xl border border-border p-5 space-y-3 h-fit">
            <h2 className="font-heading font-bold text-base">
              {catForm.category_id ? 'Editar Categoria' : 'Nova Categoria do Blog'}
            </h2>
            <div>
              <label className="text-xs font-bold block mb-1">Nome *</label>
              <input
                type="text"
                required
                value={catForm.name}
                onChange={e => setCatForm(f => ({ ...f, name: e.target.value }))}
                placeholder="Ex: Dicas de Saúde"
                className="w-full px-3 py-2 border border-border rounded-xl text-sm"
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2">
                <label className="text-xs font-bold block mb-1">Slug (opcional)</label>
                <input
                  type="text"
                  value={catForm.slug}
                  onChange={e => setCatForm(f => ({ ...f, slug: e.target.value }))}
                  placeholder="auto-gerado"
                  className="w-full px-3 py-2 border border-border rounded-xl text-sm font-mono"
                />
              </div>
              <div>
                <label className="text-xs font-bold block mb-1">Cor</label>
                <input
                  type="color"
                  value={catForm.color || '#f97316'}
                  onChange={e => setCatForm(f => ({ ...f, color: e.target.value }))}
                  className="w-full h-10 rounded-xl border border-border p-1 cursor-pointer bg-white"
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-bold block mb-1">Descrição (usada também no SEO)</label>
              <textarea
                rows={3}
                value={catForm.description}
                onChange={e => setCatForm(f => ({ ...f, description: e.target.value }))}
                placeholder="Breve descrição dos artigos desta categoria..."
                className="w-full px-3 py-2 border border-border rounded-xl text-sm"
              />
            </div>
            <div className="flex gap-2">
              <Button type="submit" loading={savingCat}>{catForm.category_id ? 'Atualizar' : 'Criar Categoria'}</Button>
              {catForm.category_id && (
                <Button type="button" variant="ghost" onClick={() => setCatForm({ category_id: null, name: '', slug: '', description: '', color: '#f97316', order: 0 })}>
                  Cancelar
                </Button>
              )}
            </div>
          </form>

          <div className="lg:col-span-7 bg-white rounded-2xl border border-border overflow-hidden">
            <div className="px-5 py-3.5 border-b border-border font-heading font-bold text-sm">
              Categorias cadastradas
            </div>
            <div className="divide-y divide-border/70">
              {categories.map(c => (
                <div key={c.category_id} className="p-4 flex items-center justify-between gap-3 hover:bg-bg-secondary/30">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="w-3 h-3 rounded-full shrink-0" style={{ backgroundColor: c.color || '#f97316' }} />
                      <span className="font-bold text-sm text-txt-primary">{c.name}</span>
                      <span className="text-[11px] font-mono text-txt-secondary">/blog/categoria/{c.slug}</span>
                    </div>
                    {c.description && <p className="text-xs text-txt-secondary mt-0.5 line-clamp-2">{c.description}</p>}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-xs font-bold bg-bg-secondary px-2 py-0.5 rounded-full">{c.posts_count || 0} post(s)</span>
                    <button
                      type="button"
                      onClick={() => setCatForm({ category_id: c.category_id, name: c.name, slug: c.slug, description: c.description || '', color: c.color || '#f97316', order: c.order || 0 })}
                      className="p-1.5 rounded-lg hover:bg-brand-light text-brand-main"
                    >
                      <Edit3 className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteCategory(c)}
                      className="p-1.5 rounded-lg hover:bg-red-50 text-red-500"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: COMMENTS MODERATION */}
      {tab === 'comments' && (
        <div className="bg-white rounded-2xl border border-border overflow-hidden">
          <div className="p-4 border-b border-border flex items-center justify-between gap-3 flex-wrap">
            <h2 className="font-heading font-bold text-sm">Moderação de Comentários</h2>
            <div className="flex gap-1.5">
              {[
                { key: 'pending', label: 'Pendentes' },
                { key: 'approved', label: 'Aprovados' },
                { key: 'rejected', label: 'Rejeitados' },
                { key: 'all', label: 'Todos' },
              ].map(f => (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setCommentFilter(f.key)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                    commentFilter === f.key ? 'bg-brand-main text-white' : 'bg-bg-secondary text-txt-secondary hover:text-txt-primary'
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>
          {loadingComments ? (
            <div className="p-10 text-center"><Loader2 className="w-6 h-6 animate-spin inline text-brand-main" /></div>
          ) : comments.length === 0 ? (
            <div className="p-10 text-center text-sm text-txt-secondary">Nenhum comentário encontrado neste filtro.</div>
          ) : (
            <div className="divide-y divide-border/70">
              {comments.map(c => (
                <div key={c.comment_id} className="p-4 flex flex-col md:flex-row md:items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap text-xs">
                      <strong className="text-sm text-txt-primary">{c.author_name}</strong>
                      {c.author_email && <span className="text-txt-secondary">({c.author_email})</span>}
                      <span className="text-txt-secondary">· {fmtDate(c.created_at)}</span>
                      <span className={`px-2 py-0.5 rounded-full font-bold text-[10px] ${
                        c.status === 'approved' ? 'bg-emerald-100 text-emerald-800' :
                        c.status === 'rejected' ? 'bg-red-100 text-red-800' : 'bg-amber-100 text-amber-800'
                      }`}>
                        {c.status}
                      </span>
                    </div>
                    <div className="text-xs text-brand-main font-semibold">Artigo: {c.post_title || c.post_id}</div>
                    <p className="text-sm text-txt-primary whitespace-pre-line">{c.content}</p>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {c.status !== 'approved' && (
                      <button
                        type="button"
                        onClick={() => moderateComment(c.comment_id, 'approved')}
                        className="px-2.5 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-700 text-xs font-bold inline-flex items-center gap-1"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" /> Aprovar
                      </button>
                    )}
                    {c.status !== 'rejected' && (
                      <button
                        type="button"
                        onClick={() => moderateComment(c.comment_id, 'rejected')}
                        className="px-2.5 py-1.5 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-700 text-xs font-bold inline-flex items-center gap-1"
                      >
                        <XCircle className="w-3.5 h-3.5" /> Rejeitar
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => deleteComment(c.comment_id)}
                      className="p-1.5 rounded-lg hover:bg-red-50 text-red-500"
                      title="Excluir"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function KpiCard({ icon: Icon, label, value, color }) {
  return (
    <div className="bg-white rounded-2xl border border-border p-3.5 shadow-xs">
      <div className="flex items-center justify-between mb-1">
        <span className="text-[11px] font-bold text-txt-secondary">{label}</span>
        <Icon className={`w-4 h-4 ${color}`} />
      </div>
      <div className="font-heading font-black text-xl text-txt-primary">{value}</div>
    </div>
  );
}
