import React, { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api } from '../../lib/api';
import { useAuth } from '../../contexts/AuthContext';
import { useSiteSettings } from '../../hooks/useSiteSettings';
import { canSeeProductPoints, formatPointsLabel } from '../../lib/pointsVisibility';
import { formatCurrency, formatDateTime } from '../../lib/utils';
import { trackPurchase } from '../../lib/analytics';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  CheckCircle2,
  Package,
  MapPin,
  Loader2,
  Award,
  Truck,
  RefreshCw,
  ExternalLink,
  ShieldCheck,
  CreditCard,
  Sparkles,
} from 'lucide-react';
import { toast } from 'sonner';
import PayrollAcceptanceModal from '../../components/convenio/PayrollAcceptanceModal';

const STATUS_LABELS = {
  pending: { label: 'Aguardando pagamento', variant: 'warning' },
  paid: { label: 'Pago', variant: 'success' },
  separating: { label: 'Em separação', variant: 'warning' },
  shipped: { label: 'Enviado', variant: 'info' },
  available_for_pickup: { label: 'Disponível para retirada', variant: 'info' },
  delivered: { label: 'Entregue', variant: 'success' },
  cancelled: { label: 'Cancelado', variant: 'error' },
  written_off: { label: 'Baixado / Expirado', variant: 'error' },
};

