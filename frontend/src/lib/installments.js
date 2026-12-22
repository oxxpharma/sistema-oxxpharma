/**
 * Calcula a exibição de parcelamento nos cards e página do produto
 * com base nas configurações globais de `site_settings`.
 */
export function computeInstallmentDisplay(price, settings) {
  const numPrice = Number(price || 0);
  const enabled = settings?.installments_display_enabled !== false;
  const maxCount = Math.max(1, Math.min(12, parseInt(settings?.installments_max_count ?? 6, 10) || 6));
  const interestFree = settings?.installments_interest_free !== false;
  const minValue = Math.max(0, Number(settings?.installments_min_value || 0));
  const cashLabel = (settings?.installments_cash_label || 'à vista').trim();

  if (!enabled || numPrice <= 0 || maxCount <= 1) {
    return {
      showInstallments: false,
      count: 1,
      installmentValue: numPrice,
      interestFree,
      cashPrice: numPrice,
      cashLabel,
    };
  }

  let count = maxCount;
  if (minValue > 0) {
    count = Math.max(1, Math.min(maxCount, Math.floor(numPrice / minValue)));
  }

  if (count <= 1) {
    return {
      showInstallments: false,
      count: 1,
      installmentValue: numPrice,
      interestFree,
      cashPrice: numPrice,
      cashLabel,
    };
  }

  const installmentValue = Math.round((numPrice / count) * 100) / 100;

  return {
    showInstallments: true,
    count,
    installmentValue,
    interestFree,
    cashPrice: numPrice,
    cashLabel,
  };
}
