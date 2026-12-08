import React, { useEffect, useState, useCallback } from 'react';
import { Link } from 'react-router-dom';
import {
  Headphones, MessageSquare, Clock, Star, Users, Search, RefreshCw,
  Eye, X, Loader2, CheckCircle2, AlertCircle, Activity, Mail, Phone, Globe
} from 'lucide-react';
import { api } from '../../lib/api';
import { toast } from 'sonner';

function fmtDuration(sec) {
  if (sec === null || sec === undefined) return '—';
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m < 60) return `${m}m ${r}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function fmtDateTime(iso) {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString('pt-BR', {
      day: '2-digit', month: '2-digit', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    });
  } catch { return iso; }
}

const STATUS_BADGE = {
  active: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  queued: 'bg-amber-100 text-amber-800 border-amber-200',
  closed: 'bg-gray-100 text-gray-700 border-gray-200',
};
const STATUS_LABEL = {
  active: 'Em atendimento',
  queued: 'Na fila',
  closed: 'Encerrado',
};

export default function AdminChatMonitor() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [days, setDays] = useState(30);
  const [status, setStatus] = useState('all');
  const [agentId, setAgentId] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);

  const [transcriptModal, setTranscriptModal] = useState(null);
  const [loadingTranscript, setLoadingTranscript] = useState(false);

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({
        days: String(days),
        status,
        page: String(page),
        limit: '25',
      });
      if (agentId) qs.set('agent_id', agentId);
      if (search.trim()) qs.set('search', search.trim());
      const res = await api.get(`/api/admin/chat/monitor?${qs.toString()}`);
      setData(res);
    } catch (err) {
      toast.error(err.message || 'Erro ao carregar monitor de chat');
    } finally {
      setLoading(false);
    }
  }, [days, status, agentId, search, page]);

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  const openTranscript = async (sessionId) => {
    setLoadingTranscript(true);
    setTranscriptModal({ session_id: sessionId });
    try {
      const res = await api.get(`/api/admin/chat/sessions/${sessionId}`);
      setTranscriptModal(res);
    } catch (err) {
      toast.error(err.message || 'Erro ao abrir conversa');
      setTranscriptModal(null);
    } finally {
      setLoadingTranscript(false);
    }
  };

  const kpis = data?.kpis || {};
  const agents = data?.agents || [];
  const sessions = data?.sessions || [];

  return (
    <div className="space-y-6" data-testid="admin-chat-monitor">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-heading font-black text-2xl md:text-3xl text-txt-primary flex items-center gap-2.5">
            <Headphones className="w-7 h-7 text-brand-main" />
            Monitoramento de Atendimentos (Chat Online)
          </h1>
          <p className="text-sm text-txt-secondary mt-0.5">
            Acompanhe atendimentos em tempo real, fila de espera, desempenho das atendentes e histórico completo de conversas.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={days}
            onChange={(e) => { setDays(Number(e.target.value)); setPage(1); }}
            className="px-3 py-2 border border-border rounded-xl text-sm bg-white font-semibold"
          >
            <option value={7}>Últimos 7 dias</option>
            <option value={30}>Últimos 30 dias</option>
            <option value={90}>Últimos 90 dias</option>
            <option value={365}>Último ano</option>
          </select>
          <Link
            to="/backoffice/chat-atendimento"
            className="px-4 py-2 rounded-xl bg-brand-main hover:bg-orange-600 text-white font-bold text-sm flex items-center gap-2 transition"
          >
            <MessageSquare className="w-4 h-4" /> Abrir Área de Atendimento
          </Link>
          <button
            type="button"
            onClick={load}
            className="p-2.5 rounded-xl border border-border bg-white hover:bg-bg-secondary"
            title="Atualizar dados"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* KPIs */}
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3">
        <KpiCard icon={MessageSquare} label={`Total (${days}d)`} value={kpis.total_period ?? 0} color="text-brand-main" />
        <KpiCard icon={Activity} label="Ativos agora" value={kpis.active_now ?? 0} color="text-emerald-600" />
        <KpiCard icon={AlertCircle} label="Na fila agora" value={kpis.queued_now ?? 0} color="text-amber-600" />
        <KpiCard icon={Users} label="Atendentes online" value={kpis.online_agents_count ?? 0} color="text-indigo-600" />
        <KpiCard icon={Clock} label="1ª Resposta média" value={fmtDuration(kpis.avg_first_response_sec)} color="text-sky-600" />
        <KpiCard icon={CheckCircle2} label="Duração média" value={fmtDuration(kpis.avg_duration_sec)} color="text-gray-700" />
        <KpiCard
          icon={Star}
          label="Avaliação média"
          value={kpis.avg_rating ? `${kpis.avg_rating} ★` : '—'}
          sub={kpis.ratings_count ? `${kpis.ratings_count} aval.` : ''}
          color="text-amber-500"
        />
      </div>

      {/* Painel de Atendentes */}
      <div className="bg-white rounded-2xl border border-border overflow-hidden">
        <div className="px-5 py-4 border-b border-border flex items-center justify-between">
          <div>
            <h2 className="font-heading font-bold text-base text-txt-primary">Equipe de Atendentes (Tempo Real & Desempenho)</h2>
            <p className="text-xs text-txt-secondary">
              Para adicionar ou remover atendentes, edite o usuário em <Link to="/backoffice/usuarios" className="text-brand-main underline">Usuários</Link> e marque a opção "Atendente do Chat Online".
            </p>
          </div>
        </div>
        {loading ? (
          <div className="p-8 text-center"><Loader2 className="w-6 h-6 animate-spin inline text-brand-main" /></div>
        ) : agents.length === 0 ? (
          <div className="p-8 text-center text-sm text-txt-secondary">
            Nenhum usuário configurado como atendente de chat ainda.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-bg-secondary/60 text-xs uppercase text-txt-secondary">
                <tr>
                  <th className="text-left px-4 py-3">Atendente</th>
                  <th className="text-left px-4 py-3">Status ao vivo</th>
                  <th className="text-center px-4 py-3">Chats ativos / Cap.</th>
                  <th className="text-center px-4 py-3">Atendimentos ({days}d)</th>
                  <th className="text-center px-4 py-3">1ª Resposta</th>
                  <th className="text-center px-4 py-3">Duração média</th>
                  <th className="text-center px-4 py-3">Avaliação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {agents.map(a => (
                  <tr key={a.agent_id} className="hover:bg-bg-secondary/30">
                    <td className="px-4 py-3">
                      <div className="font-bold text-txt-primary">{a.name}</div>
                      <div className="text-xs text-txt-secondary">{a.email}</div>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`inline-flex items-center gap-1.5 text-xs font-bold px-2.5 py-1 rounded-full ${
                        a.live_status === 'online'
                          ? 'bg-emerald-100 text-emerald-800'
                          : a.live_status === 'busy'
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-gray-100 text-gray-600'
                      }`}>
                        <span className={`w-2 h-2 rounded-full ${
                          a.live_status === 'online' ? 'bg-emerald-500' : a.live_status === 'busy' ? 'bg-amber-500' : 'bg-gray-400'
                        }`} />
                        {a.live_status === 'online' ? 'Online' : a.live_status === 'busy' ? 'Ocupado' : 'Offline'}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-center font-mono font-bold">
                      {a.active_chats} / {a.max_concurrent}
                    </td>
                    <td className="px-4 py-3 text-center font-bold">
                      {a.total_period} <span className="text-xs font-normal text-txt-secondary">({a.closed_period} enc.)</span>
                    </td>
                    <td className="px-4 py-3 text-center">{fmtDuration(a.avg_first_response_sec)}</td>
                    <td className="px-4 py-3 text-center">{fmtDuration(a.avg_duration_sec)}</td>
                    <td className="px-4 py-3 text-center">
                      {a.avg_rating ? (
                        <span className="font-bold text-amber-600">{a.avg_rating} ★ <span className="text-xs text-txt-secondary font-normal">({a.ratings_count})</span></span>
                      ) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Histórico de Atendimentos */}
      <div className="bg-white rounded-2xl border border-border overflow-hidden">
        <div className="px-5 py-4 border-b border-border flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-heading font-bold text-base text-txt-primary">Histórico de Conversas</h2>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-4 h-4 text-txt-secondary absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={e => { setSearch(e.target.value); setPage(1); }}
                placeholder="Buscar cliente, e-mail, atendente..."
                className="pl-9 pr-3 py-1.5 border border-border rounded-lg text-sm w-60"
              />
            </div>
            <select
              value={status}
              onChange={e => { setStatus(e.target.value); setPage(1); }}
              className="px-3 py-1.5 border border-border rounded-lg text-sm bg-white"
            >
              <option value="all">Todos os status</option>
              <option value="active">Em atendimento</option>
              <option value="queued">Na fila</option>
              <option value="closed">Encerrados</option>
            </select>
            <select
              value={agentId}
              onChange={e => { setAgentId(e.target.value); setPage(1); }}
              className="px-3 py-1.5 border border-border rounded-lg text-sm bg-white"
            >
              <option value="">Todas as atendentes</option>
              {agents.map(a => <option key={a.agent_id} value={a.agent_id}>{a.name}</option>)}
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-bg-secondary/60 text-xs uppercase text-txt-secondary">
              <tr>
                <th className="text-left px-4 py-3">Data / Hora</th>
                <th className="text-left px-4 py-3">Cliente</th>
                <th className="text-left px-4 py-3">Atendente</th>
                <th className="text-center px-4 py-3">Status</th>
                <th className="text-center px-4 py-3">Msgs</th>
                <th className="text-center px-4 py-3">1ª Resp. / Duração</th>
                <th className="text-center px-4 py-3">Nota</th>
                <th className="text-right px-4 py-3">Ação</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/70">
              {sessions.length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-8 text-center text-txt-secondary">Nenhuma conversa encontrada com os filtros selecionados.</td>
                </tr>
              ) : (
                sessions.map(s => (
                  <tr key={s.session_id} className="hover:bg-bg-secondary/30">
                    <td className="px-4 py-3 text-xs whitespace-nowrap">
                      <div className="font-semibold">{fmtDateTime(s.created_at)}</div>
                      <div className="text-[10px] font-mono text-txt-secondary">{s.session_id}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-semibold text-txt-primary">{s.visitor_name || 'Visitante'}</div>
                      <div className="text-xs text-txt-secondary">{s.visitor_email || s.visitor_phone || 'Sem contato'}</div>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      {s.assigned_agent_name ? (
                        <span className="font-semibold text-txt-primary">{s.assigned_agent_name}</span>
                      ) : (
                        <span className="text-txt-secondary italic">Aguardando fila</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-center">
                      <span className={`inline-block text-[11px] font-bold px-2.5 py-0.5 rounded-full border ${STATUS_BADGE[s.status] || 'bg-gray-100'}`}>
                        {STATUS_LABEL[s.status] || s.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-center font-mono text-xs">{s.messages_count ?? 0}</td>
                    <td className="px-4 py-3 text-center text-xs">
                      <div>{fmtDuration(s.first_response_sec)}</div>
                      <div className="text-[11px] text-txt-secondary">{fmtDuration(s.duration_sec)}</div>
                    </td>
                    <td className="px-4 py-3 text-center text-xs">
                      {s.rating ? <span className="font-bold text-amber-600">{s.rating} ★</span> : '—'}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => openTranscript(s.session_id)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border hover:bg-brand-light hover:border-brand-main/40 hover:text-brand-main text-xs font-bold transition"
                      >
                        <Eye className="w-3.5 h-3.5" /> Ver conversa
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {data?.pages > 1 && (
          <div className="px-5 py-3 border-t border-border flex items-center justify-between text-xs">
            <span>Página {data.page} de {data.pages} ({data.total} conversas)</span>
            <div className="flex gap-2">
              <button disabled={page <= 1} onClick={() => setPage(p => Math.max(1, p - 1))} className="px-3 py-1 rounded border border-border disabled:opacity-40">Anterior</button>
              <button disabled={page >= data.pages} onClick={() => setPage(p => p + 1)} className="px-3 py-1 rounded border border-border disabled:opacity-40">Próxima</button>
            </div>
          </div>
        )}
      </div>

      {/* Modal de Transcrição Completa */}
      {transcriptModal && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4" onClick={() => setTranscriptModal(null)}>
          <div className="bg-white rounded-2xl max-w-3xl w-full max-h-[88vh] flex flex-col overflow-hidden shadow-2xl" onClick={e => e.stopPropagation()}>
            <div className="px-5 py-4 border-b border-border flex items-center justify-between shrink-0">
              <div>
                <h3 className="font-heading font-black text-lg text-txt-primary">
                  Detalhes do Atendimento
                </h3>
                <p className="text-xs font-mono text-txt-secondary">{transcriptModal.session?.session_id || transcriptModal.session_id}</p>
              </div>
              <button type="button" onClick={() => setTranscriptModal(null)} className="p-2 hover:bg-bg-secondary rounded-lg">
                <X className="w-5 h-5" />
              </button>
            </div>

            {loadingTranscript || !transcriptModal.session ? (
              <div className="p-12 text-center"><Loader2 className="w-7 h-7 animate-spin inline text-brand-main" /></div>
            ) : (
              <div className="flex-1 overflow-y-auto p-5 space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  <div className="p-3.5 rounded-xl bg-bg-secondary/60 space-y-1">
                    <div className="font-bold text-txt-primary uppercase tracking-wider text-[10px] mb-1">Dados do Cliente</div>
                    <div className="font-bold text-sm">{transcriptModal.session.visitor_name || 'Visitante'}</div>
                    {transcriptModal.session.visitor_email && (
                      <div className="flex items-center gap-1.5 text-txt-secondary"><Mail className="w-3.5 h-3.5" /> {transcriptModal.session.visitor_email}</div>
                    )}
                    {transcriptModal.session.visitor_phone && (
                      <div className="flex items-center gap-1.5 text-txt-secondary"><Phone className="w-3.5 h-3.5" /> {transcriptModal.session.visitor_phone}</div>
                    )}
                    {transcriptModal.session.current_page && (
                      <div className="flex items-center gap-1.5 text-txt-secondary break-all"><Globe className="w-3.5 h-3.5" /> {transcriptModal.session.current_page}</div>
                    )}
                    {transcriptModal.session.ip_address && (
                      <div className="text-[11px] text-txt-secondary font-mono">IP: {transcriptModal.session.ip_address}</div>
                    )}
                  </div>
                  <div className="p-3.5 rounded-xl bg-bg-secondary/60 space-y-1">
                    <div className="font-bold text-txt-primary uppercase tracking-wider text-[10px] mb-1">Atendente & Métricas</div>
                    <div className="font-bold text-sm">{transcriptModal.session.assigned_agent_name || 'Não atribuído'}</div>
                    {transcriptModal.agent?.email && <div className="text-txt-secondary">{transcriptModal.agent.email}</div>}
                    <div>Início: <strong>{fmtDateTime(transcriptModal.session.created_at)}</strong></div>
                    <div>Espera na fila: <strong>{fmtDuration(transcriptModal.session.wait_sec)}</strong> · 1ª Resposta: <strong>{fmtDuration(transcriptModal.session.first_response_sec)}</strong></div>
                    <div>Duração total: <strong>{fmtDuration(transcriptModal.session.duration_sec)}</strong></div>
                    {transcriptModal.session.rating && (
                      <div className="text-amber-700 font-bold">
                        Nota: {'★'.repeat(transcriptModal.session.rating)} ({transcriptModal.session.rating}/5)
                        {transcriptModal.session.rating_comment ? ` — "${transcriptModal.session.rating_comment}"` : ''}
                      </div>
                    )}
                  </div>
                </div>

                {/* Transcrição */}
                <div className="border border-border rounded-xl p-4 bg-gray-50/70 space-y-2.5">
                  <div className="text-xs font-bold uppercase tracking-wider text-txt-secondary mb-2">
                    Histórico de Mensagens ({(transcriptModal.messages || []).length})
                  </div>
                  {(transcriptModal.messages || []).map(m => {
                    if (m.sender_type === 'system') {
                      return (
                        <div key={m.message_id} className="text-center">
                          <span className="inline-block text-[11px] bg-gray-200/80 text-gray-700 px-3 py-0.5 rounded-full">
                            {m.content} · {fmtDateTime(m.created_at)}
                          </span>
                        </div>
                      );
                    }
                    const isAgent = m.sender_type === 'agent';
                    return (
                      <div key={m.message_id} className={`flex flex-col ${isAgent ? 'items-end' : 'items-start'}`}>
                        <span className="text-[10px] font-semibold text-txt-secondary mx-1">
                          {isAgent ? `Atendente (${m.sender_name || ''})` : `Cliente (${m.sender_name || ''})`} · {fmtDateTime(m.created_at)}
                        </span>
                        <div className={`max-w-[82%] px-3 py-2 rounded-xl text-sm whitespace-pre-wrap ${
                          isAgent ? 'bg-brand-main text-white' : 'bg-white border border-border text-txt-primary'
                        }`}>
                          {m.content}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function KpiCard({ icon: Icon, label, value, sub, color }) {
  return (
    <div className="bg-white rounded-2xl border border-border p-3.5 shadow-xs">
      <div className="flex items-center justify-between mb-1">
        <span className="text-[11px] font-bold text-txt-secondary truncate">{label}</span>
        <Icon className={`w-4 h-4 shrink-0 ${color}`} />
      </div>
      <div className="font-heading font-black text-xl text-txt-primary">{value}</div>
      {sub && <div className="text-[10px] text-txt-secondary mt-0.5">{sub}</div>}
    </div>
  );
}
