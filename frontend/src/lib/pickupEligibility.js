/**
 * Avalia se um CEP informado é elegível para "Retirada no Local"
 * com base na configuração pública de pickup (`settings.pickup`).
 * Espelha exatamente a regra do backend (`correios_service.is_cep_eligible_for_pickup`).
 */
export function normalizeCepDigits(cep) {
  return String(cep || '').replace(/\D/g, '');
}

export function isCepEligibleForPickup(cep, pickupCfg) {
  if (!pickupCfg || !pickupCfg.enabled) {
    return false;
  }
  // Se o admin desativou a restrição por CEP, libera para qualquer cliente
  if (pickupCfg.restrict_by_cep === false) {
    return true;
  }

  const cepDigits = normalizeCepDigits(cep);
  if (cepDigits.length !== 8) {
    return false;
  }
  const cepInt = parseInt(cepDigits, 10);

  let rawRules = String(pickupCfg.allowed_cep_ranges || '').trim();
  if (!rawRules) {
    const originDigits = normalizeCepDigits(pickupCfg.origin_cep || '87033370');
    if (originDigits.length >= 3) {
      rawRules = originDigits.slice(0, 3);
    } else {
      return true;
    }
  }

  const tokens = rawRules.split(/[,;\n]+/).map((t) => t.trim()).filter(Boolean);
  for (const token of tokens) {
    // 1) Faixa completa: "87000-000 a 87199-999" | "87000-000 - 87199-999" | "87000000-87199999"
    const m = token.match(/(\d{5}-?\d{3})\s*(?:a|ate|até|to|-|–)\s*(\d{5}-?\d{3})/i);
    if (m) {
      const startD = normalizeCepDigits(m[1]);
      const endD = normalizeCepDigits(m[2]);
      if (startD.length === 8 && endD.length === 8) {
        const lo = Math.min(parseInt(startD, 10), parseInt(endD, 10));
        const hi = Math.max(parseInt(startD, 10), parseInt(endD, 10));
        if (cepInt >= lo && cepInt <= hi) {
          return true;
        }
      }
      continue;
    }

    // 2) Prefixo (2 a 8 dígitos, ex: "870", "871", "87013")
    const pref = normalizeCepDigits(token);
    if (pref.length >= 2 && pref.length <= 8 && cepDigits.startsWith(pref)) {
      return true;
    }
  }

  return false;
}
