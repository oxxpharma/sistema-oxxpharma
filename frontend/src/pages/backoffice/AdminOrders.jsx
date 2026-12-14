import React, { useEffect, useState } from 'react';
import { api } from '../../lib/api';
import { formatCurrency, formatDateTime } from '../../lib/utils';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Badge } from '../../components/ui/Badge';
import { Search, Eye, Loader2, X, Trash2, AlertTriangle, FileEdit, Save, Wand2, Mail, Store, FileText, Download, Upload, Paperclip, ShieldCheck, Sparkles, Package, Archive, Clock, RotateCcw, Play, Settings, ShoppingBag } from 'lucide-react';
import { toast } from 'sonner';
import Pagination from '../../components/admin/Pagination';
import PayrollAcceptanceModal from '../../components/convenio/PayrollAcceptanceModal';

const STATUSES = [
  { value: '', label: 'Todos' },
  { value: 'pending', label: 'Aguardando pagamento' },
  { value: 'paid', label: 'Pago' },
  { value: 'separating', label: 'Em separação' },
  { value: 'shipped', label: 'Enviado' },
  { value: 'available_for_pickup', label: 'Disponível para Retirada' },
  { value: 'delivered', label: 'Entregue' },
  { value: 'cancelled', label: 'Cancelado' },
];
const STATUS_LABELS = {
  pending: { label: 'Aguardando', variant: 'warning' },
  paid: { label: 'Pago', variant: 'success' },
  separating: { label: 'Em separação', variant: 'warning' },
  shipped: { label: 'Enviado', variant: 'info' },
  available_for_pickup: { label: 'Retirada', variant: 'info' },
  delivered: { label: 'Entregue', variant: 'success' },
  cancelled: { label: 'Cancelado', variant: 'error' },
  written_off: { label: 'Baixado', variant: 'error' },
};

const PAGE_LIMIT = 20;

// Iter 45: detecta pedidos com CPF ou CEP faltantes/invalidos
const isMissingCpf = (o) => {
  const d = (o.customer_cpf_digits || (o.customer_cpf || '').replace(/\D/g, ''));
  return !d || d.length < 11;
};
const isMissingCep = (o) => {
  const zip = (o.shipping_address?.zip_code || '').replace(/\D/g, '');
  return zip.length !== 8;
};
const orderHasGaps = (o) => isMissingCpf(o) || isMissingCep(o);

const formatCpf = (val) => {
  if (!val) return null;
  const digits = String(val).replace(/\D/g, '');
  if (digits.length !== 11) return val;
  return `${digits.slice(0, 3)}.${digits.slice(3, 6)}.${digits.slice(6, 9)}-${digits.slice(9)}`;
};

const formatPhone = (val) => {
  if (!val) return null;
  const digits = String(val).replace(/\D/g, '');
  if (digits.length === 11) {
    return `(${digits.slice(0, 2)}) ${digits.slice(2, 7)}-${digits.slice(7)}`;
  }
  if (digits.length === 10) {
    return `(${digits.slice(0, 2)}) ${digits.slice(2, 6)}-${digits.slice(6)}`;
  }
  return val;
};