export default function OrderDetails() {
  const { id } = useParams();
  const { user } = useAuth();
  const settings = useSiteSettings();
  const [order, setOrder] = useState(null);
  const [loading, setLoading] = useState(true);
  const [paying, setPaying] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [redirectingToPay, setRedirectingToPay] = useState(false);
  const [payCfg, setPayCfg] = useState({ environment: 'test', configured: false });
  const [showAcceptance, setShowAcceptance] = useState(false);

  const load = async () => {
    try {
      const [o, cfg] = await Promise.all([
        api.get(`/api/orders/${id}`),
        api.get('/api/payments/config'),
      ]);
      setOrder(o);
      setPayCfg(cfg);
    } catch (err) {
      toast.error('Pedido não encontrado');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [id]);

  useEffect(() => {
    if (order && (order.payment_status === 'paid' || order.order_status === 'paid')) {
      trackPurchase(order);
    }
  }, [order]);

  // Polling automático enquanto o pagamento não estiver confirmado
  useEffect(() => {
    if (!order || order.payment_status === 'paid' || order.order_status === 'paid') return;
    let attempts = 0;
    const maxAttempts = 60; // ~5 minutos (5s intervalo)
    const interval = setInterval(async () => {
      attempts += 1;
      if (attempts > maxAttempts) {
        clearInterval(interval);
        return;
      }
      try {
        const o = await api.get(`/api/orders/${id}`);
        if (o && (o.payment_status === 'paid' || o.order_status === 'paid')) {
          setOrder(o);
          toast.success('Pagamento confirmado com sucesso!');
          clearInterval(interval);
        }
      } catch (e) {
        // silencioso
      }
    }, 5000);
    return () => clearInterval(interval);
  }, [id, order?.payment_status, order?.order_status]);

  const syncPayment = async () => {
    setSyncing(true);
    try {
      const res = await api.post(`/api/orders/${id}/sync-payment`);
      if (res && res.paid) {
        toast.success('Pagamento confirmado com sucesso!');
        await load();
      } else {
        toast.info('Pagamento ainda não foi identificado pelo gateway. Aguarde alguns instantes e tente novamente.');
      }
    } catch (err) {
      toast.error('Erro ao verificar pagamento');
    } finally {
      setSyncing(false);
    }
  };

  const handlePayNow = async () => {
    setRedirectingToPay(true);
    try {
      const res = await api.post(`/api/payments/create/${order.order_id}`);
      if (res && res.payment_url) {
        setOrder((prev) => ({
          ...prev,
          payment_url: res.payment_url,
          payment_provider: res.provider || prev?.payment_provider,
          payment_id: res.payment_id || prev?.payment_id,
          payment_status: 'pending',
        }));
        window.location.href = res.payment_url;
      } else if (res && res.paid) {
        toast.success('Pedido pago com sucesso!');
        await load();
      } else if (order?.payment_url) {
        window.location.href = order.payment_url;
      } else {
        toast.info('Link de pagamento criado.');
        await load();
      }
    } catch (err) {
      if (order?.payment_url) {
        window.location.href = order.payment_url;
      } else {
        toast.error(err.message || 'Erro ao carregar checkout de pagamento');
      }
    } finally {
      setRedirectingToPay(false);
    }
  };

  const confirmMockPayment = async () => {
    setPaying(true);
    try {
      await api.post(`/api/payments/mock/confirm/${id}`);
      toast.success('Pagamento confirmado (modo desenvolvimento)');
      await load();
    } catch (err) {
      toast.error(err.message);
    } finally {
      setPaying(false);
    }
  };

  if (loading) return <div className="p-10 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>;
  if (!order) return <div className="p-10 text-center">Pedido não encontrado.</div>;

  const status = STATUS_LABELS[order.order_status] || STATUS_LABELS.pending;
  const isPaid = order.payment_status === 'paid' || order.order_status === 'paid';
  const isCancelled = order.order_status === 'cancelled' || order.order_status === 'written_off' || !!order.written_off;
  const isUnpaid = !isPaid && !isCancelled;
  const isRejected = order.payment_status === 'rejected';

  return (
    <div className="max-w-4xl mx-auto px-4 py-8" data-testid="order-details">
      <div className="bg-white rounded-xl border border-border p-6 md:p-8 text-center mb-6">
        <div className="w-16 h-16 mx-auto bg-emerald-100 rounded-full flex items-center justify-center mb-4">
          <CheckCircle2 className="w-8 h-8 text-emerald-600" />
        </div>
        <h1 className="font-heading font-black text-2xl md:text-3xl text-txt-primary">Pedido realizado!</h1>
        <p className="text-sm text-txt-secondary mt-2">
          Número do pedido: <span className="font-mono font-bold">#{order.order_id.slice(-8).toUpperCase()}</span>
        </p>
        <div className="mt-3 flex justify-center">
          <Badge variant={status.variant}>{status.label}</Badge>
        </div>

        {(() => {
          const pDays = Number(order.preparation_days ?? settings?.order_preparation_days ?? 0);
          const pBiz = order.preparation_business_days ?? settings?.order_preparation_business_days ?? true;
          if (!pDays || pDays <= 0 || isCancelled) return null;
          const lbl = `${pDays} ${pBiz ? (pDays === 1 ? 'dia útil' : 'dias úteis') : (pDays === 1 ? 'dia' : 'dias')}`;
          return (
            <div className="mt-4 inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-xs sm:text-sm text-amber-950" data-testid="order-preparation-notice">
              <span>📦</span>
              <span>
                <strong>Prazo de preparação e despacho do pedido:</strong> {lbl}.
              </span>
            </div>
          );
        })()}

        {order.invoice_number && (
          <div className="mt-6 bg-emerald-50 border border-emerald-200 rounded-lg p-4 flex items-center justify-between gap-3" data-testid="invoice-banner">
            <div className="text-left">
              <div className="text-xs text-emerald-700 font-semibold uppercase tracking-wider">Nota de faturamento</div>
              <div className="font-mono font-black text-lg text-emerald-900">{order.invoice_number}</div>
            </div>
            <Link to={`/pedido/${order.order_id}/nota`} target="_blank">
              <Button variant="outline" size="sm" data-testid="view-invoice-btn">Ver nota</Button>
            </Link>
          </div>
        )}

        {/* Card de Pagamento Pendente / Voltar ao Checkout */}
        {isUnpaid && (
          <div className="mt-6 bg-gradient-to-br from-amber-50 to-orange-50/60 border-2 border-amber-300 rounded-xl p-5 md:p-6 text-left shadow-sm space-y-4">
            <div className="flex items-start gap-3">
              <div className="p-2.5 bg-amber-500 text-white rounded-lg shrink-0 mt-0.5 shadow-sm">
                <CreditCard className="w-5 h-5" />
              </div>
              <div className="flex-1">
                <h2 className="text-base md:text-lg font-bold text-amber-950 flex items-center gap-2">
                  {isRejected ? 'Pagamento Não Aprovado' : 'Pagamento Pendente'}
                </h2>
                <p className="text-sm text-amber-900 mt-1 leading-relaxed">
                  {isRejected
                    ? 'A tentativa anterior de pagamento não foi aprovada pela operadora. Você pode tentar novamente com outro cartão de crédito ou via Pix clicando no botão abaixo:'
                    : 'Seu pedido foi registrado e está aguardando o pagamento. Caso tenha fechado a página de pagamento sem querer, clique no botão abaixo para concluir agora:'}
                </p>
              </div>
            </div>

            {/* Ações de Pagamento */}
            <div className="flex flex-wrap items-center gap-3 pt-1">
              <Button
                size="lg"
                onClick={handlePayNow}
                loading={redirectingToPay}
                className="bg-brand-main hover:bg-brand-main/90 text-white shadow-md font-bold text-sm md:text-base px-6 py-2.5 flex items-center gap-2"
                data-testid="pay-now-btn"
              >
                <ExternalLink className="w-4 h-4" />
                {isRejected
                  ? 'Tentar Pagar Novamente'
                  : order.payment_url
                  ? `Ir para o Pagamento (${order.payment_provider === 'ipag' ? 'iPag' : 'MercadoPago'})`
                  : 'Ir para o Pagamento'}
              </Button>

              {order.payment_url && (
                <a
                  href={order.payment_url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-xs text-brand-main underline hover:text-brand-main/80 font-medium py-2 px-1"
                >
                  Abrir checkout em nova aba
                </a>
              )}

              {order.boleto_url && (
                <a href={order.boleto_url} target="_blank" rel="noreferrer">
                  <Button size="lg" variant="outline" className="border-amber-400 text-amber-950 hover:bg-amber-100" data-testid="pay-boleto-btn">
                    Imprimir Boleto
                  </Button>
                </a>
              )}

              <Button
                size="lg"
                variant="outline"
                onClick={syncPayment}
                loading={syncing}
                className="border-amber-300 bg-white text-amber-900 hover:bg-amber-100"
                title="Verificar se o pagamento já foi recebido pelo gateway"
              >
                <RefreshCw className={`w-4 h-4 mr-2 ${syncing ? 'animate-spin' : ''}`} />
                Verificar se já paguei
              </Button>
            </div>

            {order.pix_qrcode && (
              <div className="mt-4 pt-4 border-t border-amber-200/80 bg-white/80 rounded-lg p-4 text-center space-y-2">
                <p className="text-sm text-amber-900 font-bold">Ou escaneie o QR Code PIX para pagar:</p>
                {order.pix_qrcode_url && (
                  <img
                    src={order.pix_qrcode_url}
                    alt="QR Code Pix"
                    className="w-44 h-44 mx-auto border rounded-lg bg-white p-2 shadow-sm"
                  />
                )}
                <div className="bg-white p-2.5 border rounded-lg font-mono text-xs break-all select-all text-gray-800 max-w-md mx-auto">
                  {order.pix_qrcode}
                </div>
                <p className="text-xs text-gray-500">Copie o código acima e cole no app do seu banco</p>
              </div>
            )}

            {(payCfg.provider === 'mock' || payCfg.environment === 'test' || payCfg.ipag_environment === 'sandbox' || order.payment_provider === 'mock') && (
              <div className="mt-3 pt-3 border-t border-amber-200">
                <p className="text-xs text-amber-700 mb-2"><strong>Sandbox / Mock:</strong> em modo de teste, você pode simular a confirmação do pagamento.</p>
                <Button onClick={confirmMockPayment} loading={paying} size="sm" variant="outline" data-testid="mock-pay-btn">
                  Simular pagamento (sandbox)
                </Button>
              </div>
            )}
          </div>
        )}
      </div>

      {(order.payment_method === 'payroll' || order.payroll_acceptance_audit) && (
        <div className="bg-indigo-50/70 border border-indigo-200 rounded-xl p-4 mb-6 flex items-center justify-between gap-3" data-testid="payroll-acceptance-banner">
          <div className="flex items-center gap-3">
            <div className="p-2.5 bg-indigo-600 text-white rounded-lg">
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <div className="text-sm font-bold text-indigo-950">Termo de Adesão e Desconto em Folha</div>
              <div className="text-xs text-indigo-700">Assinado eletronicamente em {order.payroll_acceptance_audit?.accepted_at_fmt || formatDateTime(order.created_at)}</div>
            </div>
          </div>
          <Button size="sm" variant="outline" className="border-indigo-300 text-indigo-700 hover:bg-indigo-100 shrink-0 font-semibold" onClick={() => setShowAcceptance(true)} data-testid="view-payroll-acceptance">
            Ver Comprovante de Aceite
          </Button>
        </div>
      )}

      {/* Módulo de Rastreamento de Entrega Estilizado (Visual da Imagem de Referência) */}
      <OrderTrackingSection
        orderId={order.order_id}
        trackingCode={order.tracking_code}
        orderStatus={order.order_status}
      />

      <div className="bg-white rounded-xl border border-border p-6 mb-6">
        <h2 className="font-heading font-black text-lg mb-4 flex items-center gap-2"><Package className="w-5 h-5 text-brand-main" /> Itens</h2>
        <div className="space-y-3">
          {order.items.map((it, i) => (
            <div key={i} className="flex gap-3 items-center">
              <img src={it.image || 'https://images.unsplash.com/photo-1587854692152-cbe660dbde88?w=100'} alt="" className="w-14 h-14 rounded-lg object-cover bg-bg-secondary" />
              <div className="flex-1">
                <div className="text-sm font-semibold">{it.name}</div>
                {it.variation_label && (
                  <span className="inline-block px-2 py-0.5 rounded text-[11px] font-bold bg-indigo-50 text-indigo-800 border border-indigo-200 mt-0.5">
                    {it.variation_label}
                  </span>
                )}
                <div className="text-xs text-txt-secondary mt-0.5">{it.quantity}x {formatCurrency(it.price)}</div>
                {it.is_kit && (
                  <span className="inline-block px-1.5 py-0.5 rounded text-[10px] font-bold bg-orange-100 text-orange-900 border border-orange-200 mt-1">
                    Kit com {it.kit_items?.length || 0} itens
                  </span>
                )}
                {it.is_kit && Array.isArray(it.kit_items) && it.kit_items.length > 0 && (
                  <div className="mt-2 pl-2.5 border-l-2 border-orange-300 text-xs text-txt-secondary space-y-0.5">
                    <div className="font-semibold text-txt-primary text-[11px]">Itens inclusos no kit:</div>
                    {it.kit_items.map((kItem, ki) => (
                      <div key={ki} className="text-[11px]">
                        • {kItem.quantity * it.quantity}x {kItem.name} {kItem.sku ? `(SKU: ${kItem.sku})` : ''}
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div className="font-bold">{formatCurrency(it.total)}</div>
            </div>
          ))}
        </div>
        <div className="mt-4 pt-4 border-t border-border space-y-1.5 text-sm">
          <div className="flex justify-between"><span className="text-txt-secondary">Subtotal</span><span>{formatCurrency(order.subtotal)}</span></div>
          <div className="flex justify-between"><span className="text-txt-secondary">Frete</span><span>{formatCurrency(order.shipping_cost)}</span></div>
          {order.discount_amount > 0 && (
            <div className="flex justify-between text-emerald-600">
              <span>
                {order.coupon_code
                  ? `Cupom (${order.coupon_code})`
                  : order.discount_rules_applied?.length
                  ? `Desconto (${order.discount_rules_applied.map(r => r.badge_text || r.name).join(', ')})`
                  : 'Desconto'}
              </span>
              <span className="font-semibold">−{formatCurrency(order.discount_amount)}</span>
            </div>
          )}
          {order.cashback_discount > 0 && (
            <div className="flex justify-between text-amber-700" data-testid="order-cashback-discount">
              <span className="flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-amber-600" />
                Desconto Cashback por Indicação
              </span>
              <span className="font-semibold">−{formatCurrency(order.cashback_discount)}</span>
            </div>
          )}
          {order.voucher_used > 0 && (
            <div className="flex justify-between text-emerald-600">
              <span>Voucher</span>
              <span className="font-semibold">−{formatCurrency(order.voucher_used)}</span>
            </div>
          )}
          <div className="flex justify-between items-baseline pt-2 border-t border-border">
            <span className="font-bold">Total</span>
            <span className="font-heading font-black text-2xl text-brand-main">{formatCurrency(order.total)}</span>
          </div>
          {(() => {
            if (!canSeeProductPoints(user, settings)) return null;
            const totalPts = (order.items || []).reduce(
              (s, i) => s + (Number(i.points_value || 0) * Number(i.quantity || 0)),
              0
            );
            if (totalPts <= 0) return null;
            return (
              <div className="flex justify-between items-center bg-amber-50 border border-amber-200 rounded-lg px-3 py-2 mt-2" data-testid="order-points-total">
                <span className="text-amber-800 font-semibold inline-flex items-center gap-1.5 text-xs">
                  <Award className="w-4 h-4" /> Pontos ganhos
                </span>
                <span className="text-amber-800 font-bold text-sm">
                  {formatPointsLabel(totalPts, settings?.points_visibility_label || 'pontos')}
                </span>
              </div>
            );
          })()}
        </div>
      </div>

      <div className="bg-white rounded-xl border border-border p-6 mb-6">
        <h2 className="font-heading font-black text-lg mb-3 flex items-center gap-2"><MapPin className="w-5 h-5 text-brand-main" /> Entrega</h2>
        <div className="text-sm text-txt-secondary">
          {order.shipping_address?.street}, {order.shipping_address?.number}
          {order.shipping_address?.complement ? ` - ${order.shipping_address.complement}` : ''}
          <br />
          {order.shipping_address?.neighborhood} · {order.shipping_address?.city}/{order.shipping_address?.state}
          <br />
          CEP {order.shipping_address?.zip_code}
        </div>
      </div>

      <div className="text-center text-xs text-txt-secondary mb-6">
        Realizado em {formatDateTime(order.created_at)}
      </div>

      <div className="flex gap-3 justify-center">
        <Link to="/meus-pedidos"><Button variant="outline" data-testid="view-orders-btn">Meus pedidos</Button></Link>
        <Link to="/"><Button data-testid="continue-shopping-btn">Continuar comprando</Button></Link>
      </div>

      {showAcceptance && (
        <PayrollAcceptanceModal
          order={order}
          auditData={order.payroll_acceptance_audit}
          onClose={() => setShowAcceptance(false)}
        />
      )}
    </div>
  );
}


function OrderTrackingSection({ orderId, trackingCode, orderStatus }) {
  const [tracking, setTracking] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const fetchTracking = async (isManual = false) => {
    if (isManual) setRefreshing(true);
    else setLoading(true);
    try {
      const res = await api.get(`/api/orders/${orderId}/tracking`);
      setTracking(res);
      if (isManual) toast.success('Rastreamento atualizado!');
    } catch (err) {
      if (isManual) toast.error('Falha ao consultar rastreamento');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    if (orderId) {
      fetchTracking();
    }
    /* eslint-disable-next-line react-hooks/exhaustive-deps */
  }, [orderId]);

  if (!trackingCode && (!tracking || !tracking.has_tracking)) {
    return null;
  }

  const events = tracking?.events || [];
  const correiosUrl = tracking?.correios_url || `https://rastreamento.correios.com.br/app/index.php?codigo=${trackingCode}`;

  return (
    <div className="bg-[#F1F5F9] rounded-3xl p-6 md:p-8 mb-6 border border-slate-200 shadow-sm" data-testid="order-tracking-section">
      {/* Header */}
      <div className="flex items-center justify-between gap-4 mb-6">
        <div className="flex items-center gap-3">
          <div className="p-3 bg-[#008069]/10 text-[#008069] rounded-2xl">
            <Truck className="w-6 h-6" />
          </div>
          <div>
            <h2 className="font-heading font-black text-xl text-slate-900">Rastreamento de Entrega</h2>
            <p className="text-xs text-slate-500 font-medium">Pedido #{orderId.slice(-8).toUpperCase()}</p>
          </div>
        </div>
      </div>

      {/* Top Box Código & Ações */}
      <div className="bg-white rounded-2xl border border-slate-200/80 p-5 mb-6 shadow-sm flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <span className="text-[11px] font-black tracking-wider uppercase text-slate-400">CÓDIGO DE RASTREIO</span>
            <span className="bg-emerald-100 text-emerald-800 text-[11px] font-extrabold px-3 py-0.5 rounded-full inline-flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span> NOVIDADE!
            </span>
          </div>
          <div className="font-mono font-black text-xl text-slate-900 tracking-wide">
            {trackingCode || tracking?.tracking_code || '—'}
          </div>
          <div className="text-xs text-slate-500 font-medium mt-0.5">
            Transportador: <b className="text-slate-700">{tracking?.carrier || 'Correios'}</b>
          </div>
        </div>

        <div className="flex items-center gap-2 w-full md:w-auto">
          <button
            onClick={() => fetchTracking(true)}
            disabled={refreshing}
            className="flex-1 md:flex-none bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 font-bold px-4 py-2.5 rounded-xl text-xs flex items-center justify-center gap-1.5 transition shadow-sm"
            data-testid="refresh-tracking-btn"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} /> Atualizar
          </button>
          <a
            href={correiosUrl}
            target="_blank"
            rel="noreferrer"
            className="flex-1 md:flex-none bg-[#008069] hover:bg-[#006e5a] text-white font-bold px-4 py-2.5 rounded-xl text-xs flex items-center justify-center gap-1.5 transition shadow-md"
            data-testid="correios-site-btn"
          >
            Site Correios <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>
      </div>

      {/* Histórico de Movimentação */}
      <div>
        <h3 className="font-heading font-black text-xs text-slate-700 tracking-wider uppercase mb-6">
          HISTÓRICO DE MOVIMENTAÇÃO
        </h3>

        {loading ? (
          <div className="p-8 text-center text-xs text-slate-500">
            <Loader2 className="w-5 h-5 animate-spin inline text-[#008069] mr-2" />
            Buscando movimentações em tempo real...
          </div>
        ) : events.length === 0 ? (
          <div className="p-4 bg-white rounded-xl text-xs text-slate-500 text-center border">
            Nenhuma movimentação registrada ainda.
          </div>
        ) : (
          <div className="relative pl-8 space-y-6 before:absolute before:left-3.5 before:top-3 before:bottom-3 before:w-0.5 before:bg-emerald-400">
            {events.map((ev, idx) => (
              <div key={idx} className="relative">
                {/* Node Icon Check */}
                <div className="absolute -left-8 top-0 w-7 h-7 bg-[#008069] text-white rounded-full flex items-center justify-center font-bold text-xs shadow-sm">
                  ✓
                </div>

                <div className="bg-white/90 p-4 rounded-2xl border border-slate-200/80 shadow-xs">
                  <div className="flex justify-between items-start flex-wrap gap-2">
                    <span className="font-heading font-bold text-sm text-slate-900">{ev.status}</span>
                    <span className="text-xs text-slate-400 font-semibold">
                      {ev.date} {ev.time ? `às ${ev.time}` : ''}
                    </span>
                  </div>
                  {ev.location && (
                    <div className="text-xs font-bold text-[#008069] mt-0.5">{ev.location}</div>
                  )}
                  {ev.description && (
                    <div className="text-xs text-slate-500 mt-1 leading-relaxed">{ev.description}</div>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
