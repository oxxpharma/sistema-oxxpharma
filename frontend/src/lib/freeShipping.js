/**
 * Iter 42h: helper de avaliacao de frete gratis no frontend.
 * Espelha o backend (_evaluate_free_shipping em server.py).
 *
 * Suporta os 2 schemas:
 *   - NOVO: settings.free_shipping_rules = [ {rule}, ... ]
 *   - LEGADO: free_shipping_mode + min_subtotal + audiences
 *
 * Quando rules existe e nao-vazio, prevalece sobre legado.
 *
 * Retorna: { applies: bool, threshold: number, remaining: number, matchedRule: string|null }
 */
export function evaluateFreeShipping(settings, user, subtotal) {
  if (!settings) return { applies: false };
  if (settings.free_shipping_enabled === false) {
    return { applies: false };
  }
  const sub = Number(subtotal || 0);
  const rules = settings.free_shipping_rules || [];

  if (rules.length > 0) {
    for (const r of rules) {
      if (matchesRule(user, r, sub)) {
        return { applies: true, matchedRule: r.name || 'regra' };
      }
    }
    // Nenhuma casou: pegar a regra com menor min_subtotal para mostrar barra de progresso
    const thresholds = rules
      .map(r => Number(r.min_subtotal || 0))
      .filter(t => t > 0);
    if (thresholds.length > 0) {
      const minT = Math.min(...thresholds);
      return { applies: false, threshold: minT, remaining: Math.max(0, minT - sub) };
    }
    return { applies: false };
  }

  // Schema legado
  const mode = (settings.free_shipping_mode || 'off').toLowerCase();
  const fsMin = Number(settings.free_shipping_min_subtotal || 0);
  const audiences = settings.free_shipping_audiences || [];

  if (mode === 'all') return { applies: true, matchedRule: 'all' };
  if (mode === 'above' && fsMin > 0 && sub >= fsMin) {
    return { applies: true, matchedRule: 'above' };
  }
  if (mode === 'audiences') {
    const userMatches = userMatchesAudiences(user, audiences);
    if (userMatches && (fsMin <= 0 || sub >= fsMin)) {
      return { applies: true, matchedRule: 'audiences' };
    }
  }
  if (mode === 'above' && fsMin > 0) {
    return { applies: false, threshold: fsMin, remaining: Math.max(0, fsMin - sub) };
  }
  return { applies: false };
}

function matchesRule(user, rule, subtotal) {
  const accountTypes = rule.account_types || [];
  const categories = rule.categories || [];
  const minSub = Number(rule.min_subtotal || 0);

  if (minSub > 0 && subtotal < minSub) return false;

  // Sem criterios de publico = match universal
  if (accountTypes.length === 0 && categories.length === 0) return true;

  if (!user) return false;
  const ntype = user.network_type || 'customer';
  if (accountTypes.includes(ntype)) return true;
  if (categories.length > 0) {
    const ucats = user.category_ids || [];
    for (const c of categories) {
      if (ucats.includes(c)) return true;
    }
  }
  return false;
}

function userMatchesAudiences(user, audiences) {
  if (!audiences || audiences.length === 0 || !user) return false;
  const ntype = user.network_type || 'customer';
  if (audiences.includes(ntype)) return true;
  const ucats = user.category_ids || [];
  for (const tok of audiences) {
    if (typeof tok === 'string' && tok.startsWith('cat:') && ucats.includes(tok.slice(4))) {
      return true;
    }
  }
  return false;
}

/**
 * Avalia promoção de frete fixo (ex: R$ 15,00 para compras até X valor em determinado período).
 * Retorna: { applies: bool, price: number, label: string, maxSubtotal: number, startDate: string, endDate: string }
 */
export function evaluateFlatShippingPromo(settings, subtotal) {
  if (!settings || !settings.flat_shipping_enabled) {
    return { applies: false, price: 0, label: '' };
  }
  const sub = Number(subtotal || 0);
  if (sub <= 0) return { applies: false, price: 0, label: '' };

  const price = Number(settings.flat_shipping_price ?? 0);
  if (Number.isNaN(price) || price < 0) return { applies: false, price: 0, label: '' };

  const minSub = Number(settings.flat_shipping_min_subtotal || 0);
  const maxSub = Number(settings.flat_shipping_max_subtotal || 0);
  if (minSub > 0 && sub < minSub) return { applies: false, price: 0, label: '' };
  if (maxSub > 0 && sub > maxSub) return { applies: false, price: 0, label: '' };

  // Data atual no fuso America/Sao_Paulo (YYYY-MM-DD)
  let todayBr = '';
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'America/Sao_Paulo',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(new Date());
    const y = parts.find(p => p.type === 'year')?.value;
    const m = parts.find(p => p.type === 'month')?.value;
    const d = parts.find(p => p.type === 'day')?.value;
    todayBr = `${y}-${m}-${d}`;
  } catch {
    todayBr = new Date().toISOString().slice(0, 10);
  }

  const startDate = String(settings.flat_shipping_start_date || '').trim().slice(0, 10);
  const endDate = String(settings.flat_shipping_end_date || '').trim().slice(0, 10);
  if (startDate && todayBr < startDate) return { applies: false, price: 0, label: '' };
  if (endDate && todayBr > endDate) return { applies: false, price: 0, label: '' };

  return {
    applies: true,
    price,
    label: (settings.flat_shipping_label || 'Frete fixo promocional').trim(),
    maxSubtotal: maxSub,
    startDate,
    endDate,
  };
}
