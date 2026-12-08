import React, { useEffect, useState, useRef, useCallback } from 'react';
import { Link } from 'react-router-dom';
import {
  Headphones, Send, Loader2, Users, Clock, CheckCircle2, MessageSquare,
  ArrowRightLeft, XCircle, RefreshCw, Phone, Mail, Globe, ShoppingBag, Volume2, VolumeX, ArrowLeft
} from 'lucide-react';
import { api, API_URL } from '../../lib/api';
import { useAuth } from '../../contexts/AuthContext';
import { formatCurrency } from '../../lib/utils';
import { toast } from 'sonner';

const QUICK_REPLIES = [
  'Olá! Bem-vindo(a) à OxxPharma. Como posso ajudar você hoje?',
  'Vou verificar essa informação para você agora mesmo, um instante por favor!',
  'Para calcular o frete, basta informar o seu CEP no carrinho ou na página do produto.',
  'Fico à disposição! Posso ajudar em algo mais?',
];

function playNotificationTone() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(1174, ctx.currentTime + 0.12);
    gain.gain.setValueAtTime(0.08, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.26);
  } catch { /* ignore */ }
}

function fmtTime(iso) {
  if (!iso) return '';
  try { return new Date(iso).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }); }
  catch { return ''; }
}

function mergeMessages(prev, incoming) {
  if (!Array.isArray(incoming) || incoming.length === 0) return prev;
  const map = new Map();
  for (const m of prev) map.set(m.message_id, m);
  for (const m of incoming) map.set(m.message_id, m);
  return Array.from(map.values()).sort((a, b) => (a.seq || 0) - (b.seq || 0));
}

