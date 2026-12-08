import React, { useEffect, useState, useRef, useCallback } from 'react';
import { MessageCircle, X, Send, Star, Loader2, Headphones, Clock, CheckCircle2, RotateCcw } from 'lucide-react';
import { api, API_URL } from '../../lib/api';
import { useAuth, saveCustomerHint } from '../../contexts/AuthContext';
import FloatingWhatsApp from './FloatingWhatsApp';
import { toast } from 'sonner';

const CHAT_STORAGE_KEY = 'oxx_chat_session_v1';
const CUSTOMER_HINT_KEY = 'oxx_customer_hint_v1';

function loadStoredSession(currentUserId) {
  try {
    const raw = JSON.parse(localStorage.getItem(CHAT_STORAGE_KEY) || 'null');
    if (!raw || !raw.session_id || !raw.visitor_token) return null;
    const storedUid = raw.user_id || null;
    const curUid = currentUserId || null;
    // Isolamento estrito: se a conta logada mudou, descarta imediatamente a sessão anterior
    if (storedUid !== curUid) {
      localStorage.removeItem(CHAT_STORAGE_KEY);
      return null;
    }
    return raw;
  } catch {
    return null;
  }
}

function saveStoredSession(sess) {
  try {
    if (!sess) localStorage.removeItem(CHAT_STORAGE_KEY);
    else localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(sess));
  } catch { /* ignore */ }
}

function readHint() {
  try { return JSON.parse(localStorage.getItem(CUSTOMER_HINT_KEY) || '{}') || {}; } catch { return {}; }
}

function formatTime(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  } catch { return ''; }
}

function mergeMessages(prev, incoming) {
  if (!Array.isArray(incoming) || incoming.length === 0) return prev;
  const map = new Map();
  for (const m of prev) map.set(m.message_id, m);
  for (const m of incoming) map.set(m.message_id, m);
  return Array.from(map.values()).sort((a, b) => (a.seq || 0) - (b.seq || 0));
}

