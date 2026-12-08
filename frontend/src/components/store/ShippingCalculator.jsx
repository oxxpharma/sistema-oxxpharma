import React, { useState, useEffect } from 'react';
import { api } from '../../lib/api';
import { formatCurrency } from '../../lib/utils';
import { MapPin, Loader2, Truck, CheckCircle2, X } from 'lucide-react';
import { toast } from 'sonner';

const STORAGE_KEY = 'oxx_selected_shipping_v1';
const SHIPPING_TTL_MS = 24 * 60 * 60 * 1000; // 24 horas

export function formatCepMask(v) {
  return String(v || '').replace(/\D/g, '').slice(0, 8).replace(/(\d{5})(\d)/, '$1-$2');
}

export function clearCheckoutLocalState() {
  try {
    localStorage.removeItem(STORAGE_KEY);
    localStorage.removeItem('oxx_coupon_v1');
    localStorage.removeItem('oxx_pickup_v1');
  } catch { /* noop */ }
}

export function loadSelectedShipping(expectedUserId = null) {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const data = JSON.parse(raw);
    if (!data || typeof data !== 'object') {
      localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    // Descarta entradas legadas sem timestamp ou expiradas (> 24h)
    if (!data.saved_at || (Date.now() - Number(data.saved_at)) > SHIPPING_TTL_MS) {
      localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    // Descarta se pertence a outro usuário
    if (expectedUserId && data.user_id && data.user_id !== expectedUserId) {
      localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return data;
  } catch {
    return null;
  }
}

export function saveSelectedShipping(data, userId = null) {
  try {
    if (data) {
      const payload = {
        ...data,
        user_id: userId ?? data.user_id ?? null,
        saved_at: Date.now(),
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  } catch { /* noop */ }
}

/**
 * Calculadora de frete reutilizável.
 * - Busca opções via /api/shipping/calculate
 * - Persiste a opção escolhida no localStorage vinculada ao usuário e com validade de 24h
 * - Aceita `initialCep` e `readOnlyCep` (para uso no checkout quando o CEP vem do endereço)
 */
export default function ShippingCalculator({
  items,
  subtotal = 0,
  initialCep = '',
  readOnlyCep = false,
  onSelect,
  onCepChange,
  onCalculated,
  autoCalculate = false,
  userId = null,
}) {
  const [cep, setCep] = useState(() => formatCepMask(initialCep || ''));
  const [options, setOptions] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState(() => loadSelectedShipping(userId));
  const [lastCep, setLastCep] = useState('');

  useEffect(() => {
    const masked = formatCepMask(initialCep || '');
    setCep(masked);
  }, [initialCep]);

  const calculate = async (cepTarget) => {
    const target = (cepTarget || cep || '').replace(/\D/g, '');
    if (!target || target.length !== 8) { toast.error('Digite um CEP válido'); return; }
    setLoading(true);
    setError(null);
    try {
      const body = {
        cep_destination: target,
        items: (items || []).map(i => ({ product_id: i.product_id, quantity: i.quantity })),
        subtotal,
      };
      const r = await api.post('/api/shipping/calculate', body);
      const opts = r.options || [];
      if (r.error) setError(r.error);
      if (!opts.length && !r.error) setError('Nenhuma opção disponível para este CEP.');
      // Normaliza shape (pode vir do Correios OU do Melhor Envio)
      const normalized = opts.map((o, idx) => ({
        id: o.service_id || o.code || `opt_${idx}`,
        name: o.service_name || o.name || o.label || 'Serviço',
        carrier: o.company_name || o.carrier || (o.provider === 'melhorenvio' ? '' : 'Correios'),
        price: Number(o.price || 0),
        original_price: Number(o.original_price || o.price || 0),
        free_shipping: !!o.free_shipping,
        free_shipping_label: o.free_shipping_label,
        flat_shipping: !!o.flat_shipping,
        flat_shipping_label: o.flat_shipping_label,
        delivery_days: o.delivery_days ?? o.deadline_days ?? o.delivery_time ?? o.prazo ?? null,
        logo: o.company_picture || null,
        provider: o.provider || null,
      }));
      setOptions(normalized);
      setLastCep(target);
      onCepChange && onCepChange(target);
      onCalculated && onCalculated({
        cep: target,
        options: normalized,
        pickupEligible: typeof r.pickup_eligible === 'boolean' ? r.pickup_eligible : undefined,
        pickupReason: r.pickup_reason || '',
      });
      // Revalida seleção antiga com os valores atualizados ou auto-seleciona a primeira opção disponível
      const matchedPrev = selected ? normalized.find(o => o.id === selected.id) : null;
      const nextSel = matchedPrev || (normalized.length ? normalized[0] : null);
      if (nextSel) {
        setSelected(nextSel);
        saveSelectedShipping({ ...nextSel, cep: target }, userId);
        onSelect && onSelect({ ...nextSel, cep: target });
      } else {
        setSelected(null);
        saveSelectedShipping(null);
        onSelect && onSelect(null);
      }
    } catch (e) {
      setError(e?.message || 'Erro ao calcular frete');
    } finally { setLoading(false); }
  };

  useEffect(() => {
    if (autoCalculate && initialCep && initialCep.replace(/\D/g, '').length === 8) {
      calculate(initialCep);
    }
    // eslint-disable-next-line
  }, [initialCep, autoCalculate]);

  const pick = (opt) => {
    setSelected(opt);
    const payload = { ...opt, cep: lastCep || cep.replace(/\D/g, '') };
    saveSelectedShipping(payload, userId);
    onSelect && onSelect(payload);
  };

  const clearCep = () => {
    setCep('');
    setOptions([]);
    setSelected(null);
    setLastCep('');
    setError(null);
    saveSelectedShipping(null);
    onCepChange && onCepChange('');
    onSelect && onSelect(null);
  };

  return (
    <div className="space-y-3" data-testid="shipping-calculator">
      {!readOnlyCep && (
        <div>
          <label htmlFor="shipping-cep-calc" className="text-xs font-bold uppercase tracking-wider text-txt-secondary block mb-1.5 flex items-center gap-1.5"><MapPin className="w-3 h-3" /> Calcular frete</label>
          <div className="flex gap-2">
            <div className="relative flex-1">
              <input
                id="shipping-cep-calc"
                name="shipping_cep_calc"
                type="text"
                inputMode="numeric"
                autoComplete="off"
                autoCorrect="off"
                spellCheck={false}
                maxLength={9}
                value={cep}
                onChange={(e) => {
                  const formatted = formatCepMask(e.target.value);
                  setCep(formatted);
                  onCepChange && onCepChange(formatted.replace(/\D/g, ''));
                }}
                onKeyDown={(e) => e.key === 'Enter' && calculate()}
                placeholder="00000-000"
                className="w-full px-3 pr-8 py-2 border border-border rounded-lg text-sm font-mono focus:outline-none focus:border-brand-main"
                data-testid="shipping-cep-input"
              />
              {cep && (
                <button
                  type="button"
                  onClick={clearCep}
                  title="Limpar CEP"
                  aria-label="Limpar CEP"
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-txt-secondary hover:text-txt-primary p-0.5 rounded"
                  data-testid="shipping-cep-clear"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={() => calculate()}
              disabled={loading}
              className="px-4 py-2 bg-brand-main text-white font-semibold text-sm rounded-lg hover:bg-brand-hover disabled:opacity-50"
              data-testid="shipping-calc-btn"
            >
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : 'Calcular'}
            </button>
          </div>
          <a href="https://buscacepinter.correios.com.br/app/endereco/index.php" target="_blank" rel="noreferrer" className="text-[11px] text-brand-main mt-1 inline-block">Não sei meu CEP</a>
        </div>
      )}

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-800 text-xs p-2 rounded">{error}</div>
      )}

      {options.length > 0 && (
        <div className="space-y-2">
          {options.map(opt => {
            const isSel = selected?.id === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => pick(opt)}
                className={`w-full text-left p-3 rounded-lg border-2 transition flex items-center gap-3 ${isSel ? 'border-brand-main bg-brand-light' : 'border-border hover:border-brand-main/40'}`}
                data-testid={`shipping-opt-${opt.id}`}
              >
                {opt.logo ? (
                  <img src={opt.logo} alt={opt.carrier} className="w-8 h-8 object-contain" />
                ) : (
                  <Truck className="w-6 h-6 text-brand-main" />
                )}
                <div className="flex-1 min-w-0">
                  <div className="font-semibold text-sm text-txt-primary">
                    {opt.carrier && <span className="text-txt-secondary">{opt.carrier} · </span>}
                    {opt.name}
                  </div>
                  {opt.delivery_days != null && (
                    <div className="text-[11px] text-txt-secondary">Entrega em até {opt.delivery_days} dia{opt.delivery_days === 1 ? '' : 's'} úteis</div>
                  )}
                </div>
                <div className="text-right">
                  {opt.free_shipping ? (
                    <>
                      <div className="text-xs text-txt-secondary line-through">{formatCurrency(opt.original_price)}</div>
                      <div className="font-heading font-black text-emerald-600">{opt.free_shipping_label || 'Grátis'}</div>
                    </>
                  ) : opt.flat_shipping ? (
                    <>
                      {opt.original_price > opt.price && (
                        <div className="text-xs text-txt-secondary line-through">{formatCurrency(opt.original_price)}</div>
                      )}
                      <div className="font-heading font-black text-emerald-700">{formatCurrency(opt.price)}</div>
                      <div className="text-[10px] font-bold text-emerald-600">{opt.flat_shipping_label || 'Promoção'}</div>
                    </>
                  ) : (
                    <div className="font-heading font-black text-txt-primary">{formatCurrency(opt.price)}</div>
                  )}
                </div>
                {isSel && <CheckCircle2 className="w-5 h-5 text-brand-main" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