export default function AgentChatWorkspace({ embedded = false }) {
  const { user, isAdmin } = useAuth();

  const [status, setStatus] = useState('offline');
  const [maxConcurrent, setMaxConcurrent] = useState(3);
  const [updatingStatus, setUpdatingStatus] = useState(false);

  const [activeList, setActiveList] = useState([]);
  const [queuedList, setQueuedList] = useState([]);
  const [closedList, setClosedList] = useState([]);
  const [onlineAgents, setOnlineAgents] = useState([]);
  const [listTab, setListTab] = useState('active'); // active | queued | closed

  const [selectedId, setSelectedId] = useState(null);
  const [selectedSession, setSelectedSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [customerCtx, setCustomerCtx] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [showTransfer, setShowTransfer] = useState(false);
  const [transferTarget, setTransferTarget] = useState('');

  const endRef = useRef(null);
  const lastSeqRef = useRef(0);
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;
  const soundRef = useRef(soundEnabled);
  soundRef.current = soundEnabled;
  const prevCountsRef = useRef({ active: 0, queued: 0, unread: 0 });

  const loadSessions = useCallback(async () => {
    try {
      const r = await api.get('/api/chat/agent/sessions');
      if (r.presence?.status) setStatus(r.presence.status);
      if (r.presence?.max_concurrent) setMaxConcurrent(r.presence.max_concurrent);
      const act = r.active || [];
      const que = r.queued || [];
      const totalUnread = act.reduce((acc, s) => acc + (s.unread_by_agent || 0), 0);
      if (
        soundRef.current &&
        (act.length > prevCountsRef.current.active ||
          que.length > prevCountsRef.current.queued ||
          totalUnread > prevCountsRef.current.unread)
      ) {
        playNotificationTone();
      }
      prevCountsRef.current = { active: act.length, queued: que.length, unread: totalUnread };
      setActiveList(act);
      setQueuedList(que);
      setClosedList(r.recent_closed || []);
      setOnlineAgents(r.online_agents || []);
    } catch { /* ignore */ }
  }, []);

  const loadDetail = useCallback(async (sid, full = false) => {
    if (!sid) return;
    if (full) setLoadingDetail(true);
    try {
      const after = full ? 0 : lastSeqRef.current;
      const r = await api.get(`/api/chat/agent/sessions/${sid}?after_seq=${after}`);
      setSelectedSession(r.session);
      setCustomerCtx(r.customer_context || null);
      if (full) {
        const sorted = mergeMessages([], r.messages || []);
        setMessages(sorted);
        lastSeqRef.current = sorted.reduce((a, m) => Math.max(a, m.seq || 0), 0);
      } else if (Array.isArray(r.messages) && r.messages.length > 0) {
        setMessages(prev => {
          const next = mergeMessages(prev, r.messages);
          lastSeqRef.current = next.reduce((a, m) => Math.max(a, m.seq || 0), lastSeqRef.current);
          return next;
        });
      }
    } catch (err) {
      if (full) toast.error(err.message || 'Erro ao carregar conversa');
    } finally {
      if (full) setLoadingDetail(false);
    }
  }, []);

  // Carrega sessões + Polling fallback 3s + WebSocket real-time
  useEffect(() => {
    loadSessions();
    const poll = setInterval(() => {
      loadSessions();
      if (selectedIdRef.current) loadDetail(selectedIdRef.current, false);
    }, 3000);

    let ws = null;
    let pingTimer = null;
    try {
      const token = localStorage.getItem('token');
      if (token) {
        const base = (API_URL || window.location.origin).replace(/^http/, 'ws');
        ws = new WebSocket(`${base}/api/chat/ws-agent?token=${encodeURIComponent(token)}`);
        ws.onopen = () => {
          pingTimer = setInterval(() => {
            if (ws && ws.readyState === WebSocket.OPEN) ws.send('ping');
          }, 25000);
        };
        ws.onmessage = (evt) => {
          if (evt.data === 'pong') return;
          try {
            const data = JSON.parse(evt.data);
            if (data.type === 'new_session' || data.type === 'session_assigned' || data.type === 'queue_updated') {
              if (soundRef.current) playNotificationTone();
              loadSessions();
            }
            if (data.type === 'new_message' && data.message) {
              if (data.message.sender_type === 'visitor' && soundRef.current) playNotificationTone();
              if (data.session_id === selectedIdRef.current) {
                setMessages(prev => {
                  const next = mergeMessages(prev, [data.message]);
                  lastSeqRef.current = Math.max(lastSeqRef.current, data.message.seq || 0);
                  return next;
                });
              }
              loadSessions();
            }
            if (data.type === 'session_closed') {
              if (data.session_id === selectedIdRef.current) {
                setSelectedSession(prev => prev ? { ...prev, status: 'closed' } : prev);
                if (data.message) setMessages(prev => mergeMessages(prev, [data.message]));
              }
              loadSessions();
            }
          } catch { /* ignore */ }
        };
      }
    } catch { /* fallback polling */ }

    return () => {
      clearInterval(poll);
      if (pingTimer) clearInterval(pingTimer);
      if (ws) try { ws.close(); } catch {}
    };
  }, [loadSessions, loadDetail]);

  // Heartbeat a cada 20s enquanto online/busy (garante que o site sabe que o atendente está ativo)
  useEffect(() => {
    if (status === 'offline') return;
    const hb = setInterval(() => {
      api.post('/api/chat/agent/heartbeat', {}).catch(() => {});
    }, 20000);
    return () => clearInterval(hb);
  }, [status]);

  // Auto-scroll
  useEffect(() => {
    setTimeout(() => endRef.current?.scrollIntoView({ behavior: 'smooth' }), 50);
  }, [messages.length, selectedId]);

  const changeStatus = async (nextStatus, nextMax = maxConcurrent) => {
    setUpdatingStatus(true);
    try {
      const r = await api.post('/api/chat/agent/status', { status: nextStatus, max_concurrent: nextMax });
      setStatus(r.presence.status);
      setMaxConcurrent(r.presence.max_concurrent);
      toast.success(
        nextStatus === 'online'
          ? 'Você está ONLINE recebendo atendimentos!'
          : nextStatus === 'busy'
          ? 'Status alterado para OCUPADO (pausa na fila).'
          : 'Você está OFFLINE no chat.'
      );
      if (r.dispatched_from_queue > 0) {
        toast.info(`${r.dispatched_from_queue} cliente(s) da fila conectado(s) a você!`);
      }
      loadSessions();
    } catch (err) {
      toast.error(err.message || 'Erro ao atualizar status');
    } finally {
      setUpdatingStatus(false);
    }
  };

  const openSession = (sid) => {
    setSelectedId(sid);
    lastSeqRef.current = 0;
    loadDetail(sid, true);
  };

  const claimSession = async (sid) => {
    try {
      await api.post(`/api/chat/agent/sessions/${sid}/claim`, {});
      toast.success('Atendimento assumido!');
      setListTab('active');
      openSession(sid);
      loadSessions();
    } catch (err) {
      toast.error(err.message || 'Não foi possível assumir');
    }
  };

  const sendMessage = async (e) => {
    e?.preventDefault();
    const content = text.trim();
    if (!content || !selectedId) return;
    setSending(true);
    setText('');
    try {
      const r = await api.post(`/api/chat/agent/sessions/${selectedId}/messages`, { content });
      if (r.message) {
        setMessages(prev => mergeMessages(prev, [r.message]));
        lastSeqRef.current = Math.max(lastSeqRef.current, r.message.seq || 0);
      }
    } catch (err) {
      setText(content);
      toast.error(err.message || 'Erro ao enviar');
    } finally {
      setSending(false);
    }
  };

  const closeSession = async () => {
    if (!selectedId) return;
    if (!window.confirm('Encerrar este atendimento? O próximo cliente da fila (se houver) será direcionado automaticamente.')) return;
    try {
      await api.post(`/api/chat/agent/sessions/${selectedId}/close`, {});
      toast.success('Atendimento encerrado');
      loadDetail(selectedId, false);
      loadSessions();
    } catch (err) {
      toast.error(err.message || 'Erro ao encerrar');
    }
  };

  const transferSession = async () => {
    if (!selectedId || !transferTarget) return;
    try {
      await api.post(`/api/chat/agent/sessions/${selectedId}/transfer`, { target_agent_id: transferTarget });
      toast.success('Atendimento transferido!');
      setShowTransfer(false);
      setTransferTarget('');
      setSelectedId(null);
      setSelectedSession(null);
      setMessages([]);
      loadSessions();
    } catch (err) {
      toast.error(err.message || 'Erro ao transferir');
    }
  };

  const listItems = listTab === 'active' ? activeList : listTab === 'queued' ? queuedList : closedList;

  return (
    <div className={`${embedded ? 'h-[calc(100vh-7rem)]' : 'min-h-screen bg-bg-secondary p-4 md:p-6'} flex flex-col`} data-testid="agent-chat-workspace">
      {/* Topbar do Atendente */}
      <div className="bg-white rounded-2xl border border-border p-4 mb-4 flex flex-wrap items-center justify-between gap-3 shadow-xs">
        <div className="flex items-center gap-3">
          {!embedded && (
            <Link to={isAdmin ? '/backoffice' : '/'} className="p-2 rounded-lg hover:bg-bg-secondary text-txt-secondary">
              <ArrowLeft className="w-5 h-5" />
            </Link>
          )}
          <div className="w-10 h-10 rounded-xl bg-brand-light text-brand-main flex items-center justify-center">
            <Headphones className="w-5 h-5" />
          </div>
          <div>
            <h1 className="font-heading font-black text-lg md:text-xl text-txt-primary leading-tight">
              Central de Atendimento Online
            </h1>
            <div className="text-xs text-txt-secondary">
              Atendente: <strong>{user?.name || user?.email}</strong> · {onlineAgents.length} online na equipe
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Status switcher */}
          <div className="inline-flex rounded-xl border border-border p-1 bg-bg-secondary/60">
            {[
              { key: 'online', label: 'Online', dot: 'bg-emerald-500', activeCls: 'bg-emerald-600 text-white' },
              { key: 'busy', label: 'Ocupado', dot: 'bg-amber-500', activeCls: 'bg-amber-500 text-white' },
              { key: 'offline', label: 'Offline', dot: 'bg-gray-400', activeCls: 'bg-gray-700 text-white' },
            ].map(st => (
              <button
                key={st.key}
                type="button"
                disabled={updatingStatus}
                onClick={() => changeStatus(st.key)}
                className={`px-3 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 transition ${
                  status === st.key ? st.activeCls + ' shadow-xs' : 'text-txt-secondary hover:text-txt-primary'
                }`}
                data-testid={`agent-status-${st.key}`}
              >
                <span className={`w-2 h-2 rounded-full ${status === st.key ? 'bg-white' : st.dot}`} />
                {st.label}
              </button>
            ))}
          </div>

          <label className="flex items-center gap-1.5 text-xs bg-white border border-border rounded-xl px-2.5 py-1.5">
            <span className="text-txt-secondary">Simultâneos:</span>
            <select
              value={maxConcurrent}
              onChange={(e) => {
                const v = Number(e.target.value) || 3;
                setMaxConcurrent(v);
                if (status !== 'offline') changeStatus(status, v);
              }}
              className="font-bold text-txt-primary bg-transparent focus:outline-none"
            >
              {[1, 2, 3, 4, 5, 6, 8, 10].map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>

          <button
            type="button"
            onClick={() => setSoundEnabled(s => !s)}
            className="p-2 rounded-xl border border-border bg-white hover:bg-bg-secondary text-txt-secondary"
            title={soundEnabled ? 'Desativar som de notificação' : 'Ativar som de notificação'}
          >
            {soundEnabled ? <Volume2 className="w-4 h-4 text-brand-main" /> : <VolumeX className="w-4 h-4" />}
          </button>

          <button
            type="button"
            onClick={loadSessions}
            className="p-2 rounded-xl border border-border bg-white hover:bg-bg-secondary text-txt-secondary"
            title="Atualizar"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Aviso quando Offline */}
      {status === 'offline' && (
        <div className="mb-4 px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-950 text-xs flex items-center justify-between gap-3 flex-wrap">
          <span>
            ⚠️ Você está <strong>Offline</strong>. Clique em <strong>Online</strong> acima para começar a receber clientes do site. Enquanto nenhum atendente estiver online, o site exibe automaticamente o botão do WhatsApp.
          </span>
          <button
            type="button"
            onClick={() => changeStatus('online')}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs"
          >
            Ficar Online Agora
          </button>
        </div>
      )}

      {/* Workspace 3 colunas */}
      <div className="flex-1 min-h-[540px] grid grid-cols-1 lg:grid-cols-12 gap-4 overflow-hidden">
        {/* Coluna 1: Listas (Ativos / Fila / Encerrados) */}
        <div className="lg:col-span-3 bg-white rounded-2xl border border-border flex flex-col overflow-hidden">
          <div className="grid grid-cols-3 border-b border-border text-xs font-bold">
            <button
              type="button"
              onClick={() => setListTab('active')}
              className={`py-2.5 border-b-2 transition ${listTab === 'active' ? 'border-brand-main text-brand-main bg-brand-light/20' : 'border-transparent text-txt-secondary'}`}
            >
              Ativos ({activeList.length})
            </button>
            <button
              type="button"
              onClick={() => setListTab('queued')}
              className={`py-2.5 border-b-2 transition ${listTab === 'queued' ? 'border-amber-500 text-amber-700 bg-amber-50/50' : 'border-transparent text-txt-secondary'}`}
            >
              Fila ({queuedList.length})
            </button>
            <button
              type="button"
              onClick={() => setListTab('closed')}
              className={`py-2.5 border-b-2 transition ${listTab === 'closed' ? 'border-gray-600 text-txt-primary bg-gray-50' : 'border-transparent text-txt-secondary'}`}
            >
              Fechados
            </button>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-border/70">
            {listItems.length === 0 ? (
              <div className="p-8 text-center text-xs text-txt-secondary">
                {listTab === 'active'
                  ? 'Nenhum atendimento ativo no momento.'
                  : listTab === 'queued'
                  ? 'Fila de espera vazia.'
                  : 'Nenhum atendimento encerrado recentemente.'}
              </div>
            ) : (
              listItems.map((s) => {
                const isSel = selectedId === s.session_id;
                return (
                  <div
                    key={s.session_id}
                    onClick={() => openSession(s.session_id)}
                    className={`p-3.5 cursor-pointer transition hover:bg-bg-secondary/50 ${isSel ? 'bg-brand-light/30 border-l-4 border-brand-main' : ''}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-sm text-txt-primary truncate">{s.visitor_name || 'Visitante'}</span>
                      <span className="text-[10px] text-txt-secondary shrink-0">{fmtTime(s.last_message_at || s.created_at)}</span>
                    </div>
                    <div className="text-xs text-txt-secondary truncate mt-0.5">{s.visitor_email || s.visitor_phone || s.session_id}</div>
                    <div className="flex items-center justify-between mt-2 gap-2">
                      {s.status === 'queued' ? (
                        <>
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-100 text-amber-800">
                            Fila #{s.queue_position || 1}
                          </span>
                          <button
                            type="button"
                            onClick={(e) => { e.stopPropagation(); claimSession(s.session_id); }}
                            className="text-[11px] font-bold px-2.5 py-1 rounded-lg bg-brand-main text-white hover:bg-orange-600"
                          >
                            Assumir
                          </button>
                        </>
                      ) : s.status === 'active' ? (
                        <div className="flex items-center gap-2 w-full justify-between">
                          <span className="text-[10px] font-semibold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full">Em atendimento</span>
                          {(s.unread_by_agent || 0) > 0 && (
                            <span className="min-w-[20px] h-5 px-1.5 rounded-full bg-red-600 text-white text-[10px] font-black flex items-center justify-center">
                              {s.unread_by_agent}
                            </span>
                          )}
                        </div>
                      ) : (
                        <span className="text-[10px] text-gray-500">Encerrado</span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Coluna 2: Conversa ativa */}
        <div className="lg:col-span-6 bg-white rounded-2xl border border-border flex flex-col overflow-hidden">
          {!selectedSession ? (
            <div className="flex-1 flex flex-col items-center justify-center p-10 text-center text-txt-secondary">
              <MessageSquare className="w-12 h-12 text-gray-300 mb-3" />
              <div className="font-heading font-bold text-base text-txt-primary">Selecione uma conversa</div>
              <p className="text-xs mt-1 max-w-xs">
                Escolha um atendimento ativo à esquerda ou assuma um cliente da fila de espera.
              </p>
            </div>
          ) : (
            <>
              {/* Header da conversa */}
              <div className="px-4 py-3 border-b border-border flex items-center justify-between gap-2 bg-bg-secondary/30 shrink-0">
                <div className="min-w-0">
                  <div className="font-heading font-black text-base text-txt-primary truncate">
                    {selectedSession.visitor_name || 'Visitante'}
                  </div>
                  <div className="text-[11px] text-txt-secondary font-mono truncate">{selectedSession.session_id}</div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  {selectedSession.status === 'queued' && (
                    <button
                      type="button"
                      onClick={() => claimSession(selectedSession.session_id)}
                      className="px-3 py-1.5 rounded-lg bg-brand-main hover:bg-orange-600 text-white text-xs font-bold"
                    >
                      Assumir conversa
                    </button>
                  )}
                  {selectedSession.status === 'active' && (
                    <>
                      <button
                        type="button"
                        onClick={() => setShowTransfer(s => !s)}
                        className="px-2.5 py-1.5 rounded-lg border border-border bg-white hover:bg-bg-secondary text-xs font-semibold flex items-center gap-1"
                        title="Transferir para outro atendente"
                      >
                        <ArrowRightLeft className="w-3.5 h-3.5" /> Transferir
                      </button>
                      <button
                        type="button"
                        onClick={closeSession}
                        className="px-2.5 py-1.5 rounded-lg bg-red-50 hover:bg-red-100 text-red-700 border border-red-200 text-xs font-bold flex items-center gap-1"
                      >
                        <XCircle className="w-3.5 h-3.5" /> Encerrar
                      </button>
                    </>
                  )}
                </div>
              </div>

              {showTransfer && (
                <div className="px-4 py-2.5 bg-indigo-50 border-b border-indigo-200 flex items-center gap-2 text-xs">
                  <span className="font-bold text-indigo-900">Transferir para:</span>
                  <select
                    value={transferTarget}
                    onChange={e => setTransferTarget(e.target.value)}
                    className="flex-1 px-2 py-1 rounded border border-indigo-300 bg-white text-xs"
                  >
                    <option value="">Selecione um atendente online...</option>
                    {onlineAgents.filter(a => a.agent_id !== user?.user_id).map(a => (
                      <option key={a.agent_id} value={a.agent_id}>
                        {a.agent_name} ({a.active_chats}/{a.max_concurrent} ativos)
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={!transferTarget}
                    onClick={transferSession}
                    className="px-3 py-1 rounded bg-indigo-600 text-white font-bold disabled:opacity-50"
                  >
                    Confirmar
                  </button>
                </div>
              )}

              {/* Mensagens */}
              <div className="flex-1 overflow-y-auto p-4 space-y-2.5 bg-gray-50/70">
                {loadingDetail ? (
                  <div className="py-12 text-center"><Loader2 className="w-6 h-6 animate-spin inline text-brand-main" /></div>
                ) : (
                  messages.map(m => {
                    if (m.sender_type === 'system') {
                      return (
                        <div key={m.message_id} className="flex justify-center">
                          <span className="text-[11px] bg-gray-200/80 text-gray-700 px-3 py-1 rounded-full">{m.content}</span>
                        </div>
                      );
                    }
                    const isAgent = m.sender_type === 'agent';
                    return (
                      <div key={m.message_id} className={`flex flex-col ${isAgent ? 'items-end' : 'items-start'}`}>
                        <span className="text-[10px] font-semibold text-txt-secondary mx-1 mb-0.5">
                          {isAgent ? (m.sender_name || 'Você') : (m.sender_name || selectedSession.visitor_name)}
                        </span>
                        <div className={`max-w-[80%] px-3.5 py-2 rounded-2xl text-sm whitespace-pre-wrap break-words shadow-xs ${
                          isAgent ? 'bg-brand-main text-white rounded-br-sm' : 'bg-white border border-border text-txt-primary rounded-bl-sm'
                        }`}>
                          {m.content}
                        </div>
                        <span className="text-[10px] text-txt-secondary mx-1 mt-0.5">{fmtTime(m.created_at)}</span>
                      </div>
                    );
                  })
                )}
                <div ref={endRef} />
              </div>

              {/* Respostas rápidas + Input */}
              {selectedSession.status === 'active' && (
                <div className="border-t border-border bg-white p-3 space-y-2 shrink-0">
                  <div className="flex gap-1.5 overflow-x-auto pb-1">
                    {QUICK_REPLIES.map((qr, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => setText(qr)}
                        className="text-[11px] px-2.5 py-1 rounded-full border border-border bg-bg-secondary/60 hover:bg-brand-light hover:border-brand-main/40 text-txt-secondary hover:text-brand-main whitespace-nowrap transition"
                      >
                        {qr.slice(0, 38)}...
                      </button>
                    ))}
                  </div>
                  <form onSubmit={sendMessage} className="flex items-center gap-2">
                    <input
                      type="text"
                      value={text}
                      onChange={e => setText(e.target.value)}
                      placeholder="Escreva sua resposta ao cliente..."
                      className="flex-1 px-3.5 py-2.5 border border-border rounded-xl text-sm focus:outline-none focus:border-brand-main"
                      data-testid="agent-reply-input"
                    />
                    <button
                      type="submit"
                      disabled={sending || !text.trim()}
                      className="px-4 py-2.5 rounded-xl bg-brand-main hover:bg-orange-600 text-white font-bold text-sm flex items-center gap-1.5 disabled:opacity-50"
                      data-testid="agent-send-btn"
                    >
                      {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />} Enviar
                    </button>
                  </form>
                </div>
              )}
            </>
          )}
        </div>

        {/* Coluna 3: Contexto do Cliente */}
        <div className="lg:col-span-3 bg-white rounded-2xl border border-border p-4 overflow-y-auto space-y-4">
          <div className="font-heading font-bold text-sm text-txt-primary flex items-center gap-2">
            <Users className="w-4 h-4 text-brand-main" /> Dados do Cliente
          </div>
          {!selectedSession ? (
            <div className="text-xs text-txt-secondary">Selecione uma conversa para ver os detalhes do cliente.</div>
          ) : (
            <div className="space-y-3 text-xs">
              <div className="p-3 rounded-xl bg-bg-secondary/60 space-y-1.5">
                <div className="font-bold text-sm text-txt-primary">{selectedSession.visitor_name || 'Visitante'}</div>
                {selectedSession.visitor_email && (
                  <div className="flex items-center gap-1.5 text-txt-secondary break-all">
                    <Mail className="w-3.5 h-3.5 shrink-0" /> {selectedSession.visitor_email}
                  </div>
                )}
                {selectedSession.visitor_phone && (
                  <div className="flex items-center gap-1.5 text-txt-secondary">
                    <Phone className="w-3.5 h-3.5 shrink-0" /> {selectedSession.visitor_phone}
                  </div>
                )}
                {selectedSession.current_page && (
                  <div className="flex items-center gap-1.5 text-txt-secondary break-all">
                    <Globe className="w-3.5 h-3.5 shrink-0" /> {selectedSession.current_page}
                  </div>
                )}
                <div className="flex items-center gap-1.5 text-txt-secondary">
                  <Clock className="w-3.5 h-3.5 shrink-0" /> Iniciado às {fmtTime(selectedSession.created_at)}
                </div>
              </div>

              {customerCtx?.recent_orders?.length > 0 && (
                <div>
                  <div className="font-bold text-txt-primary mb-2 flex items-center gap-1.5">
                    <ShoppingBag className="w-3.5 h-3.5 text-brand-main" /> Pedidos Recentes
                  </div>
                  <div className="space-y-2">
                    {customerCtx.recent_orders.map(o => (
                      <div key={o.order_id} className="p-2.5 rounded-lg border border-border bg-white space-y-0.5">
                        <div className="flex justify-between font-bold">
                          <span className="font-mono text-[11px]">{o.order_id}</span>
                          <span className="text-brand-main">{formatCurrency(o.total)}</span>
                        </div>
                        <div className="text-[10px] text-txt-secondary">
                          Pgto: <b>{o.payment_status}</b> · Status: <b>{o.order_status}</b>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {selectedSession.rating && (
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 space-y-1">
                  <div className="font-bold text-amber-900">Avaliação: {'⭐'.repeat(selectedSession.rating)} ({selectedSession.rating}/5)</div>
                  {selectedSession.rating_comment && <div className="text-amber-800 italic">"{selectedSession.rating_comment}"</div>}
                </div>
              )}

              <div className="pt-2 border-t border-border">
                <div className="font-bold text-txt-primary mb-1.5 flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" /> Equipe Online ({onlineAgents.length})
                </div>
                {onlineAgents.length === 0 ? (
                  <div className="text-txt-secondary">Nenhum atendente online.</div>
                ) : (
                  <div className="space-y-1">
                    {onlineAgents.map(a => (
                      <div key={a.agent_id} className="flex items-center justify-between py-1">
                        <span className="flex items-center gap-1.5 truncate">
                          <span className={`w-2 h-2 rounded-full ${a.status === 'online' ? 'bg-emerald-500' : 'bg-amber-500'}`} />
                          <span className="truncate">{a.agent_name}</span>
                        </span>
                        <span className="text-[11px] font-mono text-txt-secondary">{a.active_chats}/{a.max_concurrent}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
