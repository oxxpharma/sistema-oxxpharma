import React, { useEffect, useState, useCallback } from 'react';
import { api } from '../../lib/api';
import { formatCurrency, formatDateTime } from '../../lib/utils';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import Pagination from '../../components/admin/Pagination';
import {
  ShoppingCart, Search, Mail, MessageCircle, Eye, Trash2, Loader2, X,
  MapPin, Monitor, Smartphone, Clock, CheckCircle2, Send, RefreshCw, User, Shield
} from 'lucide-react';
import { toast } from 'sonner';

const STATUS_BADGE = {
  active: { label: 'Abandonado', variant: 'warning' },
  abandoned: { label: 'Abandonado', variant: 'warning' },
  contacted: { label: 'Contatado', variant: 'info' },
  recovered: { label: 'Recuperado', variant: 'success' },
};

const formatPhoneDisplay = (p) => {
  if (!p) return null;
  const d = String(p).replace(/\D/g, '');
  if (d.length === 13 && d.startsWith('55')) return `(${d.slice(2, 4)}) ${d.slice(4, 9)}-${d.slice(9)}`;
  if (d.length === 11) return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
  if (d.length === 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return p;
};

export default function AdminAbandonedCarts() {
  const [carts, setCarts] = useState([]);
  const [stats, setStats] = useState({});
  const [templates, setTemplates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [minMinutes, setMinMinutes] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [total, setTotal] = useState(0);

  const [selected, setSelected] = useState(null);
  const [emailModal, setEmailModal] = useState(null);

  const load = useCallback(async (targetPage = page) => {
    setLoading(true);
    try {
      const q = new URLSearchParams();
      q.set('status', statusFilter);
      q.set('min_minutes', String(minMinutes));
      if (search.trim()) q.set('search', search.trim());
      q.set('page', String(targetPage));
      q.set('limit', '20');
      const [res, tplRes] = await Promise.all([
        api.get(`/api/admin/abandoned-carts?${q}`),
        templates.length ? Promise.resolve({ templates }) : api.get('/api/admin/abandoned-carts/templates').catch(() => ({ templates: [] })),
      ]);
      setCarts(res.carts || []);
      setStats(res.stats || {});
      setTotal(res.total || 0);
      setPages(res.pages || 1);
      setPage(res.page || targetPage);
      if (tplRes?.templates) setTemplates(tplRes.templates);
    } catch (e) {
      toast.error(e.message || 'Erro ao carregar carrinhos abandonados');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, minMinutes, search, page, templates]);

  useEffect(() => { load(1); /* eslint-disable-next-line */ }, [statusFilter, minMinutes]);

  const openWhatsApp = async (cart) => {
    if (!cart.customer_phone) {
      toast.error('Este carrinho não possui número de telefone coletado.');
      return;
    }
    try {
      const res = await api.post(`/api/admin/abandoned-carts/${cart.cart_id}/log-whatsapp`, {});
      if (res?.whatsapp_url) {
        window.open(res.whatsapp_url, '_blank', 'noopener,noreferrer');
        toast.success('WhatsApp aberto e contato registrado!');
        load(page);
      }
    } catch (e) {
      toast.error(e.message || 'Erro ao preparar mensagem do WhatsApp');
    }
  };

  const deleteCart = async (cart) => {
    if (!window.confirm('Remover este registro de carrinho abandonado?')) return;
    try {
      await api.del(`/api/admin/abandoned-carts/${cart.cart_id}`);
      toast.success('Registro removido');
      if (selected?.cart_id === cart.cart_id) setSelected(null);
      load(page);
    } catch (e) {
      toast.error(e.message || 'Erro ao remover');
    }
  };

  return (
    <div className="space-y-6" data-testid="admin-abandoned-carts">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="font-heading font-black text-3xl text-txt-primary flex items-center gap-3">
            <ShoppingCart className="w-7 h-7 text-brand-main" /> Carrinhos Abandonados
          </h1>
          <p className="text-sm text-txt-secondary mt-1 flex items-center gap-1.5">
            <Shield className="w-3.5 h-3.5 text-emerald-600" />
            Monitoramento em conformidade com a LGPD · recupere vendas por E-mail ou WhatsApp.
          </p>
        </div>
        <Button variant="outline" onClick={() => load(page)} className="flex items-center gap-2">
          <RefreshCw className="w-4 h-4" /> Atualizar
        </Button>
      </div>

      {/* KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-border p-4">
          <div className="text-xs font-bold uppercase text-txt-secondary">Abandonados em Aberto</div>
          <div className="text-2xl font-heading font-black text-amber-600 mt-1">{stats.total_abandoned || 0}</div>
          <div className="text-xs text-txt-secondary mt-0.5">
            {stats.with_email || 0} com e-mail · {stats.with_phone || 0} com WhatsApp
          </div>
        </div>
        <div className="bg-white rounded-xl border border-border p-4">
          <div className="text-xs font-bold uppercase text-txt-secondary">Valor em Aberto</div>
          <div className="text-2xl font-heading font-black text-brand-main mt-1">{formatCurrency(stats.total_value_abandoned || 0)}</div>
          <div className="text-xs text-txt-secondary mt-0.5">{stats.total_contacted || 0} já contatado(s)</div>
        </div>
        <div className="bg-white rounded-xl border border-border p-4">
          <div className="text-xs font-bold uppercase text-txt-secondary">Carrinhos Recuperados</div>
          <div className="text-2xl font-heading font-black text-emerald-600 mt-1">{stats.total_recovered || 0}</div>
          <div className="text-xs text-emerald-700 font-semibold mt-0.5">{formatCurrency(stats.recovered_value || 0)} recuperados</div>
        </div>
        <div className="bg-white rounded-xl border border-border p-4">
          <div className="text-xs font-bold uppercase text-txt-secondary">Taxa de Recuperação</div>
          <div className="text-2xl font-heading font-black text-slate-800 mt-1">{stats.recovery_rate_pct || 0}%</div>
          <div className="text-xs text-txt-secondary mt-0.5">Pedidos concluídos após abandono</div>
        </div>
      </div>

      {/* Filtros */}
      <div className="bg-white rounded-xl border border-border p-4 flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && load(1)}
            placeholder="Buscar por nome, e-mail, telefone, CEP ou produto..."
            className="w-full h-10 pl-9 pr-3 bg-bg-secondary border border-border rounded-lg text-sm"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="h-10 px-3 bg-bg-secondary border border-border rounded-lg text-sm font-medium"
        >
          <option value="all">Todos os status</option>
          <option value="abandoned">Apenas Abandonados</option>
          <option value="contacted">Contatados</option>
          <option value="recovered">Recuperados</option>
        </select>
        <select
          value={minMinutes}
          onChange={(e) => setMinMinutes(Number(e.target.value))}
          className="h-10 px-3 bg-bg-secondary border border-border rounded-lg text-sm font-medium"
        >
          <option value={0}>Qualquer tempo (inclui recentes)</option>
          <option value={15}>Inativos há +15 minutos</option>
          <option value={60}>Inativos há +1 hora</option>
          <option value={1440}>Inativos há +24 horas</option>
        </select>
        <Button variant="outline" onClick={() => load(1)}>Buscar</Button>
      </div>

      {/* Tabela */}
      {loading ? (
        <div className="p-12 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>
      ) : (
        <div className="bg-white rounded-xl border border-border overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-bg-secondary text-xs uppercase text-txt-secondary">
                <tr>
                  <th className="text-left p-3">Cliente / Contato</th>
                  <th className="text-left p-3">Produtos no Carrinho</th>
                  <th className="text-left p-3">Localização &amp; Origem</th>
                  <th className="text-left p-3">Última Atividade</th>
                  <th className="text-right p-3">Subtotal</th>
                  <th className="text-center p-3">Status</th>
                  <th className="text-right p-3">Recuperar / Ações</th>
                </tr>
              </thead>
              <tbody>
                {carts.map((c) => {
                  const st = STATUS_BADGE[c.status] || STATUS_BADGE.abandoned;
                  const loc = [c.city, c.state].filter(Boolean).join('/');
                  return (
                    <tr key={c.cart_id} className="border-t border-border hover:bg-bg-secondary/40" data-testid={`abandoned-row-${c.cart_id}`}>
                      <td className="p-3">
                        <div className="font-semibold text-txt-primary flex items-center gap-1.5">
                          <User className="w-3.5 h-3.5 text-txt-secondary shrink-0" />
                          {c.customer_name || <span className="italic text-txt-secondary font-normal">Visitante não identificado</span>}
                        </div>
                        {c.customer_email && <div className="text-xs text-txt-secondary">{c.customer_email}</div>}
                        {c.customer_phone && (
                          <div className="text-xs font-mono text-emerald-700 font-semibold mt-0.5">
                            📱 {formatPhoneDisplay(c.customer_phone)}
                          </div>
                        )}
                      </td>
                      <td className="p-3">
                        <div className="space-y-1 max-w-xs">
                          {(c.items || []).slice(0, 2).map((it, idx) => (
                            <div key={idx} className="text-xs truncate">
                              <span className="font-bold">{it.quantity}x</span> {it.name}
                              {it.variation_label && <span className="text-orange-700 ml-1">({it.variation_label})</span>}
                            </div>
                          ))}
                          {(c.items || []).length > 2 && (
                            <div className="text-[11px] text-txt-secondary font-semibold">
                              + {(c.items || []).length - 2} outro(s) item(ns)
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="p-3 text-xs">
                        {(loc || c.cep) ? (
                          <div className="flex items-center gap-1 font-medium text-txt-primary">
                            <MapPin className="w-3.5 h-3.5 text-brand-main shrink-0" />
                            <span>{loc || 'Brasil'}{c.cep ? ` · CEP ${c.cep}` : ''}</span>
                          </div>
                        ) : (
                          <span className="text-txt-secondary">—</span>
                        )}
                        <div className="text-[11px] text-txt-secondary flex items-center gap-1.5 mt-0.5">
                          {c.device_type === 'Celular / Tablet' ? <Smartphone className="w-3 h-3" /> : <Monitor className="w-3 h-3" />}
                          <span>{c.device_type || 'Web'}</span>
                          {c.last_page && <span className="font-mono text-[10px]">· {c.last_page}</span>}
                        </div>
                      </td>
                      <td className="p-3 text-xs text-txt-secondary">
                        <div className="flex items-center gap-1">
                          <Clock className="w-3.5 h-3.5" />
                          {formatDateTime(c.last_activity_at || c.updated_at)}
                        </div>
                        {c.contact_history?.length > 0 && (
                          <div className="text-[10px] text-indigo-700 font-semibold mt-0.5">
                            {c.contact_history.length} contato(s) enviado(s)
                          </div>
                        )}
                      </td>
                      <td className="p-3 text-right font-bold text-txt-primary">{formatCurrency(c.subtotal)}</td>
                      <td className="p-3 text-center"><Badge variant={st.variant}>{st.label}</Badge></td>
                      <td className="p-3 text-right whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => setSelected(c)}
                          className="p-2 hover:bg-bg-secondary rounded"
                          title="Ver detalhes completos"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          disabled={!c.customer_email}
                          onClick={() => setEmailModal(c)}
                          className={`p-2 rounded ml-1 ${c.customer_email ? 'hover:bg-blue-50 text-blue-600' : 'text-gray-300 cursor-not-allowed'}`}
                          title={c.customer_email ? 'Enviar e-mail de recuperação (3 modelos)' : 'Sem e-mail coletado'}
                          data-testid={`abandoned-email-btn-${c.cart_id}`}
                        >
                          <Mail className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          disabled={!c.customer_phone}
                          onClick={() => openWhatsApp(c)}
                          className={`p-2 rounded ml-1 ${c.customer_phone ? 'hover:bg-emerald-50 text-[#25D366]' : 'text-gray-300 cursor-not-allowed'}`}
                          title={c.customer_phone ? 'Enviar mensagem no WhatsApp' : 'Sem telefone coletado'}
                          data-testid={`abandoned-wa-btn-${c.cart_id}`}
                        >
                          <MessageCircle className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => deleteCart(c)}
                          className="p-2 hover:bg-red-50 rounded ml-1 text-red-500"
                          title="Remover registro"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
                {carts.length === 0 && (
                  <tr>
                    <td colSpan={7} className="p-10 text-center text-txt-secondary">
                      Nenhum carrinho abandonado encontrado com os filtros atuais.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="px-4 pb-4">
            <Pagination page={page} pages={pages} total={total} limit={20} onChange={(p) => load(p)} />
          </div>
        </div>
      )}

      {/* Modal de Detalhes */}
      {selected && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={() => setSelected(null)}>
          <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="sticky top-0 bg-white border-b border-border p-5 flex items-center justify-between">
              <div>
                <h2 className="font-heading font-black text-lg">Detalhes do Carrinho Abandonado</h2>
                <div className="text-xs text-txt-secondary font-mono">{selected.cart_id}</div>
              </div>
              <button onClick={() => setSelected(null)}><X className="w-5 h-5" /></button>
            </div>
            <div className="p-5 space-y-5 text-sm">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 bg-bg-secondary/50 p-4 rounded-xl border border-border">
                <div className="space-y-1">
                  <div className="text-xs font-bold uppercase text-txt-secondary">Dados do Cliente</div>
                  <div className="font-bold">{selected.customer_name || 'Visitante anônimo'}</div>
                  <div className="text-xs text-txt-secondary">E-mail: {selected.customer_email || '—'}</div>
                  <div className="text-xs text-txt-secondary">WhatsApp/Tel: {formatPhoneDisplay(selected.customer_phone) || '—'}</div>
                  {selected.customer_cpf && <div className="text-xs font-mono text-txt-secondary">CPF: {selected.customer_cpf}</div>}
                </div>
                <div className="space-y-1">
                  <div className="text-xs font-bold uppercase text-txt-secondary">Localização &amp; Sessão</div>
                  <div className="text-xs"><b>Local:</b> {[selected.city, selected.state].filter(Boolean).join('/') || '—'} {selected.cep ? `(CEP ${selected.cep})` : ''}</div>
                  <div className="text-xs"><b>Dispositivo:</b> {selected.device_type || '—'} {selected.screen ? `(${selected.screen})` : ''}</div>
                  <div className="text-xs"><b>Última página:</b> <span className="font-mono">{selected.last_page || '—'}</span></div>
                  <div className="text-xs"><b>Criado em:</b> {formatDateTime(selected.created_at)}</div>
                  <div className="text-xs"><b>Última atividade:</b> {formatDateTime(selected.last_activity_at)}</div>
                  {selected.utm_source && <div className="text-xs"><b>UTM:</b> {selected.utm_source} / {selected.utm_medium || '-'} / {selected.utm_campaign || '-'}</div>}
                </div>
              </div>

              <div>
                <div className="text-xs font-bold uppercase text-txt-secondary mb-2">Itens no Carrinho ({selected.items_count || 0})</div>
                <div className="space-y-2">
                  {(selected.items || []).map((it, idx) => (
                    <div key={idx} className="flex items-center gap-3 p-2.5 bg-bg-secondary rounded-lg border border-border/60">
                      <img src={it.image || 'https://images.unsplash.com/photo-1587854692152-cbe660dbde88?w=100'} alt="" className="w-12 h-12 rounded object-cover" />
                      <div className="flex-1 min-w-0">
                        <div className="font-semibold truncate">{it.name}</div>
                        {it.variation_label && (
                          <span className="inline-block text-[11px] font-bold bg-orange-100 text-orange-800 px-2 py-0.5 rounded mt-0.5">
                            {it.variation_label}
                          </span>
                        )}
                        <div className="text-xs text-txt-secondary">{it.quantity}x {formatCurrency(it.price)}</div>
                      </div>
                      <div className="font-bold">{formatCurrency(it.total)}</div>
                    </div>
                  ))}
                </div>
                <div className="flex justify-between font-black text-base pt-3 mt-2 border-t border-border">
                  <span>Subtotal</span>
                  <span className="text-brand-main">{formatCurrency(selected.subtotal)}</span>
                </div>
              </div>

              {/* Ações rápidas */}
              <div className="flex flex-wrap gap-2 pt-2">
                {selected.customer_email && (
                  <Button onClick={() => { setEmailModal(selected); setSelected(null); }} className="flex items-center gap-2">
                    <Mail className="w-4 h-4" /> Enviar E-mail de Recuperação
                  </Button>
                )}
                {selected.customer_phone && (
                  <Button
                    variant="outline"
                    onClick={() => openWhatsApp(selected)}
                    className="border-[#25D366] text-emerald-700 hover:bg-emerald-50 flex items-center gap-2"
                  >
                    <MessageCircle className="w-4 h-4 text-[#25D366]" /> Enviar mensagem no WhatsApp
                  </Button>
                )}
              </div>

              {/* Histórico de contatos */}
              {selected.contact_history?.length > 0 && (
                <div className="pt-3 border-t border-border">
                  <div className="text-xs font-bold uppercase text-txt-secondary mb-2">Histórico de Tentativas de Recuperação</div>
                  <div className="space-y-1.5">
                    {selected.contact_history.map((h, i) => (
                      <div key={i} className="text-xs bg-slate-50 border border-border rounded-lg p-2.5 flex items-center justify-between gap-2">
                        <div>
                          <span className="font-bold uppercase text-[10px] px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 mr-2">
                            {h.channel}
                          </span>
                          <span>{h.template_name || h.subject || 'Mensagem enviada'}</span>
                          <span className="text-txt-secondary ml-2">por {h.sent_by}</span>
                        </div>
                        <span className="text-[11px] text-txt-secondary whitespace-nowrap">{formatDateTime(h.sent_at)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Modal de Envio de E-mail (3 Modelos) */}
      {emailModal && (
        <SendAbandonedEmailModal
          cart={emailModal}
          templates={templates}
          onClose={() => setEmailModal(null)}
          onSent={() => {
            setEmailModal(null);
            load(page);
          }}
        />
      )}
    </div>
  );
}

function SendAbandonedEmailModal({ cart, templates, onClose, onSent }) {
  const defaultTpl = templates[0] || {
    id: 'gentle_reminder',
    name: '1. Lembrete Gentil',
    subject: 'Você deixou alguns itens no seu carrinho na OxxPharma 🛒',
    intro: 'Olá {{customer_name}}, notamos que você deixou produtos no seu carrinho!',
    cta_text: 'Voltar para o meu carrinho',
  };
  const [tplId, setTplId] = useState(defaultTpl.id);
  const [subject, setSubject] = useState(defaultTpl.subject);
  const [introText, setIntroText] = useState(defaultTpl.intro);
  const [ctaText, setCtaText] = useState(defaultTpl.cta_text);
  const [couponCode, setCouponCode] = useState('');
  const [sending, setSending] = useState(false);

  const selectTemplate = (t) => {
    setTplId(t.id);
    setSubject(t.subject);
    setIntroText(t.intro);
    setCtaText(t.cta_text);
  };

  const handleSend = async (e) => {
    e.preventDefault();
    setSending(true);
    try {
      const res = await api.post(`/api/admin/abandoned-carts/${cart.cart_id}/send-email`, {
        template_id: tplId,
        subject,
        intro_text: introText,
        cta_text: ctaText,
        coupon_code: couponCode.trim() || undefined,
      });
      if (res?.email_result?.sent) {
        toast.success(`E-mail enviado com sucesso para ${cart.customer_email}!`);
      } else {
        toast.info(`Registro salvo (verifique se o serviço de e-mail Resend está ativo em Emails).`);
      }
      onSent?.();
    } catch (err) {
      toast.error(err.message || 'Erro ao enviar e-mail');
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-2xl max-w-xl w-full max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="p-5 border-b border-border flex items-center justify-between">
          <div>
            <h2 className="font-heading font-black text-lg flex items-center gap-2">
              <Mail className="w-5 h-5 text-brand-main" /> Enviar E-mail de Recuperação
            </h2>
            <p className="text-xs text-txt-secondary">
              Destinatário: <strong>{cart.customer_name || 'Cliente'}</strong> ({cart.customer_email})
            </p>
          </div>
          <button onClick={onClose}><X className="w-5 h-5" /></button>
        </div>

        <form onSubmit={handleSend} className="p-5 space-y-4">
          <div>
            <label className="text-xs font-bold uppercase text-txt-secondary block mb-2">Escolha um dos 3 modelos prontos</label>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              {templates.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => selectTemplate(t)}
                  className={`p-3 rounded-xl border-2 text-left transition ${
                    tplId === t.id ? 'border-brand-main bg-brand-light' : 'border-border hover:border-brand-main/40'
                  }`}
                >
                  <div className="text-xs font-bold text-txt-primary">{t.name}</div>
                  {t.badge && <span className="inline-block mt-1 text-[10px] font-bold px-1.5 py-0.5 rounded bg-white border border-border text-brand-main">{t.badge}</span>}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="text-xs font-bold block mb-1">Assunto do e-mail</label>
            <input
              type="text"
              required
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              className="w-full px-3 py-2 border border-border rounded-lg text-sm font-semibold"
            />
          </div>

          <div>
            <label className="text-xs font-bold block mb-1">Mensagem principal</label>
            <textarea
              rows={4}
              required
              value={introText}
              onChange={(e) => setIntroText(e.target.value)}
              className="w-full px-3 py-2 border border-border rounded-lg text-sm"
            />
            <span className="text-[11px] text-txt-secondary">A tabela com os produtos do carrinho e o botão de retorno serão inseridos automaticamente.</span>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-bold block mb-1">Texto do botão</label>
              <input
                type="text"
                value={ctaText}
                onChange={(e) => setCtaText(e.target.value)}
                className="w-full px-3 py-2 border border-border rounded-lg text-sm"
              />
            </div>
            <div>
              <label className="text-xs font-bold block mb-1">Cupom incentivo (opcional)</label>
              <input
                type="text"
                value={couponCode}
                onChange={(e) => setCouponCode(e.target.value.toUpperCase())}
                placeholder="Ex: VOLTEI10"
                className="w-full px-3 py-2 border border-border rounded-lg text-sm font-mono uppercase"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-3 border-t border-border">
            <Button type="button" variant="ghost" onClick={onClose}>Cancelar</Button>
            <Button type="submit" loading={sending} className="flex items-center gap-2">
              <Send className="w-4 h-4" /> Enviar E-mail Agora
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