export default function AdminOrders() {
  const [activeTab, setActiveTab] = useState('active'); // 'active' | 'written_off'
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [missingOnly, setMissingOnly] = useState(false);
  const [pickupOnly, setPickupOnly] = useState(false);
  const [missingNfOnly, setMissingNfOnly] = useState(false);
  const [networkFilter, setNetworkFilter] = useState('');
  const [selected, setSelected] = useState(null);
  const [fixing, setFixing] = useState(null);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [activeTotal, setActiveTotal] = useState(0);
  const [writtenOffTotal, setWrittenOffTotal] = useState(0);
  const [backfilling, setBackfilling] = useState(false);
  const [backfillResult, setBackfillResult] = useState(null);
  const [trackingModal, setTrackingModal] = useState(null);
  const [trackingCode, setTrackingCode] = useState('');
  const [nfOrder, setNfOrder] = useState(null); // Iter 55 — modal de upload de NF
  const [acceptanceModal, setAcceptanceModal] = useState(null);
  // Baixa automatica / manual de pedidos pendentes
  const [writeoffConfig, setWriteoffConfig] = useState(null);
  const [showWriteoffModal, setShowWriteoffModal] = useState(false);
  const [runningWriteoff, setRunningWriteoff] = useState(false);
  // Status de pontuacao Maxx por item no modal de detalhes
  const [maxxPointsData, setMaxxPointsData] = useState(null);
  const [loadingMaxxPoints, setLoadingMaxxPoints] = useState(false);
  const [sendingMaxxItem, setSendingMaxxItem] = useState(null);

  const loadMaxxPointsForOrder = async (orderId) => {
    if (!orderId) { setMaxxPointsData(null); return; }
    setLoadingMaxxPoints(true);
    try {
      const r = await api.get(`/api/admin/orders/${orderId}/maxx-points`);
      setMaxxPointsData(r);
    } catch {
      setMaxxPointsData(null);
    } finally {
      setLoadingMaxxPoints(false);
    }
  };

  useEffect(() => {
    if (selected?.order_id) {
      loadMaxxPointsForOrder(selected.order_id);
    } else {
      setMaxxPointsData(null);
    }
  }, [selected?.order_id]);

  const handleResendItemMaxx = async (item, itemStatus) => {
    if (!selected?.order_id || !item?.product_id) return;
    const alreadySent = Boolean(itemStatus?.sent_to_maxx);
    const pts = itemStatus?.points_total ?? (Number(item.points_value || 0) * Number(item.quantity || 1));
    if (alreadySent) {
      const whenTxt = itemStatus?.sent_at ? ` em ${formatDateTime(itemStatus.sent_at)}` : '';
      const ok = window.confirm(
        `A pontuação de ${pts} pts do produto "${item.name}" JÁ foi enviada para a integração Maxx${whenTxt}.\n\n` +
        `Deseja confirmar e reenviar a pontuação SOMENTE deste produto?`
      );
      if (!ok) return;
    }
    setSendingMaxxItem(item.product_id);
    try {
      const r = await api.post(`/api/admin/orders/${selected.order_id}/items/${item.product_id}/resend-maxx`, {
        confirm_already_sent: alreadySent,
      });
      if (r.success) {
        toast.success(`Pontuação do produto "${item.name}" enviada para a Maxx!`);
      } else {
        toast.error(r.error || 'A Maxx retornou erro ao enviar a pontuação');
      }
      await loadMaxxPointsForOrder(selected.order_id);
    } catch (err) {
      toast.error(err.message || 'Erro ao enviar pontuação para a Maxx');
    } finally {
      setSendingMaxxItem(null);
    }
  };

  const loadWriteoffConfig = async () => {
    try {
      const cfg = await api.get('/api/admin/orders/auto-writeoff-config');
      setWriteoffConfig(cfg);
    } catch { /* silencioso */ }
  };

  useEffect(() => { loadWriteoffConfig(); }, []);

  const runBackfill = async () => {
    if (!window.confirm('Tentar preencher CPF e CEP de TODOS os pedidos com dados faltantes a partir do cadastro do cliente, endereços salvos e pedidos anteriores?\n\nIsso pode levar alguns segundos.')) return;
    setBackfilling(true);
    try {
      const r = await api.post('/api/admin/orders/backfill-missing-data');
      setBackfillResult(r);
      toast.success(`${r.fully_fixed} pedido(s) corrigidos automaticamente. ${r.still_missing.length} ainda precisam de correção manual.`);
      await load(1);
    } catch (err) { toast.error(err.message || 'Erro ao executar backfill'); }
    finally { setBackfilling(false); }
  };

  const load = async (targetPage = page, tabOverride = activeTab) => {
    setLoading(true);
    try {
      const q = new URLSearchParams();
      if (tabOverride === 'written_off') {
        q.set('written_off', 'true');
      } else {
        q.set('written_off', 'false');
        if (status) q.set('status', status);
        if (missingOnly) q.set('missing_data', 'true');
        if (pickupOnly) q.set('pickup', 'true');
        if (missingNfOnly) q.set('missing_nf', 'true');
        if (networkFilter) q.set('network_type', networkFilter);
      }
      if (search) q.set('search', search);
      q.set('page', String(targetPage));
      q.set('limit', String(PAGE_LIMIT));
      const d = await api.get(`/api/admin/orders?${q}`);
      setOrders(d.orders || []);
      setPages(d.pages || 1);
      setTotal(d.total || 0);
      if (typeof d.active_total === 'number') setActiveTotal(d.active_total);
      if (typeof d.written_off_total === 'number') setWrittenOffTotal(d.written_off_total);
      setPage(d.page || targetPage);
    } finally { setLoading(false); }
  };
  useEffect(() => { load(1, activeTab); /* eslint-disable-next-line */ }, [activeTab, status, missingOnly, pickupOnly, missingNfOnly, networkFilter]);

  const writeOffOrder = async (o) => {
    const confirmMsg =
      `Dar baixa no pedido #${o.order_id.slice(-8).toUpperCase()} (${o.customer_name})?\n\n` +
      `O pedido sairá da lista principal e será movido para a tabela "Pedidos Baixados".\n` +
      `Estoque, cashback, voucher e cupom eventualmente reservados serão estornados automaticamente.`;
    if (!window.confirm(confirmMsg)) return;
    try {
      await api.post(`/api/admin/orders/${o.order_id}/write-off`, { reason: 'Baixa manual pelo administrador' });
      toast.success(`Pedido #${o.order_id.slice(-8).toUpperCase()} movido para Pedidos Baixados.`);
      if (selected?.order_id === o.order_id) setSelected(null);
      await Promise.all([load(page, activeTab), loadWriteoffConfig()]);
    } catch (err) { toast.error(err.message || 'Erro ao dar baixa no pedido'); }
  };

  const restoreWrittenOffOrder = async (o) => {
    if (!window.confirm(`Restaurar o pedido #${o.order_id.slice(-8).toUpperCase()} de volta para a lista principal (como pendente)?`)) return;
    try {
      await api.post(`/api/admin/orders/${o.order_id}/restore-writeoff`);
      toast.success(`Pedido #${o.order_id.slice(-8).toUpperCase()} restaurado para a lista de pedidos.`);
      if (selected?.order_id === o.order_id) setSelected(null);
      await Promise.all([load(page, activeTab), loadWriteoffConfig()]);
    } catch (err) { toast.error(err.message || 'Erro ao restaurar pedido'); }
  };

  const runBatchWriteoff = async () => {
    const lbl = writeoffConfig?.label || '72 horas';
    const elig = writeoffConfig?.eligible_now_count ?? 0;
    const msg =
      `Executar baixa em lote agora para todos os pedidos com pagamento pendente há mais de ${lbl}?\n\n` +
      `Pedidos elegíveis no momento: ${elig}.\n` +
      `Eles serão movidos para a tabela "Pedidos Baixados" com estorno automático de estoque, cashback, voucher e cupom.`;
    if (!window.confirm(msg)) return;
    setRunningWriteoff(true);
    try {
      const res = await api.post('/api/admin/orders/auto-writeoff/run', {});
      toast.success(`Baixa concluída: ${res.written_off_count || 0} pedido(s) baixado(s).`);
      await Promise.all([load(1, activeTab), loadWriteoffConfig()]);
    } catch (err) {
      toast.error(err.message || 'Erro ao executar baixa em lote');
    } finally {
      setRunningWriteoff(false);
    }
  };

  const updateStatus = async (orderId, newStatus) => {
    // Se o novo status é "shipped", abre modal para adicionar tracking code
    if (newStatus === 'shipped') {
      setTrackingModal(orderId);
      setTrackingCode('');
      return;
    }

    try {
      const updated = await api.put(`/api/admin/orders/${orderId}/status`, { status: newStatus });
      toast.success('Status atualizado');
      setOrders(prev => prev.map(o => o.order_id === orderId ? updated : o));
      if (selected?.order_id === orderId) setSelected(updated);
    } catch (err) { toast.error(err.message); }
  };

  const submitTrackingCode = async () => {
    if (!trackingCode.trim()) {
      toast.error('Digite o código de rastreamento');
      return;
    }

    try {
      const updated = await api.put(`/api/admin/orders/${trackingModal}/status`, { 
        status: 'shipped',
        tracking_code: trackingCode.trim()
      });
      toast.success('Status atualizado e email com rastreamento enviado');
      setOrders(prev => prev.map(o => o.order_id === trackingModal ? updated : o));
      if (selected?.order_id === trackingModal) setSelected(updated);
      setTrackingModal(null);
      setTrackingCode('');
    } catch (err) { toast.error(err.message); }
  };

  const resendInvoice = async (o, withPrompt = false) => {
    let to = '';
    if (withPrompt) {
      const ans = window.prompt('Reenviar fatura detalhada para qual e-mail?\n\nDeixe vazio para usar o e-mail de faturamento padrão.');
      if (ans === null) return;
      to = ans;
    }
    try {
      const r = await api.post(`/api/admin/orders/${o.order_id}/resend-invoice`, to.trim() ? { to: to.trim() } : {});
      toast.success(`Fatura reenviada para ${r.sent_to}`);
    } catch (err) { toast.error(err.message || 'Falha ao reenviar e-mail'); }
  };

  // Iter 55: download da NF anexada
  const downloadNf = async (o) => {
    try {
      const nf = await api.get(`/api/admin/orders/${o.order_id}/nf`);
      const a = document.createElement('a');
      a.href = nf.data_url;
      a.download = nf.name || `nf_${o.order_id.slice(-8).toUpperCase()}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) { toast.error(err.message || 'Falha ao baixar NF'); }
  };

  const deleteOrder = async (o) => {
    const confirmMsg =
      `Deletar PERMANENTEMENTE o pedido ${o.order_id}?\n\n` +
      `Isso vai APAGAR:\n` +
      `• O registro do pedido\n` +
      `• Cashbacks geradas por este pedido\n` +
      `• Pontos atribuídos por este pedido\n` +
      `• Logs de webhook (pagamento + Equipe)\n\n` +
      `E REVERTERÁ:\n` +
      `• Estoque dos produtos\n` +
      `• Contador de uso do cupom (se houver)\n\n` +
      `Esta ação NÃO pode ser desfeita.`;
    if (!window.confirm(confirmMsg)) return;
    try {
      const r = await api.delete(`/api/admin/orders/${o.order_id}`);
      const s = r?.summary || {};
      toast.success(`Pedido excluído (${s.commissions_deleted || 0} cashbacks, ${s.points_deleted || 0} pontos${s.stock_restored ? ', estoque revertido' : ''})`);
      if (selected?.order_id === o.order_id) setSelected(null);
      setOrders(prev => prev.filter(x => x.order_id !== o.order_id));
    } catch (err) { toast.error(err.message || 'Erro ao deletar'); }
  };

  return (
    <div data-testid="admin-orders">
      <div className="flex items-center justify-between mb-4 gap-3 flex-wrap">
        <h1 className="font-heading font-black text-3xl text-txt-primary">Pedidos</h1>
        <div className="flex items-center gap-2 flex-wrap">
          <Button
            onClick={() => setShowWriteoffModal(true)}
            variant="outline"
            className="border-amber-300 text-amber-800 hover:bg-amber-50 flex items-center gap-2"
            data-testid="config-writeoff-btn"
          >
            <Clock className="w-4 h-4 text-amber-600" />
            <span>Baixa Automática</span>
            <span className={`w-2 h-2 rounded-full ${writeoffConfig?.enabled ? 'bg-emerald-500' : 'bg-slate-300'}`} title={writeoffConfig?.enabled ? 'Ativa' : 'Inativa'} />
            {writeoffConfig?.eligible_now_count > 0 && (
              <span className="ml-0.5 px-1.5 py-0.5 text-[10px] font-bold rounded-full bg-amber-600 text-white">
                {writeoffConfig.eligible_now_count}
              </span>
            )}
          </Button>
          {writeoffConfig?.eligible_now_count > 0 && (
            <Button
              onClick={runBatchWriteoff}
              loading={runningWriteoff}
              className="bg-amber-600 hover:bg-amber-700 text-white font-bold flex items-center gap-1.5"
              data-testid="run-batch-writeoff-btn"
              title={`Dar baixa imediata em ${writeoffConfig.eligible_now_count} pedido(s) pendente(s) há mais de ${writeoffConfig.label}`}
            >
              <Archive className="w-4 h-4" />
              Dar baixa ({writeoffConfig.eligible_now_count})
            </Button>
          )}
          <Button onClick={runBackfill} loading={backfilling} variant="outline" className="border-rose-300 text-rose-700 hover:bg-rose-50" data-testid="backfill-missing-btn">
            <Wand2 className="w-4 h-4" /> Preencher CPF/CEP automaticamente
          </Button>
        </div>
      </div>

      {/* Abas: Pedidos Ativos vs Pedidos Baixados */}
      <div className="flex items-center gap-2 mb-4 border-b border-border" data-testid="orders-tabs">
        <button
          type="button"
          onClick={() => setActiveTab('active')}
          className={`px-4 py-2.5 text-sm font-bold border-b-2 transition flex items-center gap-2 -mb-px ${
            activeTab === 'active'
              ? 'border-brand-main text-brand-main'
              : 'border-transparent text-txt-secondary hover:text-txt-primary'
          }`}
          data-testid="tab-active-orders"
        >
          <ShoppingBag className="w-4 h-4" />
          Pedidos
          <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${activeTab === 'active' ? 'bg-brand-light text-brand-main' : 'bg-bg-secondary text-txt-secondary'}`}>
            {activeTotal}
          </span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab('written_off')}
          className={`px-4 py-2.5 text-sm font-bold border-b-2 transition flex items-center gap-2 -mb-px ${
            activeTab === 'written_off'
              ? 'border-amber-600 text-amber-700'
              : 'border-transparent text-txt-secondary hover:text-txt-primary'
          }`}
          data-testid="tab-written-off-orders"
        >
          <Archive className="w-4 h-4" />
          Pedidos Baixados
          <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${activeTab === 'written_off' ? 'bg-amber-100 text-amber-800' : 'bg-bg-secondary text-txt-secondary'}`}>
            {writtenOffTotal}
          </span>
        </button>
      </div>

      {backfillResult && (
        <div className="mb-4 bg-white border border-emerald-200 rounded-xl p-4 flex flex-wrap items-center gap-4" data-testid="backfill-result-card">
          <div className="flex-1 min-w-[260px]">
            <div className="text-sm font-bold text-emerald-700">Backfill concluído</div>
            <div className="text-xs text-txt-secondary mt-1">
              {backfillResult.total_scanned} pedido(s) escaneados · {backfillResult.filled_cpf} CPF preenchido(s) ({backfillResult.cpf_sources?.user || 0} do cadastro) · {backfillResult.filled_cep} CEP preenchido(s) ({backfillResult.cep_sources?.user_address || 0} do cadastro, {backfillResult.cep_sources?.prior_order || 0} de pedidos anteriores)
            </div>
            <div className="text-xs font-semibold text-rose-700 mt-1">
              {backfillResult.still_missing?.length || 0} pedido(s) ainda precisam de correção manual (clientes sem CPF cadastrado em lugar nenhum).
            </div>
          </div>
          <Button variant="ghost" size="sm" onClick={() => setBackfillResult(null)} data-testid="close-backfill-result"><X className="w-4 h-4" /></Button>
        </div>
      )}

      <div className="bg-white rounded-xl border border-border p-4 mb-4 flex gap-3 flex-wrap items-center">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
          <input
            type="text"
            placeholder="Buscar por ID, cliente ou email..."
            value={search}
            onChange={e => setSearch(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && load(1, activeTab)}
            className="w-full h-10 pl-10 pr-4 bg-bg-secondary border border-border rounded-lg text-sm"
          />
        </div>
        {activeTab === 'active' && (
          <>
            <select value={status} onChange={e => setStatus(e.target.value)} className="h-10 px-3 bg-bg-secondary border border-border rounded-lg text-sm" data-testid="status-filter">
              {STATUSES.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
            <select value={networkFilter} onChange={e => setNetworkFilter(e.target.value)} className="h-10 px-3 bg-bg-secondary border border-border rounded-lg text-sm font-medium" data-testid="network-type-filter">
              <option value="">Todos os tipos (Clientes e Redes)</option>
              <option value="customer">👤 Cliente Final (Consumidor)</option>
              <option value="distributor">🏢 Todos os Distribuidores (Redes)</option>
              <option value="network_1">💼 Rede 1 (Equipe Corporativa)</option>
              <option value="network_2">👔 Rede 2 (Equipe Propagandista)</option>
            </select>
            <label className={`h-10 px-3 inline-flex items-center gap-2 rounded-lg text-sm cursor-pointer border ${missingOnly ? 'bg-rose-50 border-rose-300 text-rose-700' : 'bg-bg-secondary border-border'}`} data-testid="missing-data-filter">
              <input type="checkbox" checked={missingOnly} onChange={(e) => setMissingOnly(e.target.checked)} />
              <AlertTriangle className="w-4 h-4" />
              Dados incompletos
            </label>
            <label className={`h-10 px-3 inline-flex items-center gap-2 rounded-lg text-sm cursor-pointer border ${pickupOnly ? 'bg-orange-50 border-orange-300 text-orange-700' : 'bg-bg-secondary border-border'}`} data-testid="pickup-filter">
              <input type="checkbox" checked={pickupOnly} onChange={(e) => setPickupOnly(e.target.checked)} />
              <Store className="w-4 h-4" />
              Retirada no local
            </label>
            <label className={`h-10 px-3 inline-flex items-center gap-2 rounded-lg text-sm cursor-pointer border ${missingNfOnly ? 'bg-indigo-50 border-indigo-300 text-indigo-700 font-medium' : 'bg-bg-secondary border-border'}`} data-testid="missing-nf-filter">
              <input type="checkbox" checked={missingNfOnly} onChange={(e) => setMissingNfOnly(e.target.checked)} />
              <Paperclip className="w-4 h-4 text-indigo-600" />
              Sem Nota Fiscal
            </label>
          </>
        )}
        <Button variant="outline" onClick={() => load(1, activeTab)}>Buscar</Button>
      </div>

      {loading ? <div className="p-10 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div> : activeTab === 'written_off' ? (
        /* TABELA SEPARADA EXCLUSIVA PARA PEDIDOS BAIXADOS */
        <div className="bg-white rounded-xl border border-amber-200 overflow-hidden" data-testid="written-off-orders-table">
          <div className="bg-amber-50/70 border-b border-amber-200 px-4 py-3 flex items-center justify-between flex-wrap gap-2">
            <div className="text-xs text-amber-950 flex items-center gap-2">
              <Archive className="w-4 h-4 text-amber-700" />
              <span>
                <strong>Pedidos Baixados</strong> — pedidos com pagamento pendente expirado ou baixados manualmente (removidos da lista principal).
                {writeoffConfig && (
                  <span className="ml-2 text-amber-800">
                    · Regra automática: <strong>{writeoffConfig.enabled ? `Ativa (${writeoffConfig.label})` : 'Desativada'}</strong>
                  </span>
                )}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setShowWriteoffModal(true)}
              className="text-xs font-bold text-amber-800 hover:underline flex items-center gap-1"
            >
              <Settings className="w-3.5 h-3.5" /> Configurar tempo
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-bg-secondary text-xs uppercase text-txt-secondary">
                <tr>
                  <th className="text-left p-3">Pedido</th>
                  <th className="text-left p-3">Cliente</th>
                  <th className="text-left p-3">Criado em</th>
                  <th className="text-left p-3">Baixado em</th>
                  <th className="text-left p-3">Origem / Motivo</th>
                  <th className="text-right p-3">Total</th>
                  <th className="text-right p-3">Ações</th>
                </tr>
              </thead>
              <tbody>
                {orders.map(o => (
                  <tr key={o.order_id} className="border-t border-border hover:bg-amber-50/30" data-testid={`written-off-row-${o.order_id}`}>
                    <td className="p-3 font-mono text-xs">
                      #{o.order_id.slice(-8).toUpperCase()}
                      <div className="mt-0.5">
                        <Badge variant="error">Baixado</Badge>
                      </div>
                    </td>
                    <td className="p-3">
                      <div className="font-semibold">{o.customer_name}</div>
                      <div className="text-xs text-txt-secondary">{o.customer_email}</div>
                      {(o.customer_cpf || o.customer_cpf_digits) && (
                        <div className="text-[11px] text-txt-secondary font-mono mt-0.5">
                          CPF: {formatCpf(o.customer_cpf || o.customer_cpf_digits)}
                        </div>
                      )}
                    </td>
                    <td className="p-3 text-xs text-txt-secondary">{formatDateTime(o.created_at)}</td>
                    <td className="p-3 text-xs font-medium text-amber-900">
                      {o.written_off_at ? formatDateTime(o.written_off_at) : '—'}
                    </td>
                    <td className="p-3 text-xs">
                      <span className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold uppercase mb-1 ${
                        o.written_off_mode === 'auto' || o.written_off_by === 'auto'
                          ? 'bg-amber-100 text-amber-800 border border-amber-200'
                          : 'bg-slate-100 text-slate-700 border border-slate-200'
                      }`}>
                        {o.written_off_mode === 'auto' || o.written_off_by === 'auto' ? 'Automática' : `Manual (${o.written_off_by || 'admin'})`}
                      </span>
                      <div className="text-txt-secondary max-w-xs">{o.written_off_reason || 'Pagamento pendente expirado'}</div>
                    </td>
                    <td className="p-3 text-right font-bold text-txt-secondary line-through">{formatCurrency(o.total)}</td>
                    <td className="p-3 text-right whitespace-nowrap">
                      <button onClick={() => setSelected(o)} className="p-2 hover:bg-bg-secondary rounded" title="Ver detalhes" data-testid={`view-written-off-${o.order_id}`}>
                        <Eye className="w-4 h-4" />
                      </button>
                      <button onClick={() => restoreWrittenOffOrder(o)} className="p-2 hover:bg-emerald-50 rounded ml-1" title="Restaurar para lista de pedidos" data-testid={`restore-written-off-${o.order_id}`}>
                        <RotateCcw className="w-4 h-4 text-emerald-600" />
                      </button>
                      <button onClick={() => deleteOrder(o)} className="p-2 hover:bg-red-50 rounded ml-1" title="Deletar permanentemente" data-testid={`delete-written-off-${o.order_id}`}>
                        <Trash2 className="w-4 h-4 text-red-500" />
                      </button>
                    </td>
                  </tr>
                ))}
                {orders.length === 0 && (
                  <tr>
                    <td colSpan={7} className="p-10 text-center text-txt-secondary">
                      Nenhum pedido baixado encontrado.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="px-4 pb-4">
            <Pagination page={page} pages={pages} total={total} limit={PAGE_LIMIT} onChange={(p) => load(p, 'written_off')} testId="written-off-pagination" />
          </div>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-border overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-bg-secondary text-xs uppercase text-txt-secondary">
                <tr>
                  <th className="text-left p-3">Pedido</th>
                  <th className="text-left p-3">Cliente / Origem</th>
                  <th className="text-left p-3">Data</th>
                  <th className="text-right p-3">Total</th>
                  <th className="text-center p-3">Status</th>
                  <th className="text-left p-3">Rastreio</th>
                  <th className="text-right p-3">Ações</th>
                </tr>
              </thead>
              <tbody>
                {orders.map(o => {
                  const s = STATUS_LABELS[o.order_status] || STATUS_LABELS.pending;
                  const gaps = orderHasGaps(o);
                  const isPickup = !!o.is_pickup;
                  const netType = o.customer_network_type || 'customer';
                  return (
                    <tr key={o.order_id} className={`border-t border-border hover:bg-bg-secondary/50 ${isPickup ? 'bg-orange-50/50' : ''} ${gaps ? 'bg-rose-50/40' : ''}`} data-testid={`order-row-${o.order_id}`}>
                      <td className="p-3 font-mono text-xs">
                        #{o.order_id.slice(-8).toUpperCase()}
                        {isPickup && (
                          <span className="ml-2 inline-flex items-center gap-1 text-[10px] font-black uppercase text-white bg-orange-600 px-1.5 py-0.5 rounded" title="Pedido para retirada no local">
                            <Store className="w-3 h-3" />
                            RETIRADA
                          </span>
                        )}
                        {gaps && (
                          <span className="ml-2 inline-flex items-center gap-1 text-[10px] font-bold uppercase text-rose-700 bg-rose-100 px-1.5 py-0.5 rounded" title={[isMissingCpf(o) && 'CPF', isMissingCep(o) && 'CEP'].filter(Boolean).join(' + ')}>
                            <AlertTriangle className="w-3 h-3" />
                            {isMissingCpf(o) ? 'CPF' : ''}{isMissingCpf(o) && isMissingCep(o) ? '+' : ''}{isMissingCep(o) ? 'CEP' : ''}
                          </span>
                        )}
                      </td>
                      <td className="p-3">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="font-semibold">{o.customer_name}</span>
                          {netType === 'network_1' ? (
                            <span className="inline-flex items-center text-[10px] font-bold uppercase text-purple-700 bg-purple-100 px-1.5 py-0.5 rounded" title="Distribuidor - Rede 1 (Corporativa)" data-testid={`net-badge-${o.order_id}`}>
                              Rede 1
                            </span>
                          ) : netType === 'network_2' ? (
                            <span className="inline-flex items-center text-[10px] font-bold uppercase text-sky-700 bg-sky-100 px-1.5 py-0.5 rounded" title="Distribuidor - Rede 2 (Propagandista)" data-testid={`net-badge-${o.order_id}`}>
                              Rede 2
                            </span>
                          ) : (
                            <span className="inline-flex items-center text-[10px] font-medium uppercase text-gray-600 bg-gray-100 px-1.5 py-0.5 rounded" title="Cliente Final (Consumidor)" data-testid={`net-badge-${o.order_id}`}>
                              Cliente Final
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-txt-secondary">{o.customer_email}</div>
                        {(o.customer_cpf || o.customer_cpf_digits || o.customer_phone || o.shipping_address?.phone || o.pickup_snapshot?.phone) && (
                          <div className="text-[11px] text-txt-secondary font-mono mt-0.5">
                            {formatCpf(o.customer_cpf || o.customer_cpf_digits) && <span className="mr-2">CPF: {formatCpf(o.customer_cpf || o.customer_cpf_digits)}</span>}
                            {formatPhone(o.customer_phone || o.shipping_address?.phone || o.pickup_snapshot?.phone) && <span>Tel: {formatPhone(o.customer_phone || o.shipping_address?.phone || o.pickup_snapshot?.phone)}</span>}
                          </div>
                        )}
                      </td>
                      <td className="p-3 text-xs">{formatDateTime(o.created_at)}</td>
                      <td className="p-3 text-right font-bold">{formatCurrency(o.total)}</td>
                      <td className="p-3 text-center"><Badge variant={s.variant}>{s.label}</Badge></td>
                      <td className="p-3">
                        {o.tracking_code ? (
                          <CopyTrackingCode code={o.tracking_code} />
                        ) : (
                          <span className="text-txt-secondary text-xs">—</span>
                        )}
                      </td>
                      <td className="p-3 text-right">
                        {gaps && (
                          <button onClick={() => setFixing(o)} className="p-2 hover:bg-rose-100 rounded ml-1" data-testid={`fix-order-${o.order_id}`} title="Completar CPF/CEP">
                            <FileEdit className="w-4 h-4 text-rose-600" />
                          </button>
                        )}
                        <button onClick={() => setSelected(o)} className="p-2 hover:bg-bg-secondary rounded" data-testid={`view-order-${o.order_id}`}><Eye className="w-4 h-4" /></button>
                        <button onClick={() => resendInvoice(o, false)} className="p-2 hover:bg-emerald-50 rounded ml-1" data-testid={`resend-invoice-${o.order_id}`} title="Reenviar fatura detalhada por e-mail"><Mail className="w-4 h-4 text-emerald-600" /></button>
                        {/* Iter 55 & Opery: Nota Fiscal / DANFE */}
                        {(o.nf_meta || o.opery_nf_xml || o.opery_nf_number || o.opery_nf_pdf_url) ? (
                          <>
                            <button
                              onClick={() => downloadNf(o)}
                              className="p-2 hover:bg-sky-50 rounded ml-1"
                              data-testid={`nf-download-${o.order_id}`}
                              title={o.nf_meta ? `Baixar NF: ${o.nf_meta.name} · ${new Date(o.nf_meta.uploaded_at).toLocaleString('pt-BR')} por ${o.nf_meta.uploaded_by_name || '—'}` : `Baixar DANFE (NF ${o.opery_nf_number || 'Opery'})`}
                            >
                              <Download className="w-4 h-4 text-sky-600" />
                            </button>
                            <button
                              onClick={() => setNfOrder(o)}
                              className="p-2 hover:bg-amber-50 rounded ml-1"
                              data-testid={`nf-replace-${o.order_id}`}
                              title="Alterar / Substituir NF anexada"
                            >
                              <FileEdit className="w-4 h-4 text-amber-600" />
                            </button>
                          </>
                        ) : (
                          <button
                            onClick={() => setNfOrder(o)}
                            className="p-2 hover:bg-indigo-50 rounded ml-1"
                            data-testid={`nf-attach-${o.order_id}`}
                            title="Anexar Nota Fiscal"
                          >
                            <Paperclip className="w-4 h-4 text-indigo-600" />
                          </button>
                        )}
                        {o.order_status === 'pending' && o.payment_status !== 'paid' && (
                          <button onClick={() => writeOffOrder(o)} className="p-2 hover:bg-amber-50 rounded ml-1" data-testid={`writeoff-order-${o.order_id}`} title="Dar baixa neste pedido pendente (move para Pedidos Baixados)">
                            <Archive className="w-4 h-4 text-amber-600" />
                          </button>
                        )}
                        <button onClick={() => deleteOrder(o)} className="p-2 hover:bg-red-50 rounded ml-1" data-testid={`delete-order-${o.order_id}`} title="Deletar pedido"><Trash2 className="w-4 h-4 text-red-500" /></button>
                      </td>
                    </tr>
                  );
                })}
                {orders.length === 0 && <tr><td colSpan={6} className="p-10 text-center text-txt-secondary">Nenhum pedido.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="px-4 pb-4">
            <Pagination page={page} pages={pages} total={total} limit={PAGE_LIMIT} onChange={(p) => load(p)} testId="orders-pagination" />
          </div>
        </div>
      )}

      {selected && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={() => setSelected(null)}>
          <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
            <div className="sticky top-0 bg-white border-b border-border p-5 flex items-center justify-between">
              <h2 className="font-heading font-black text-lg">Pedido #{selected.order_id.slice(-8).toUpperCase()}</h2>
              <button onClick={() => setSelected(null)}><X className="w-5 h-5" /></button>
            </div>
            <div className="p-5 space-y-4">
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <div className="text-txt-secondary text-xs">Cliente</div>
                  <div className="font-bold">{selected.customer_name}</div>
                  <div className="text-xs text-txt-secondary">{selected.customer_email}</div>
                  <div className="text-xs text-txt-secondary mt-1 space-y-0.5 font-mono">
                    <div><span className="font-sans font-semibold text-txt-primary">CPF:</span> {formatCpf(selected.customer_cpf || selected.customer_cpf_digits) || '—'}</div>
                    <div><span className="font-sans font-semibold text-txt-primary">Telefone:</span> {formatPhone(selected.customer_phone || selected.shipping_address?.phone || selected.pickup_snapshot?.phone) || '—'}</div>
                  </div>
                </div>
                <div>
                  <div className="text-txt-secondary text-xs">Pagamento</div>
                  <div className="font-bold">{selected.payment_method === 'payroll' ? 'Desconto em Folha (Convênio)' : selected.payment_method}</div>
                  <div className="text-xs">{selected.payment_status}</div>
                  {(selected.payment_method === 'payroll' || selected.payroll_acceptance_audit) && (
                    <button
                      type="button"
                      onClick={() => setAcceptanceModal(selected)}
                      className="mt-2 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 text-xs font-semibold transition-colors"
                      data-testid="view-acceptance-btn"
                    >
                      <ShieldCheck className="w-4 h-4 text-indigo-600" />
                      Ver Aceite Digital (Termo)
                    </button>
                  )}
                </div>
              </div>

              {selected.is_pickup ? (
                <div className="bg-orange-50 border-2 border-orange-300 rounded-xl p-4" data-testid="order-pickup-card">
                  <div className="text-orange-700 font-black flex items-center gap-2 mb-2">
                    <Store className="w-5 h-5" /> RETIRADA NO LOCAL — Não enviar
                  </div>
                  <div className="text-sm space-y-1 text-txt-primary">
                    <div><span className="font-semibold">Endereço:</span> {selected.pickup_snapshot?.address || selected.shipping_address?.street}</div>
                    {selected.pickup_snapshot?.hours && <div><span className="font-semibold">Horário:</span> {selected.pickup_snapshot.hours}</div>}
                    {selected.pickup_snapshot?.phone && <div><span className="font-semibold">Telefone:</span> {selected.pickup_snapshot.phone}</div>}
                    {selected.pickup_snapshot?.instructions && <div className="italic text-txt-secondary">{selected.pickup_snapshot.instructions}</div>}
                  </div>
                  <div className="text-[11px] text-amber-900 mt-3 pt-3 border-t border-orange-200">
                    Cliente apresentará a fatura recebida por e-mail no ato da retirada.
                  </div>
                </div>
              ) : (
                <div>
                  <div className="text-txt-secondary text-xs mb-1">Endereço</div>
                  <div className="text-sm">
                    {selected.shipping_address?.street}, {selected.shipping_address?.number} - {selected.shipping_address?.neighborhood}<br />
                    {selected.shipping_address?.city}/{selected.shipping_address?.state} · CEP {selected.shipping_address?.zip_code}
                  </div>
                </div>
              )}

              <div>
                <div className="text-txt-secondary text-xs mb-2">Itens do Pedido</div>
                <div className="space-y-2.5">
                  {selected.items.map((it, i) => (
                    <div key={i} className="text-sm p-3 bg-bg-secondary rounded-xl border border-border/60 space-y-2">
                      <div className="flex justify-between items-start gap-2">
                        <div>
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-semibold text-txt-primary">{it.quantity}x {it.name}</span>
                            {it.variation_label && (
                              <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-indigo-100 text-indigo-900 border border-indigo-200">
                                {it.variation_label}
                              </span>
                            )}
                            {it.is_kit && (
                              <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-orange-100 text-orange-900 border border-orange-300">
                                📦 KIT ({it.kit_items?.length || 0} itens)
                              </span>
                            )}
                          </div>
                          {!it.is_kit && it.sku && (
                            <div className="font-mono text-[11px] text-txt-secondary mt-0.5">SKU: {it.sku}</div>
                          )}
                          {it.is_kit && it.sku && (
                            <div className="font-mono text-[11px] text-txt-secondary mt-0.5">SKU Geral: {it.sku}</div>
                          )}
                        </div>
                        <span className="font-bold text-txt-primary shrink-0">{formatCurrency(it.total)}</span>
                      </div>

                      {/* Composição do Kit para Separação */}
                      {it.is_kit && Array.isArray(it.kit_items) && it.kit_items.length > 0 && (
                        <div className="bg-orange-50/90 border border-orange-200/90 rounded-lg p-2.5 text-xs text-orange-950">
                          <div className="font-bold text-orange-900 flex items-center gap-1.5 mb-1.5 uppercase text-[10px] tracking-wider">
                            <Package className="w-3.5 h-3.5 text-orange-600" />
                            Composição para Separação / Expedição:
                          </div>
                          <div className="space-y-1">
                            {it.kit_items.map((kItem, ki) => {
                              const kQty = parseInt(kItem.quantity, 10) || 1;
                              const totalToPick = kQty * (parseInt(it.quantity, 10) || 1);
                              return (
                                <div key={ki} className="flex justify-between items-center bg-white/80 px-2.5 py-1 rounded border border-orange-100 text-xs">
                                  <span>
                                    <b className="text-gray-900">{totalToPick}x</b> <span className="text-gray-800">{kItem.name}</span>{' '}
                                    {it.quantity > 1 && <span className="text-[10px] text-gray-500">({kQty} un/kit)</span>}
                                  </span>
                                  <span className="font-mono text-[10px] font-bold bg-orange-100 text-orange-900 px-2 py-0.5 rounded border border-orange-200">
                                    SKU: {kItem.sku || 'S/N'}
                                  </span>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {/* Status da pontuação Maxx por item */}
                      {(() => {
                        const st = maxxPointsData?.items_status?.[it.product_id];
                        const pts = st ? st.points_total : Math.round((Number(it.points_value || 0) * Number(it.quantity || 1)) * 100) / 100;
                        const sent = Boolean(st?.sent_to_maxx);
                        const hasPts = st ? st.has_points : pts > 0;
                        const isSending = sendingMaxxItem === it.product_id;

                        return (
                          <div className="pt-2 mt-1 border-t border-border/60 flex flex-wrap items-center justify-between gap-2 text-xs">
                            <div className="flex flex-wrap items-center gap-2">
                              {loadingMaxxPoints && !st ? (
                                <span className="text-[11px] text-txt-secondary inline-flex items-center gap-1">
                                  <Loader2 className="w-3 h-3 animate-spin" /> Verificando pontuação Maxx...
                                </span>
                              ) : !hasPts ? (
                                <span className="text-[11px] text-txt-secondary bg-white px-2 py-0.5 rounded border border-border">
                                  Sem pontuação Maxx (0 pts)
                                </span>
                              ) : sent ? (
                                <>
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-800 border border-emerald-200">
                                    ✓ Pontuação Maxx enviada ({pts} pts)
                                  </span>
                                  {st.sent_at && (
                                    <span className="text-[11px] text-txt-secondary">
                                      em {formatDateTime(st.sent_at)}
                                    </span>
                                  )}
                                  {st.recipients?.some(r => r.source === 'team1_indicated') && (
                                    <span className="text-[10px] text-indigo-700 bg-indigo-50 px-1.5 py-0.5 rounded border border-indigo-200">
                                      + espelho Equipe 1
                                    </span>
                                  )}
                                </>
                              ) : (
                                <>
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-800 border border-amber-200">
                                    ⏳ Pontuação Maxx não enviada ({pts} pts)
                                  </span>
                                  {st?.last_error && (
                                    <span className="text-[11px] text-red-600 font-medium truncate max-w-[240px]" title={st.last_error}>
                                      Erro: {st.last_error}
                                    </span>
                                  )}
                                </>
                              )}
                            </div>

                            {hasPts && (
                              <button
                                type="button"
                                disabled={isSending || loadingMaxxPoints}
                                onClick={() => handleResendItemMaxx(it, st)}
                                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-bold border transition disabled:opacity-50 ${
                                  sent
                                    ? 'bg-white hover:bg-amber-50 text-amber-800 border-amber-300'
                                    : 'bg-brand-main hover:bg-orange-600 text-white border-brand-main'
                                }`}
                                data-testid={`resend-maxx-item-${it.product_id}`}
                              >
                                {isSending ? (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                ) : (
                                  <RotateCcw className="w-3 h-3" />
                                )}
                                {sent ? 'Reenviar pontuação' : 'Enviar pontuação'}
                              </button>
                            )}
                          </div>
                        );
                      })()}
                    </div>
                  ))}
                </div>
              </div>

              {selected.affiliate_id && (
                <div className="bg-brand-light border border-brand-main/20 rounded-lg p-3 text-sm">
                  <div className="font-bold text-brand-main">Cashback de Indicação</div>
                  <div className="text-xs">Código {selected.affiliate_code} · {formatCurrency(selected.affiliate_commission)}</div>
                </div>
              )}

              <div className="border border-emerald-200 bg-emerald-50/40 rounded-lg p-3 flex items-center justify-between gap-3">
                <div>
                  <div className="text-sm font-bold text-emerald-700 flex items-center gap-2"><Mail className="w-4 h-4" /> Fatura detalhada por e-mail</div>
                  <div className="text-[11px] text-txt-secondary">Envia ao destinatário configurado em Faturamento ou para um e-mail específico.</div>
                </div>
                <div className="flex gap-2 shrink-0">
                  <Button size="sm" variant="outline" onClick={() => resendInvoice(selected, false)} data-testid="resend-invoice-modal-btn">Reenviar</Button>
                  <Button size="sm" variant="ghost" onClick={() => resendInvoice(selected, true)} data-testid="resend-invoice-other-btn">Outro e-mail…</Button>
                </div>
              </div>

              {selected.invoice_number ? (
                <div className="bg-emerald-50 border border-emerald-200 rounded-lg p-3 flex items-center justify-between">
                  <div>
                    <div className="text-xs text-emerald-700 font-semibold">Nota emitida</div>
                    <div className="font-mono font-bold">{selected.invoice_number}</div>
                  </div>
                  <a href={`/pedido/${selected.order_id}/nota`} target="_blank" rel="noreferrer" className="text-brand-main font-semibold text-sm hover:underline" data-testid="admin-view-invoice">
                    Ver / Imprimir
                  </a>
                </div>
              ) : (selected.order_status === 'paid' || selected.order_status === 'shipped' || selected.order_status === 'delivered') ? (
                <Button size="sm" variant="outline" onClick={async () => {
                  try {
                    await api.post(`/api/admin/orders/${selected.order_id}/issue-invoice`);
                    toast.success('Nota emitida');
                    await load(page);
                    const updated = orders.find(x => x.order_id === selected.order_id);
                    if (updated) setSelected(updated);
                  } catch (err) { toast.error(err.message); }
                }} data-testid="issue-invoice-btn">Emitir nota de faturamento</Button>
              ) : null}

              {/* Opery Sync section */}
              <OperySyncSection order={selected} onRefresh={async () => { await load(page); const u = orders.find(x => x.order_id === selected.order_id); if (u) setSelected(u); }} />

              <div className="space-y-1 text-sm pt-3 border-t border-border">
                <div className="flex justify-between"><span>Subtotal</span><span>{formatCurrency(selected.subtotal)}</span></div>
                <div className="flex justify-between"><span>Frete</span><span>{formatCurrency(selected.shipping_cost)}</span></div>
                {selected.discount_amount > 0 && (
                  <div className="flex justify-between text-emerald-600">
                    <span>
                      {selected.coupon_code
                        ? `Cupom (${selected.coupon_code})`
                        : selected.discount_rules_applied?.length
                        ? `Desconto (${selected.discount_rules_applied.map(r => r.badge_text || r.name).join(', ')})`
                        : 'Desconto'}
                    </span>
                    <span>−{formatCurrency(selected.discount_amount)}</span>
                  </div>
                )}
                {selected.cashback_discount > 0 && (
                  <div className="flex justify-between text-amber-700 font-medium" data-testid="admin-order-cashback-discount">
                    <span className="flex items-center gap-1.5"><Sparkles className="w-3.5 h-3.5 text-amber-600" /> Desconto Cashback (30%)</span>
                    <span>−{formatCurrency(selected.cashback_discount)}</span>
                  </div>
                )}
                {selected.voucher_used > 0 && (
                  <div className="flex justify-between text-emerald-600"><span>Voucher</span><span>−{formatCurrency(selected.voucher_used)}</span></div>
                )}
                <div className="flex justify-between font-black pt-2 border-t border-border"><span>Total</span><span>{formatCurrency(selected.total)}</span></div>
              </div>

              {/* Auditoria Jurídica do Aceite Digital de Cashback */}
              {selected.cashback_audit && (
                <div className="mt-3 p-3 bg-amber-50/70 border border-amber-200 rounded-xl text-xs space-y-1.5" data-testid="admin-cashback-audit">
                  <div className="font-bold text-amber-900 flex items-center gap-1.5">
                    <ShieldCheck className="w-4 h-4 text-amber-600" />
                    Aceite Legal de Cashback Registrado
                  </div>
                  <div className="text-[11px] text-amber-950/80 space-y-1">
                    <div><b>Titular:</b> {selected.cashback_audit.user_name} (CPF: {selected.cashback_audit.user_cpf})</div>
                    <div><b>Data/Hora do Aceite:</b> {selected.cashback_audit.accepted_at_br || selected.cashback_audit.accepted_at_utc}</div>
                    <div><b>IP de Origem:</b> <span className="font-mono bg-white px-1.5 py-0.5 rounded border border-amber-200 text-amber-900 font-semibold">{selected.cashback_audit.ip_address}</span></div>
                    <div><b>Dispositivo / Navegador:</b> <span className="truncate block font-mono text-[10px] text-txt-secondary">{selected.cashback_audit.user_agent}</span></div>
                    <div><b>Localização / Entrega:</b> {selected.cashback_audit.location_reference || 'N/A'}</div>
                    {selected.cashback_audit.consent_hash && (
                      <div><b>Hash de Integridade (SHA-256):</b> <span className="font-mono text-[10px] block break-all text-txt-secondary">{selected.cashback_audit.consent_hash}</span></div>
                    )}
                  </div>
                </div>
              )}

              {(selected.written_off || selected.order_status === 'written_off') && (
                <div className="bg-amber-50 border border-amber-300 rounded-xl p-4 text-xs space-y-2" data-testid="order-written-off-banner">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="font-bold text-amber-900 flex items-center gap-1.5 text-sm">
                      <Archive className="w-4 h-4 text-amber-700" /> Pedido Baixado
                    </div>
                    <Button size="sm" variant="outline" onClick={() => restoreWrittenOffOrder(selected)} className="border-emerald-300 text-emerald-700 hover:bg-emerald-50">
                      <RotateCcw className="w-3.5 h-3.5" /> Restaurar para pedidos ativos
                    </Button>
                  </div>
                  <div className="text-amber-950/80 space-y-0.5">
                    <div><b>Baixado em:</b> {selected.written_off_at ? formatDateTime(selected.written_off_at) : '—'}</div>
                    <div><b>Origem:</b> {selected.written_off_mode === 'auto' || selected.written_off_by === 'auto' ? 'Baixa automática' : `Manual (${selected.written_off_by || 'admin'})`}</div>
                    <div><b>Motivo:</b> {selected.written_off_reason || 'Pagamento pendente expirado'}</div>
                  </div>
                </div>
              )}

              <div className="border-t border-border pt-4">
                <div className="text-sm font-bold mb-2">Atualizar status</div>
                <div className="flex flex-wrap gap-2">
                  {['pending', 'paid', 'separating', 'shipped', 'available_for_pickup', 'delivered', 'cancelled'].map(st => (
                    <button
                      key={st}
                      onClick={() => updateStatus(selected.order_id, st)}
                      disabled={selected.order_status === st}
                      className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${selected.order_status === st ? 'bg-brand-main text-white border-brand-main' : 'border-border hover:bg-bg-secondary'}`}
                      data-testid={`set-status-${st}`}
                    >
                      {STATUSES.find(s => s.value === st)?.label}
                    </button>
                  ))}
                  {selected.order_status === 'pending' && selected.payment_status !== 'paid' && !selected.written_off && (
                    <button
                      onClick={() => writeOffOrder(selected)}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold border border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100 flex items-center gap-1"
                      data-testid="writeoff-order-modal-btn"
                    >
                      <Archive className="w-3.5 h-3.5" /> Dar baixa (mover para baixados)
                    </button>
                  )}
                </div>
              </div>

              {/* Zona de perigo */}
              <div className="mt-6 pt-4 border-t border-red-200">
                <h3 className="text-sm font-bold text-red-600 mb-2">Zona de perigo</h3>
                <p className="text-xs text-txt-secondary mb-3">Deletar um pedido remove todas as cashbacks, pontos e logs gerados por ele, e reverte estoque e cupom.</p>
                <Button variant="outline" onClick={() => deleteOrder(selected)} className="border-red-300 text-red-600 hover:bg-red-50" data-testid="delete-order-modal-btn">
                  <Trash2 className="w-4 h-4" /> Deletar pedido permanentemente
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
      
      {fixing && (
        <FixOrderModal
          order={fixing}
          onClose={() => setFixing(null)}
          onSaved={(updated) => {
            setOrders((prev) => prev.map((x) => (x.order_id === updated.order_id ? updated : x)));
            if (selected?.order_id === updated.order_id) setSelected(updated);
            setFixing(null);
          }}
        />
      )}
      {trackingModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white rounded-xl p-6 shadow-xl max-w-sm w-full mx-4">
            <h2 className="text-lg font-bold mb-4">Adicionar código de rastreamento</h2>
            <Input
              type="text"
              placeholder="Ex: AA123456789BR"
              value={trackingCode}
              onChange={e => setTrackingCode(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && submitTrackingCode()}
              className="mb-4"
            />
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => { setTrackingModal(null); setTrackingCode(''); }} className="flex-1">Cancelar</Button>
              <Button onClick={submitTrackingCode} className="flex-1">Enviar com rastreamento</Button>
            </div>
          </div>
        </div>
      )}

      {/* Iter 55: NF upload modal */}
      {nfOrder && (
        <NfUploadModal
          order={nfOrder}
          onClose={() => setNfOrder(null)}
          onSaved={async () => { setNfOrder(null); await load(page); }}
        />
      )}

      {/* Aceite Digital Modal */}
      {acceptanceModal && (
        <PayrollAcceptanceModal
          order={acceptanceModal}
          auditData={acceptanceModal.payroll_acceptance_audit}
          onClose={() => setAcceptanceModal(null)}
        />
      )}

      {/* Modal de Configuração de Baixa Automática de Pedidos Pendentes */}
      {showWriteoffModal && (
        <WriteoffConfigModal
          config={writeoffConfig}
          onClose={() => setShowWriteoffModal(false)}
          onSaved={async (updatedCfg) => {
            setWriteoffConfig(updatedCfg);
            await load(1, activeTab);
          }}
          onRunNow={async () => {
            await runBatchWriteoff();
          }}
          running={runningWriteoff}
        />
      )}
    </div>
  );
}

function WriteoffConfigModal({ config, onClose, onSaved, onRunNow, running }) {
  const [enabled, setEnabled] = useState(!!config?.enabled);
  const [value, setValue] = useState(config?.value ?? 72);
  const [unit, setUnit] = useState(config?.unit === 'days' ? 'days' : 'hours');
  const [saving, setSaving] = useState(false);

  const handleSave = async (e) => {
    e.preventDefault();
    const numVal = parseInt(value, 10);
    if (!numVal || numVal < 1) {
      toast.error('Informe um tempo mínimo de 1 hora ou 1 dia.');
      return;
    }
    setSaving(true);
    try {
      const updated = await api.put('/api/admin/orders/auto-writeoff-config', {
        enabled,
        value: numVal,
        unit,
      });
      toast.success('Configuração de baixa automática salva!');
      await onSaved?.(updated);
    } catch (err) {
      toast.error(err.message || 'Erro ao salvar configuração');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={onClose} data-testid="writeoff-config-modal">
      <div className="bg-white rounded-2xl max-w-lg w-full overflow-hidden shadow-2xl border border-border" onClick={e => e.stopPropagation()}>
        <div className="p-5 border-b border-border flex items-center justify-between bg-amber-50/50">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-amber-100 text-amber-700 flex items-center justify-center">
              <Clock className="w-5 h-5" />
            </div>
            <div>
              <h2 className="font-heading font-black text-lg text-txt-primary">Baixa Automática de Pedidos</h2>
              <p className="text-xs text-txt-secondary">Remove pedidos com pagamento pendente expirado da lista principal.</p>
            </div>
          </div>
          <button onClick={onClose} className="p-1 text-txt-secondary hover:text-txt-primary"><X className="w-5 h-5" /></button>
        </div>

        <form onSubmit={handleSave} className="p-5 space-y-5">
          <label className="flex items-start gap-3 p-3.5 rounded-xl border border-border bg-bg-secondary/50 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={enabled}
              onChange={e => setEnabled(e.target.checked)}
              className="mt-0.5 w-4 h-4 accent-amber-600 rounded"
              data-testid="modal-writeoff-enabled"
            />
            <div>
              <div className="text-sm font-bold text-txt-primary">Ativar baixa automática periódica</div>
              <div className="text-xs text-txt-secondary mt-0.5">
                A cada 15 minutos, o sistema verifica pedidos com pagamento pendente acima do tempo limite, estorna estoque/cashback/voucher/cupom e move para a tabela <strong>Pedidos Baixados</strong>.
              </div>
            </div>
          </label>

          <div className="grid grid-cols-2 gap-3">
            <Input
              label="Tempo pendente até baixar"
              type="number"
              min="1"
              step="1"
              value={value}
              onChange={e => setValue(e.target.value)}
              data-testid="modal-writeoff-value"
            />
            <div>
              <label className="text-sm font-bold text-txt-secondary block mb-1">Unidade</label>
              <select
                value={unit}
                onChange={e => setUnit(e.target.value)}
                className="w-full h-10 px-3 border border-border rounded-lg text-sm bg-white"
                data-testid="modal-writeoff-unit"
              >
                <option value="hours">Horas</option>
                <option value="days">Dias</option>
              </select>
            </div>
          </div>

          <div>
            <div className="text-xs font-semibold text-txt-secondary mb-1.5">Atalhos rápidos:</div>
            <div className="flex flex-wrap gap-1.5">
              {[
                { label: '12 horas', v: 12, u: 'hours' },
                { label: '24 horas', v: 24, u: 'hours' },
                { label: '48 horas', v: 48, u: 'hours' },
                { label: '3 dias', v: 3, u: 'days' },
                { label: '7 dias', v: 7, u: 'days' },
                { label: '15 dias', v: 15, u: 'days' },
                { label: '30 dias', v: 30, u: 'days' },
              ].map(p => (
                <button
                  key={p.label}
                  type="button"
                  onClick={() => { setValue(p.v); setUnit(p.u); }}
                  className={`text-xs px-2.5 py-1 rounded-lg border font-medium transition ${
                    Number(value) === p.v && unit === p.u
                      ? 'bg-amber-600 text-white border-amber-700'
                      : 'bg-bg-secondary border-border text-txt-primary hover:border-amber-400'
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          {config && (
            <div className="bg-slate-50 border border-border rounded-xl p-3.5 text-xs space-y-1">
              <div className="flex justify-between">
                <span className="text-txt-secondary">Pedidos pendentes no sistema:</span>
                <span className="font-bold">{config.total_pending_count ?? 0}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-txt-secondary">Elegíveis p/ baixa agora (&gt; {config.label}):</span>
                <span className="font-bold text-amber-700">{config.eligible_now_count ?? 0}</span>
              </div>
              {config.last_run && (
                <div className="flex justify-between pt-1 border-t border-border/60 text-[11px] text-txt-secondary">
                  <span>Última execução:</span>
                  <span>{formatDateTime(config.last_run)} ({config.last_count || 0} baixado(s))</span>
                </div>
              )}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-3 border-t border-border flex-wrap">
            <Button
              type="button"
              variant="outline"
              onClick={onRunNow}
              loading={running}
              className="border-amber-300 text-amber-800 hover:bg-amber-50 text-xs"
              data-testid="modal-run-writeoff-now"
            >
              <Play className="w-3.5 h-3.5" /> Executar baixa agora
            </Button>
            <div className="flex gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>Fechar</Button>
              <Button type="submit" loading={saving} data-testid="modal-save-writeoff-btn">
                <Save className="w-4 h-4" /> Salvar configuração
              </Button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}


function NfUploadModal({ order, onClose, onSaved }) {
  const [file, setFile] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const [saving, setSaving] = useState(false);
  const existing = order.nf_meta;
  const isReplace = !!existing;

  const handleFile = (f) => {
    if (!f) return;
    const maxBytes = 8 * 1024 * 1024;
    if (f.size > maxBytes) {
      toast.error(`Arquivo muito grande (${(f.size / 1024 / 1024).toFixed(1)} MB). Limite: 8 MB.`);
      return;
    }
    const okTypes = ['application/pdf', 'application/xml', 'text/xml', 'image/jpeg', 'image/png', 'image/webp'];
    const okExt = /\.(pdf|xml|jpg|jpeg|png|webp)$/i;
    if (!okTypes.includes(f.type) && !okExt.test(f.name)) {
      toast.error('Formato não suportado. Use PDF, XML, JPG, PNG ou WEBP.');
      return;
    }
    setFile(f);
  };

  const submit = async () => {
    if (!file) return;
    setSaving(true);
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const r = new FileReader();
        r.onload = () => resolve(r.result);
        r.onerror = reject;
        r.readAsDataURL(file);
      });
      await api.post(`/api/admin/orders/${order.order_id}/nf`, { data: dataUrl, name: file.name });
      toast.success(isReplace ? 'NF atualizada' : 'NF anexada');
      onSaved?.();
    } catch (err) { toast.error(err.message || 'Falha ao anexar NF'); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-2xl max-w-md w-full max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()} data-testid="nf-modal">
        <div className="p-5 border-b border-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileText className="w-5 h-5 text-indigo-600" />
            <h2 className="font-heading font-black text-lg">
              {isReplace ? 'Alterar Nota Fiscal' : 'Anexar Nota Fiscal'}
            </h2>
          </div>
          <button onClick={onClose} data-testid="nf-modal-close"><X className="w-5 h-5" /></button>
        </div>
        <div className="p-5 space-y-4">
          <div className="text-xs text-txt-secondary">
            Pedido <b>#{order.order_id.slice(-8).toUpperCase()}</b> · {order.customer_name}
          </div>

          {isReplace && (
            <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs">
              <div className="font-bold text-amber-900 mb-1">NF atual anexada</div>
              <div className="text-amber-800"><b>Arquivo:</b> {existing.name}</div>
              <div className="text-amber-800"><b>Enviada em:</b> {new Date(existing.uploaded_at).toLocaleString('pt-BR')}</div>
              <div className="text-amber-800"><b>Por:</b> {existing.uploaded_by_name || '—'}</div>
              <div className="text-[11px] text-amber-700 mt-1">Ao salvar, o novo arquivo substitui o atual (o histórico fica registrado).</div>
            </div>
          )}

          <div
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setDragOver(false); handleFile(e.dataTransfer.files?.[0]); }}
            className={`border-2 border-dashed rounded-xl p-6 text-center transition ${dragOver ? 'border-indigo-500 bg-indigo-50' : 'border-border bg-bg-secondary/40'}`}
            data-testid="nf-dropzone"
          >
            <Upload className="w-8 h-8 mx-auto text-indigo-500 mb-2" />
            {file ? (
              <div>
                <div className="font-bold text-sm">{file.name}</div>
                <div className="text-xs text-txt-secondary">{(file.size / 1024).toFixed(1)} KB · {file.type || 'tipo desconhecido'}</div>
                <button
                  type="button"
                  onClick={() => setFile(null)}
                  className="mt-2 text-xs text-rose-600 hover:underline"
                  data-testid="nf-remove-selected"
                >Remover</button>
              </div>
            ) : (
              <>
                <div className="text-sm text-txt-secondary">Arraste o arquivo aqui ou</div>
                <label className="inline-block mt-2 px-4 py-2 bg-indigo-600 text-white rounded-lg text-sm font-bold cursor-pointer hover:bg-indigo-700">
                  Selecionar arquivo
                  <input
                    type="file"
                    accept="application/pdf,application/xml,text/xml,image/*,.pdf,.xml,.jpg,.jpeg,.png,.webp"
                    className="hidden"
                    onChange={(e) => handleFile(e.target.files?.[0])}
                    data-testid="nf-file-input"
                  />
                </label>
                <div className="text-[11px] text-txt-secondary mt-2">PDF, XML, JPG, PNG ou WEBP (até 8 MB)</div>
              </>
            )}
          </div>

          <div className="flex gap-2 justify-end pt-2 border-t border-border">
            <Button variant="outline" onClick={onClose}>Cancelar</Button>
            <Button onClick={submit} loading={saving} disabled={!file} data-testid="nf-submit-btn">
              <Save className="w-4 h-4" /> {isReplace ? 'Substituir NF' : 'Anexar NF'}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}


      function CopyTrackingCode({ code }) {
        const [copied, setCopied] = useState(false);
      
        const handleCopy = async () => {
          try {
            await navigator.clipboard.writeText(code);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          } catch {
            // fallback para browsers mais antigos
            const el = document.createElement('textarea');
            el.value = code;
            document.body.appendChild(el);
            el.select();
            document.execCommand('copy');
            document.body.removeChild(el);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          }
        };
      
        return (
          <button
            onClick={handleCopy}
            title="Clique para copiar"
            className={`font-mono text-xs px-2 py-1 rounded border transition-all ${
              copied
                ? 'bg-emerald-50 border-emerald-300 text-emerald-700'
                : 'bg-bg-secondary border-border text-txt-primary hover:bg-brand-light hover:border-brand-main'
            }`}
          >
            {copied ? '✓ Copiado!' : code}
          </button>
        );
      }

function FixOrderModal({ order, onClose, onSaved }) {
  const initialCpfDigits = (order.customer_cpf_digits || (order.customer_cpf || '').replace(/\D/g, ''));
  const addr0 = order.shipping_address || {};
  const [cpf, setCpf] = useState(initialCpfDigits);
  const [propagate, setPropagate] = useState(true);
  const [zip, setZip] = useState(addr0.zip_code || '');
  const [street, setStreet] = useState(addr0.street || '');
  const [number, setNumber] = useState(addr0.number || '');
  const [complement, setComplement] = useState(addr0.complement || '');
  const [neighborhood, setNeighborhood] = useState(addr0.neighborhood || '');
  const [city, setCity] = useState(addr0.city || '');
  const [state, setState] = useState(addr0.state || '');
  const [saving, setSaving] = useState(false);

  const formatCpf = (raw) => {
    const d = (raw || '').replace(/\D/g, '').slice(0, 11);
    if (d.length <= 3) return d;
    if (d.length <= 6) return `${d.slice(0, 3)}.${d.slice(3)}`;
    if (d.length <= 9) return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6)}`;
    return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}`;
  };
  const formatZip = (raw) => {
    const d = (raw || '').replace(/\D/g, '').slice(0, 8);
    return d.length > 5 ? `${d.slice(0, 5)}-${d.slice(5)}` : d;
  };

  const save = async () => {
    const cpfDigits = (cpf || '').replace(/\D/g, '');
    const zipDigits = (zip || '').replace(/\D/g, '');
    const body = {};
    if (cpfDigits && cpfDigits !== initialCpfDigits) {
      if (cpfDigits.length !== 11) { toast.error('CPF precisa ter 11 dígitos'); return; }
      body.customer_cpf = cpfDigits;
      body.propagate_to_user = propagate;
    }
    const addrPatch = {};
    if (zipDigits) {
      if (zipDigits.length !== 8) { toast.error('CEP precisa ter 8 dígitos'); return; }
      addrPatch.zip_code = zipDigits;
    }
    [['street', street], ['number', number], ['complement', complement], ['neighborhood', neighborhood], ['city', city], ['state', state]]
      .forEach(([k, v]) => { if (v && v.trim()) addrPatch[k] = v.trim(); });
    if (Object.keys(addrPatch).length) body.shipping_address = addrPatch;
    if (!body.customer_cpf && !body.shipping_address) { toast.error('Nada a atualizar'); return; }
    setSaving(true);
    try {
      const updated = await api.put(`/api/admin/orders/${order.order_id}/fix-missing`, body);
      toast.success('Pedido atualizado');
      onSaved(updated);
    } catch (err) { toast.error(err.message || 'Erro'); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={onClose} data-testid="fix-order-modal">
      <div className="bg-white rounded-2xl max-w-xl w-full max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <div className="sticky top-0 bg-white border-b border-border p-5 flex items-center justify-between">
          <div>
            <h2 className="font-heading font-black text-lg flex items-center gap-2"><FileEdit className="w-5 h-5 text-rose-600" /> Completar dados do pedido</h2>
            <div className="text-xs text-txt-secondary">#{order.order_id.slice(-8).toUpperCase()} · {order.customer_name}</div>
          </div>
          <button onClick={onClose} data-testid="close-fix-modal"><X className="w-5 h-5" /></button>
        </div>
        <div className="p-5 space-y-5">
          <section className="space-y-2">
            <div className="font-bold text-sm flex items-center gap-2">CPF do cliente {isMissingCpf(order) && <span className="text-[10px] uppercase bg-rose-100 text-rose-700 px-1.5 py-0.5 rounded">faltando</span>}</div>
            <Input value={formatCpf(cpf)} onChange={(e) => setCpf(e.target.value)} placeholder="000.000.000-00" data-testid="fix-cpf-input" />
            <label className="flex items-center gap-2 text-xs text-txt-secondary cursor-pointer">
              <input type="checkbox" checked={propagate} onChange={(e) => setPropagate(e.target.checked)} data-testid="fix-propagate-user" />
              Salvar também no cadastro do cliente
            </label>
          </section>

          <section className="space-y-2">
            <div className="font-bold text-sm flex items-center gap-2">Endereço de entrega {isMissingCep(order) && <span className="text-[10px] uppercase bg-rose-100 text-rose-700 px-1.5 py-0.5 rounded">CEP faltando</span>}</div>
            <Input label="CEP*" value={formatZip(zip)} onChange={(e) => setZip(e.target.value)} placeholder="00000-000" maxLength={9} data-testid="fix-zip-input" />
            <div className="grid grid-cols-3 gap-2">
              <Input className="col-span-2" label="Rua" value={street} onChange={(e) => setStreet(e.target.value)} data-testid="fix-street-input" />
              <Input label="Número" value={number} onChange={(e) => setNumber(e.target.value)} data-testid="fix-number-input" />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <Input label="Complemento" value={complement} onChange={(e) => setComplement(e.target.value)} />
              <Input label="Bairro" value={neighborhood} onChange={(e) => setNeighborhood(e.target.value)} data-testid="fix-neighborhood-input" />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <Input className="col-span-2" label="Cidade" value={city} onChange={(e) => setCity(e.target.value)} data-testid="fix-city-input" />
              <Input label="UF" value={state} onChange={(e) => setState(e.target.value.toUpperCase().slice(0, 2))} maxLength={2} data-testid="fix-state-input" />
            </div>
          </section>

          <div className="flex justify-end gap-2 pt-3 border-t border-border">
            <Button variant="outline" onClick={onClose}>Cancelar</Button>
            <Button onClick={save} loading={saving} data-testid="save-fix-btn"><Save className="w-4 h-4" /> Salvar correções</Button>
          </div>
        </div>
      </div>
    </div>
  );
}


/* ============ OPERY SYNC SECTION ============ */
function OperySyncSection({ order, onRefresh }) {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [showLog, setShowLog] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const s = await api.get(`/api/admin/opery/order/${order.order_id}/nf-status`);
      setStatus(s);
    } catch (e) { /* silencioso */ }
    finally { setLoading(false); }
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [order.order_id]);

  const sync = async () => {
    setSyncing(true);
    try {
      const isForce = status?.dispatch?.status === 'success';
      const r = await api.post(`/api/admin/opery/dispatch/${order.order_id}${isForce ? '?force=true' : ''}`);
      if (r.status === 'success') toast.success('Sincronizado com Opery');
      else if (r.status === 'pending_config') toast.info('Enfileirado (URL da Opery não configurada)');
      else toast.error(`Falhou: ${r.error || 'erro desconhecido'}`);
      await load();
      onRefresh?.();
    } catch (e) { toast.error(e.message); }
    finally { setSyncing(false); }
  };

  if (loading) return <div className="border border-border rounded-lg p-3 flex items-center justify-center"><Loader2 className="w-4 h-4 animate-spin" /></div>;
  if (!status) return null;

  const disp = status.dispatch || {};
  const statusInfo = {
    success: { label: 'Sincronizado', color: 'bg-emerald-50 border-emerald-200 text-emerald-800', badge: 'bg-emerald-500' },
    failed: { label: 'Falhou', color: 'bg-rose-50 border-rose-200 text-rose-800', badge: 'bg-rose-500' },
    pending_config: { label: 'Aguardando config', color: 'bg-amber-50 border-amber-200 text-amber-800', badge: 'bg-amber-500' },
    never_dispatched: { label: 'Não sincronizado', color: 'bg-slate-50 border-slate-200 text-slate-700', badge: 'bg-slate-400' },
  }[disp.status] || { label: disp.status || '—', color: 'bg-slate-50 border-slate-200 text-slate-700', badge: 'bg-slate-400' };

  return (
    <div className={`rounded-lg border p-3 ${statusInfo.color}`} data-testid="opery-sync-section">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Store className="w-4 h-4" />
          <div>
            <div className="text-sm font-bold flex items-center gap-2">
              Sincronização Opery
              <span className={`inline-flex items-center gap-1 text-[10px] font-bold text-white px-1.5 py-0.5 rounded ${statusInfo.badge}`}>
                <span className="w-1 h-1 rounded-full bg-white" />
                {statusInfo.label}
              </span>
            </div>
            <div className="text-[11px] opacity-80">
              {disp.attempts ? `${disp.attempts} tentativa${disp.attempts > 1 ? 's' : ''} · ` : ''}
              {disp.updated_at ? formatDateTime(disp.updated_at) : 'Nunca disparado'}
            </div>
          </div>
        </div>
        <div className="flex gap-2 shrink-0">
          {disp.status && disp.status !== 'never_dispatched' && (
            <Button size="sm" variant="outline" onClick={() => setShowLog(true)} data-testid="opery-view-log">
              <FileText className="w-3.5 h-3.5" /> Log
            </Button>
          )}
          <Button size="sm" onClick={sync} disabled={syncing || order.payment_status !== 'paid'} data-testid="opery-sync-btn" title={order.payment_status !== 'paid' ? 'Só pedidos pagos podem ser sincronizados' : ''}>
            {syncing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
            {disp.status === 'success' ? 'Reenviar' : 'Sincronizar'}
          </Button>
        </div>
      </div>

      {/* NF info */}
      {(status.nf_number || status.has_xml) && (
        <div className="mt-3 pt-3 border-t border-current border-opacity-20">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="text-xs">
              {status.nf_number && <div><span className="font-bold">NF-e:</span> <span className="font-mono">{status.nf_number}</span></div>}
              {status.nf_chave && <div className="opacity-80"><span className="font-bold">Chave:</span> <span className="font-mono text-[10px]">{status.nf_chave}</span></div>}
              {status.nf_issued_at && <div className="opacity-80">Emitida em {formatDateTime(status.nf_issued_at)}</div>}
            </div>
            <div className="flex gap-2 flex-wrap">
              {status.pdf_available && (
                <a href={`/api/admin/opery/order/${order.order_id}/nf.pdf`} target="_blank" rel="noreferrer"
                   className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-white border border-current border-opacity-40 text-xs font-bold hover:bg-current hover:text-white transition"
                   data-testid="opery-nf-pdf">
                  <Download className="w-3.5 h-3.5" /> DANFE (PDF)
                </a>
              )}
              {status.has_xml && (
                <a href={`/api/admin/opery/order/${order.order_id}/nf.xml`}
                   className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-white border border-current border-opacity-40 text-xs font-bold hover:bg-current hover:text-white transition"
                   data-testid="opery-nf-xml">
                  <Download className="w-3.5 h-3.5" /> XML
                </a>
              )}
              {status.nf_pdf_url && !status.pdf_available && (
                <a href={status.nf_pdf_url} target="_blank" rel="noreferrer"
                   className="inline-flex items-center gap-1 h-8 px-3 rounded-lg bg-white border border-current border-opacity-40 text-xs font-bold hover:bg-current hover:text-white transition">
                  <Download className="w-3.5 h-3.5" /> NF (Opery)
                </a>
              )}
            </div>
          </div>
          {status.has_xml && !status.pdf_available && (
            <div className="mt-2 text-[11px] text-amber-800 bg-amber-100 border border-amber-200 rounded px-2 py-1 inline-flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" /> PDF indisponível — XML fora do padrão SEFAZ. Baixe o XML bruto para inspeção.
            </div>
          )}
        </div>
      )}

      {showLog && <OperyLogModal orderId={order.order_id} onClose={() => setShowLog(false)} />}
    </div>
  );
}

function OperyLogModal({ orderId, onClose }) {
  const [log, setLog] = useState(null);
  useEffect(() => {
    api.get(`/api/admin/opery/dispatch-log/${orderId}`).then(setLog).catch(() => setLog({ error: 'sem log' }));
  }, [orderId]);
  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-4" onClick={onClose} data-testid="opery-order-log-modal">
      <div className="bg-white rounded-2xl max-w-3xl w-full max-h-[90vh] overflow-auto" onClick={e => e.stopPropagation()}>
        <div className="p-4 border-b border-border flex items-center justify-between sticky top-0 bg-white z-10">
          <div>
            <h3 className="font-heading font-black text-lg">Log de sincronização com Opery</h3>
            <div className="text-xs text-txt-secondary font-mono">{orderId}</div>
          </div>
          <button onClick={onClose} className="text-txt-secondary hover:text-brand-main text-xl">✕</button>
        </div>
        <div className="p-4 space-y-3 text-sm">
          {!log ? <Loader2 className="w-6 h-6 animate-spin" /> : (
            <>
              <div><span className="font-bold">Status:</span> {log.status}</div>
              {log.attempts != null && <div><span className="font-bold">Tentativas:</span> {log.attempts}</div>}
              {log.updated_at && <div><span className="font-bold">Última atualização:</span> {formatDateTime(log.updated_at)}</div>}
              {log.error && <div className="bg-rose-50 border border-rose-200 rounded p-2 text-rose-800 text-xs"><b>Erro:</b> {log.error}</div>}
              {log.response_status != null && <div><span className="font-bold">HTTP:</span> {log.response_status}</div>}
              {log.payload && (
                <details open>
                  <summary className="cursor-pointer font-bold text-xs uppercase tracking-wider text-txt-secondary">Payload enviado</summary>
                  <pre className="bg-slate-900 text-slate-100 text-[11px] p-3 rounded mt-1 overflow-auto max-h-64 font-mono whitespace-pre-wrap break-all">{JSON.stringify(log.payload, null, 2)}</pre>
                </details>
              )}
              {(log.response_json || log.response_body) && (
                <details open>
                  <summary className="cursor-pointer font-bold text-xs uppercase tracking-wider text-txt-secondary">Resposta da Opery</summary>
                  <pre className="bg-slate-900 text-slate-100 text-[11px] p-3 rounded mt-1 overflow-auto max-h-64 font-mono whitespace-pre-wrap break-all">{log.response_json ? JSON.stringify(log.response_json, null, 2) : log.response_body}</pre>
                </details>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