export default function FloatingChatWidget() {
  const { user, isAuthenticated } = useAuth();
  const currentUserId = user?.user_id || null;

  const [availability, setAvailability] = useState({ chat_online: false, online_agents_count: 0, available_agents_count: 0 });
  const [open, setOpen] = useState(false);
  const [cred, setCred] = useState(() => loadStoredSession(currentUserId));
  const [session, setSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);

  // Pre-chat form
  const hint = readHint();
  const [vName, setVName] = useState(user?.name || hint.name || '');
  const [vEmail, setVEmail] = useState(user?.email || hint.email || '');
  const [vPhone, setVPhone] = useState(user?.phone || hint.phone || '');
  const [initialMsg, setInitialMsg] = useState('');
  const [starting, setStarting] = useState(false);

  // Chat input
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);

  // Rating
  const [rating, setRating] = useState(0);
  const [ratingComment, setRatingComment] = useState('');
  const [rated, setRated] = useState(false);

  const messagesEndRef = useRef(null);
  const lastSeqRef = useRef(0);
  const wsRef = useRef(null);
  const openRef = useRef(open);
  openRef.current = open;

  // Atualiza campos pré-chat quando user loga/muda e garante isolamento de sessão
  useEffect(() => {
    const validCred = loadStoredSession(currentUserId);
    if (!validCred && cred) {
      setCred(null);
      setSession(null);
      setMessages([]);
      lastSeqRef.current = 0;
    } else if (validCred && (!cred || cred.session_id !== validCred.session_id)) {
      setCred(validCred);
    }
    if (user) {
      setVName(prev => user.name || prev);
      setVEmail(prev => user.email || prev);
      setVPhone(prev => user.phone || prev);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentUserId]);

  // Verifica disponibilidade de atendentes online a cada 15s
  const fetchAvailability = useCallback(async () => {
    try {
      const r = await api.get('/api/chat/availability');
      setAvailability(r || { chat_online: false, online_agents_count: 0, available_agents_count: 0 });
    } catch { /* ignore */ }
  }, []);

  useEffect(() => {
    fetchAvailability();
    const timer = setInterval(fetchAvailability, 15000);
    const onFocus = () => fetchAvailability();
    window.addEventListener('focus', onFocus);
    return () => {
      clearInterval(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [fetchAvailability]);

  // Carrega/sincroniza sessão ativa (com token criptográfico estrito)
  const syncSession = useCallback(async (full = false) => {
    if (!cred?.session_id || !cred?.visitor_token) return;
    try {
      const after = full ? 0 : lastSeqRef.current;
      const r = await api.get(`/api/chat/sessions/${cred.session_id}?after_seq=${after}`, {
        headers: { 'X-Chat-Token': cred.visitor_token },
      });
      setSession(r.session);
      if (r.session?.rating) setRated(true);
      if (Array.isArray(r.messages) && r.messages.length > 0) {
        setMessages(prev => {
          const next = full ? mergeMessages([], r.messages) : mergeMessages(prev, r.messages);
          const maxSeq = next.reduce((acc, m) => Math.max(acc, m.seq || 0), lastSeqRef.current);
          lastSeqRef.current = maxSeq;
          return next;
        });
        if (!openRef.current) {
          const agentNew = r.messages.filter(m => m.sender_type === 'agent').length;
          if (agentNew > 0) setUnreadCount(c => c + agentNew);
        }
      }
    } catch (err) {
      const msg = String(err?.message || '').toLowerCase();
      if (msg.includes('403') || msg.includes('404') || msg.includes('inválid') || msg.includes('não encontrada') || msg.includes('outra conta')) {
        saveStoredSession(null);
        setCred(null);
        setSession(null);
        setMessages([]);
        lastSeqRef.current = 0;
      }
    }
  }, [cred]);

  // WebSocket + Polling fallback confiável para sessão ativa
  useEffect(() => {
    if (!cred?.session_id || !cred?.visitor_token) return;
    syncSession(true);

    // Polling de segurança a cada 3s (funciona mesmo se proxy bloquear WS)
    const poll = setInterval(() => syncSession(false), 3000);

    // WebSocket para entrega instantânea
    let ws = null;
    let pingTimer = null;
    try {
      const base = (API_URL || window.location.origin).replace(/^http/, 'ws');
      ws = new WebSocket(`${base}/api/chat/ws/${cred.session_id}?token=${encodeURIComponent(cred.visitor_token)}`);
      wsRef.current = ws;
      ws.onopen = () => {
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) ws.send('ping');
        }, 25000);
      };
      ws.onmessage = (evt) => {
        if (evt.data === 'pong') return;
        try {
          const data = JSON.parse(evt.data);
          if (data.session) setSession(data.session);
          if (data.message) {
            setMessages(prev => {
              const next = mergeMessages(prev, [data.message]);
              lastSeqRef.current = Math.max(lastSeqRef.current, data.message.seq || 0);
              return next;
            });
            if (!openRef.current && data.message.sender_type === 'agent') {
              setUnreadCount(c => c + 1);
            }
          }
          if (data.type === 'session_closed') {
            setSession(prev => prev ? { ...prev, status: 'closed' } : prev);
          }
        } catch { /* ignore */ }
      };
    } catch { /* fallback polling handles it */ }

    return () => {
      clearInterval(poll);
      if (pingTimer) clearInterval(pingTimer);
      if (ws) {
        try { ws.close(); } catch {}
      }
      wsRef.current = null;
    };
  }, [cred, syncSession]);

  // Auto-scroll
  useEffect(() => {
    if (open) {
      setUnreadCount(0);
      setTimeout(() => messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' }), 60);
    }
  }, [open, messages.length]);

  const handleStart = async (e) => {
    e.preventDefault();
    if (!vName.trim()) { toast.error('Informe seu nome para iniciar o chat'); return; }
    setStarting(true);
    try {
      saveCustomerHint({ name: vName.trim(), email: vEmail.trim(), phone: vPhone.trim() });
      const res = await api.post('/api/chat/sessions/start', {
        visitor_name: vName.trim(),
        visitor_email: vEmail.trim() || null,
        visitor_phone: vPhone.trim() || null,
        initial_message: initialMsg.trim() || null,
        current_page: window.location.pathname + window.location.search,
      });
      const newCred = {
        session_id: res.session_id,
        visitor_token: res.visitor_token,
        user_id: currentUserId,
      };
      saveStoredSession(newCred);
      setCred(newCred);
      setSession(res.session);
      setMessages(res.messages || []);
      lastSeqRef.current = (res.messages || []).reduce((acc, m) => Math.max(acc, m.seq || 0), 0);
      setInitialMsg('');
      setRated(false);
      setRating(0);
      setRatingComment('');
    } catch (err) {
      toast.error(err.message || 'Não foi possível iniciar o chat');
      fetchAvailability();
    } finally {
      setStarting(false);
    }
  };

  const handleSend = async (e) => {
    e.preventDefault();
    const content = text.trim();
    if (!content || !cred) return;
    setSending(true);
    setText('');
    try {
      const res = await api.post(
        `/api/chat/sessions/${cred.session_id}/messages`,
        { content },
        { headers: { 'X-Chat-Token': cred.visitor_token } }
      );
      if (res.message) {
        setMessages(prev => mergeMessages(prev, [res.message]));
        lastSeqRef.current = Math.max(lastSeqRef.current, res.message.seq || 0);
      }
    } catch (err) {
      setText(content);
      toast.error(err.message || 'Erro ao enviar mensagem');
    } finally {
      setSending(false);
    }
  };

  const handleCloseSession = async () => {
    if (!cred) return;
    if (!window.confirm('Deseja encerrar este atendimento?')) return;
    try {
      const res = await api.post(
        `/api/chat/sessions/${cred.session_id}/close`,
        {},
        { headers: { 'X-Chat-Token': cred.visitor_token } }
      );
      setSession(res.session);
      syncSession(false);
    } catch (err) {
      toast.error(err.message || 'Erro ao encerrar');
    }
  };

  const handleRate = async () => {
    if (!cred || rating < 1) return;
    try {
      await api.post(
        `/api/chat/sessions/${cred.session_id}/rate`,
        { rating, comment: ratingComment.trim() || null },
        { headers: { 'X-Chat-Token': cred.visitor_token } }
      );
      setRated(true);
      toast.success('Obrigado pela sua avaliação!');
    } catch (err) {
      toast.error(err.message || 'Erro ao avaliar');
    }
  };

  const handleResetNewChat = () => {
    saveStoredSession(null);
    setCred(null);
    setSession(null);
    setMessages([]);
    lastSeqRef.current = 0;
    setRated(false);
    setRating(0);
    setRatingComment('');
  };

  // FALLBACK AUTOMÁTICO: se nenhum atendente estiver online e não houver conversa em andamento -> exibe WhatsApp!
  const hasOngoingSession = Boolean(cred && session && session.status !== 'closed');
  if (!availability.chat_online && !hasOngoingSession && !open) {
    return <FloatingWhatsApp />;
  }

  return (
    <div className="fixed bottom-5 right-5 z-50" data-testid="floating-live-chat">
      {/* Janela do Chat */}
      {open && (
        <div className="mb-3 w-[360px] max-w-[calc(100vw-2rem)] h-[520px] max-h-[calc(100vh-6rem)] bg-white rounded-2xl shadow-2xl border border-border flex flex-col overflow-hidden animate-in fade-in slide-in-from-bottom-4 duration-200">
          {/* Header */}
          <div className="bg-gradient-to-r from-brand-main to-orange-600 text-white px-4 py-3.5 flex items-center justify-between shrink-0">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-9 h-9 rounded-full bg-white/20 flex items-center justify-center shrink-0 relative">
                <Headphones className="w-5 h-5 text-white" />
                <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 border-2 border-brand-main absolute -bottom-0.5 -right-0.5" />
              </div>
              <div className="min-w-0">
                <div className="font-heading font-black text-sm leading-tight truncate">
                  Atendimento Online
                </div>
                <div className="text-[11px] text-white/85 truncate">
                  {session?.status === 'active' && session?.assigned_agent_name
                    ? `Falando com ${session.assigned_agent_name}`
                    : session?.status === 'queued'
                    ? `Na fila — Posição #${session.queue_position || 1}`
                    : session?.status === 'closed'
                    ? 'Atendimento encerrado'
                    : `${availability.online_agents_count} atendente(s) online agora`}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              {session && session.status !== 'closed' && (
                <button
                  type="button"
                  onClick={handleCloseSession}
                  className="text-[11px] font-semibold bg-white/15 hover:bg-white/25 px-2 py-1 rounded-lg transition"
                  title="Encerrar atendimento"
                >
                  Encerrar
                </button>
              )}
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1.5 hover:bg-white/20 rounded-lg transition"
                aria-label="Minimizar chat"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Corpo */}
          {!cred || !session ? (
            <form onSubmit={handleStart} className="flex-1 overflow-y-auto p-4 space-y-3 bg-bg-secondary/30">
              <div className="bg-white rounded-xl border border-border p-3 text-xs text-txt-secondary leading-relaxed">
                👋 Olá! Nossa equipe está online para ajudar com produtos, pedidos, entregas e dúvidas farmacêuticas. Preencha abaixo para iniciar:
              </div>
              <div>
                <label className="text-xs font-bold text-txt-primary block mb-1">Seu nome *</label>
                <input
                  type="text"
                  required
                  value={vName}
                  onChange={e => setVName(e.target.value)}
                  placeholder="Como podemos te chamar?"
                  className="w-full px-3 py-2 border border-border rounded-lg text-sm bg-white focus:outline-none focus:border-brand-main"
                  data-testid="chat-visitor-name"
                />
              </div>
              {!isAuthenticated && (
                <>
                  <div>
                    <label className="text-xs font-bold text-txt-primary block mb-1">E-mail (opcional)</label>
                    <input
                      type="email"
                      value={vEmail}
                      onChange={e => setVEmail(e.target.value)}
                      placeholder="seu@email.com"
                      className="w-full px-3 py-2 border border-border rounded-lg text-sm bg-white focus:outline-none focus:border-brand-main"
                    />
                  </div>
                  <div>
                    <label className="text-xs font-bold text-txt-primary block mb-1">WhatsApp / Telefone (opcional)</label>
                    <input
                      type="tel"
                      value={vPhone}
                      onChange={e => setVPhone(e.target.value)}
                      placeholder="(11) 99999-9999"
                      className="w-full px-3 py-2 border border-border rounded-lg text-sm bg-white focus:outline-none focus:border-brand-main"
                    />
                  </div>
                </>
              )}
              <div>
                <label className="text-xs font-bold text-txt-primary block mb-1">Como podemos ajudar?</label>
                <textarea
                  rows={3}
                  value={initialMsg}
                  onChange={e => setInitialMsg(e.target.value)}
                  placeholder="Escreva sua dúvida..."
                  className="w-full px-3 py-2 border border-border rounded-lg text-sm bg-white focus:outline-none focus:border-brand-main resize-none"
                  data-testid="chat-initial-message"
                />
              </div>
              <button
                type="submit"
                disabled={starting || !availability.chat_online}
                className="w-full py-2.5 rounded-xl bg-brand-main hover:bg-orange-600 text-white font-bold text-sm flex items-center justify-center gap-2 transition disabled:opacity-50"
                data-testid="chat-start-btn"
              >
                {starting ? <Loader2 className="w-4 h-4 animate-spin" /> : <MessageCircle className="w-4 h-4" />}
                {availability.chat_online ? 'Iniciar atendimento' : 'Sem atendentes online'}
              </button>
            </form>
          ) : (
            <>
              {/* Banner de fila */}
              {session.status === 'queued' && (
                <div className="bg-amber-50 border-b border-amber-200 px-3 py-2 text-xs text-amber-900 flex items-center gap-2 shrink-0">
                  <Clock className="w-4 h-4 text-amber-600 shrink-0 animate-pulse" />
                  <span>
                    Você está na fila de atendimento (<strong>posição #{session.queue_position || 1}</strong>). Aguarde um instante, conectaremos automaticamente!
                  </span>
                </div>
              )}

              {/* Mensagens */}
              <div className="flex-1 overflow-y-auto p-3.5 space-y-2.5 bg-gray-50/70">
                {messages.map((m) => {
                  if (m.sender_type === 'system') {
                    return (
                      <div key={m.message_id} className="flex justify-center my-1">
                        <div className="text-[11px] bg-gray-200/80 text-gray-700 px-3 py-1 rounded-full text-center max-w-[90%]">
                          {m.content}
                        </div>
                      </div>
                    );
                  }
                  const isMine = m.sender_type === 'visitor';
                  return (
                    <div key={m.message_id} className={`flex flex-col ${isMine ? 'items-end' : 'items-start'}`}>
                      {!isMine && m.sender_name && (
                        <span className="text-[10px] font-semibold text-txt-secondary ml-1 mb-0.5">
                          {m.sender_name}
                        </span>
                      )}
                      <div
                        className={`max-w-[82%] px-3 py-2 rounded-2xl text-sm whitespace-pre-wrap break-words shadow-xs ${
                          isMine
                            ? 'bg-brand-main text-white rounded-br-sm'
                            : 'bg-white border border-border text-txt-primary rounded-bl-sm'
                        }`}
                      >
                        {m.content}
                      </div>
                      <span className="text-[10px] text-txt-secondary mt-0.5 mx-1">
                        {formatTime(m.created_at)}
                      </span>
                    </div>
                  );
                })}
                <div ref={messagesEndRef} />
              </div>

              {/* Rodapé: Input OU Avaliação pós-encerramento */}
              {session.status === 'closed' ? (
                <div className="p-3.5 border-t border-border bg-white space-y-2.5 shrink-0">
                  {!rated ? (
                    <div className="space-y-2">
                      <div className="text-xs font-bold text-txt-primary text-center">
                        Como foi seu atendimento?
                      </div>
                      <div className="flex justify-center gap-1.5">
                        {[1, 2, 3, 4, 5].map(n => (
                          <button
                            key={n}
                            type="button"
                            onClick={() => setRating(n)}
                            className="p-1 transition hover:scale-110"
                          >
                            <Star className={`w-6 h-6 ${n <= rating ? 'fill-amber-400 text-amber-400' : 'text-gray-300'}`} />
                          </button>
                        ))}
                      </div>
                      {rating > 0 && (
                        <div className="flex gap-1.5">
                          <input
                            type="text"
                            value={ratingComment}
                            onChange={e => setRatingComment(e.target.value)}
                            placeholder="Deixe um comentário (opcional)"
                            className="flex-1 px-2.5 py-1.5 border border-border rounded-lg text-xs"
                          />
                          <button
                            type="button"
                            onClick={handleRate}
                            className="px-3 py-1.5 bg-brand-main text-white rounded-lg text-xs font-bold hover:bg-orange-600"
                          >
                            Enviar
                          </button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="text-xs text-emerald-700 font-semibold flex items-center justify-center gap-1.5">
                      <CheckCircle2 className="w-4 h-4" /> Avaliação enviada! Obrigado.
                    </div>
                  )}
                  <button
                    type="button"
                    onClick={handleResetNewChat}
                    className="w-full py-2 rounded-lg border border-border hover:bg-bg-secondary text-xs font-semibold text-txt-primary flex items-center justify-center gap-1.5 transition"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> Iniciar nova conversa
                  </button>
                </div>
              ) : (
                <form onSubmit={handleSend} className="p-2.5 border-t border-border bg-white flex items-center gap-2 shrink-0">
                  <input
                    type="text"
                    value={text}
                    onChange={e => setText(e.target.value)}
                    placeholder="Digite sua mensagem..."
                    className="flex-1 px-3 py-2 border border-border rounded-xl text-sm focus:outline-none focus:border-brand-main"
                    data-testid="chat-message-input"
                  />
                  <button
                    type="submit"
                    disabled={sending || !text.trim()}
                    className="w-10 h-10 rounded-xl bg-brand-main hover:bg-orange-600 text-white flex items-center justify-center transition disabled:opacity-50 shrink-0"
                    data-testid="chat-send-btn"
                  >
                    {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
                  </button>
                </form>
              )}
            </>
          )}
        </div>
      )}

      {/* Botão Flutuante do Chat Online */}
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="ml-auto relative flex items-center gap-2.5 bg-gradient-to-r from-brand-main to-orange-600 hover:from-orange-600 hover:to-orange-700 text-white px-4 py-3.5 rounded-full shadow-xl hover:shadow-2xl transition-all hover:scale-105"
        data-testid="floating-chat-btn"
        aria-label="Abrir chat online"
      >
        <span className="relative flex h-3 w-3">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-300 opacity-75" />
          <span className="relative inline-flex rounded-full h-3 w-3 bg-emerald-400" />
        </span>
        <MessageCircle className="w-5 h-5" />
        <span className="font-heading font-bold text-sm hidden sm:inline">Chat Online</span>
        {unreadCount > 0 && (
          <span className="absolute -top-1.5 -right-1.5 min-w-[22px] h-[22px] px-1 rounded-full bg-red-600 text-white text-[11px] font-black flex items-center justify-center shadow">
            {unreadCount}
          </span>
        )}
      </button>
    </div>
  );
}
