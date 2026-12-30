/**
 * Camada central de mensuração (GA4, GTM e Meta Pixel) — OxxPharma
 *
 * Princípios LGPD & Saúde:
 * - Nunca envia CPF, e-mail, telefone, endereço, CEP ou dados clínicos para tags externas.
 * - Só injeta os scripts quando `analytics_enabled` está ativo nas configurações da loja.
 * - Deduplica o evento `purchase` por `order_id` no `sessionStorage` para evitar
 *   contagem duplicada caso o cliente recarregue a página de confirmação.
 */

const loadedScripts = {
  ga4: null,
  gtm: null,
  pixel: null,
};

function sanitizeItems(items) {
  if (!Array.isArray(items)) return [];
  return items
    .filter(Boolean)
    .map((it, idx) => ({
      item_id: String(it.sku || it.variation_sku || it.product_id || idx),
      item_name: String(it.name || 'Produto').slice(0, 120),
      price: Math.round(Number(it.price || 0) * 100) / 100,
      quantity: Math.max(1, parseInt(it.quantity || 1, 10) || 1),
      ...(it.variation_label ? { item_variant: String(it.variation_label).slice(0, 80) } : {}),
    }));
}

export function initAnalytics(settings) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (!settings?.analytics_enabled) return;

  const ga4Id = (settings.ga4_measurement_id || '').trim();
  const gtmId = (settings.gtm_container_id || '').trim();
  const pixelId = (settings.meta_pixel_id || '').trim();

  // 1. Google Tag Manager (GTM)
  if (gtmId && /^GTM-[A-Z0-9]+$/i.test(gtmId) && loadedScripts.gtm !== gtmId) {
    loadedScripts.gtm = gtmId;
    window.dataLayer = window.dataLayer || [];
    window.dataLayer.push({ 'gtm.start': new Date().getTime(), event: 'gtm.js' });
    const s = document.createElement('script');
    s.async = true;
    s.src = `https://www.googletagmanager.com/gtm.js?id=${encodeURIComponent(gtmId)}`;
    document.head.appendChild(s);
  }

  // 2. Google Analytics 4 (gtag.js)
  if (ga4Id && /^G-[A-Z0-9]+$/i.test(ga4Id) && loadedScripts.ga4 !== ga4Id) {
    loadedScripts.ga4 = ga4Id;
    window.dataLayer = window.dataLayer || [];
    if (!window.gtag) {
      window.gtag = function gtag() { window.dataLayer.push(arguments); };
    }
    window.gtag('js', new Date());
    window.gtag('config', ga4Id, { send_page_view: false, anonymize_ip: true });
    const s = document.createElement('script');
    s.async = true;
    s.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(ga4Id)}`;
    document.head.appendChild(s);
  }

  // 3. Meta Pixel (Facebook/Instagram)
  if (pixelId && /^\d{6,20}$/.test(pixelId) && loadedScripts.pixel !== pixelId) {
    loadedScripts.pixel = pixelId;
    if (!window.fbq) {
      const n = (window.fbq = function () {
        n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments);
      });
      if (!window._fbq) window._fbq = n;
      n.push = n;
      n.loaded = true;
      n.version = '2.0';
      n.queue = [];
      const s = document.createElement('script');
      s.async = true;
      s.src = 'https://connect.facebook.net/en_US/fbevents.js';
      document.head.appendChild(s);
    }
    window.fbq('init', pixelId);
    window.fbq('track', 'PageView');
  }
}

function isStorePublicRoute() {
  if (typeof window === 'undefined') return false;
  return !window.location.pathname.startsWith('/backoffice');
}

export function trackPageView(pathname) {
  if (!isStorePublicRoute()) return;
  if (window.gtag && loadedScripts.ga4) {
    window.gtag('event', 'page_view', { page_path: pathname });
  }
  if (window.dataLayer && loadedScripts.gtm) {
    window.dataLayer.push({ event: 'virtual_page_view', page_path: pathname });
  }
  if (window.fbq && loadedScripts.pixel) {
    window.fbq('track', 'PageView');
  }
}

export function trackViewItem(product, effectivePrice) {
  if (!isStorePublicRoute() || !product) return;
  const val = Math.round(Number(effectivePrice || product.discount_price || product.price || 0) * 100) / 100;
  const items = sanitizeItems([{ ...product, price: val, quantity: 1 }]);
  if (window.gtag) {
    window.gtag('event', 'view_item', { currency: 'BRL', value: val, items });
  }
  if (window.dataLayer && loadedScripts.gtm) {
    window.dataLayer.push({ event: 'view_item', ecommerce: { currency: 'BRL', value: val, items } });
  }
  if (window.fbq) {
    window.fbq('track', 'ViewContent', {
      content_ids: [String(product.sku || product.product_id)],
      content_type: 'product',
      value: val,
      currency: 'BRL',
    });
  }
}

export function trackAddToCart(item, qty = 1) {
  if (!isStorePublicRoute() || !item) return;
  const val = Math.round(Number(item.price || 0) * Math.max(1, qty) * 100) / 100;
  const items = sanitizeItems([{ ...item, quantity: qty }]);
  if (window.gtag) {
    window.gtag('event', 'add_to_cart', { currency: 'BRL', value: val, items });
  }
  if (window.dataLayer && loadedScripts.gtm) {
    window.dataLayer.push({ event: 'add_to_cart', ecommerce: { currency: 'BRL', value: val, items } });
  }
  if (window.fbq) {
    window.fbq('track', 'AddToCart', {
      content_ids: [String(item.sku || item.product_id)],
      content_type: 'product',
      value: val,
      currency: 'BRL',
    });
  }
}

export function trackRemoveFromCart(item) {
  if (!isStorePublicRoute() || !item) return;
  const val = Math.round(Number(item.price || 0) * Math.max(1, item.quantity || 1) * 100) / 100;
  const items = sanitizeItems([item]);
  if (window.gtag) {
    window.gtag('event', 'remove_from_cart', { currency: 'BRL', value: val, items });
  }
  if (window.dataLayer && loadedScripts.gtm) {
    window.dataLayer.push({ event: 'remove_from_cart', ecommerce: { currency: 'BRL', value: val, items } });
  }
}

export function trackBeginCheckout(cart) {
  if (!isStorePublicRoute() || !cart?.items?.length) return;
  const val = Math.round(Number(cart.subtotal || 0) * 100) / 100;
  const items = sanitizeItems(cart.items);
  if (window.gtag) {
    window.gtag('event', 'begin_checkout', { currency: 'BRL', value: val, items });
  }
  if (window.dataLayer && loadedScripts.gtm) {
    window.dataLayer.push({ event: 'begin_checkout', ecommerce: { currency: 'BRL', value: val, items } });
  }
  if (window.fbq) {
    window.fbq('track', 'InitiateCheckout', {
      content_ids: items.map(i => i.item_id),
      content_type: 'product',
      num_items: items.reduce((a, b) => a + b.quantity, 0),
      value: val,
      currency: 'BRL',
    });
  }
}

export function trackPurchase(order) {
  if (!isStorePublicRoute() || !order?.order_id) return;
  const dedupKey = `oxx_purchase_tracked_${order.order_id}`;
  try {
    if (sessionStorage.getItem(dedupKey) === '1') return;
    sessionStorage.setItem(dedupKey, '1');
  } catch { /* ignore */ }

  const val = Math.round(Number(order.total || 0) * 100) / 100;
  const shipping = Math.round(Number(order.shipping_cost || 0) * 100) / 100;
  const items = sanitizeItems(order.items || []);

  if (window.gtag) {
    window.gtag('event', 'purchase', {
      transaction_id: String(order.order_id),
      currency: 'BRL',
      value: val,
      shipping,
      ...(order.coupon_code ? { coupon: String(order.coupon_code) } : {}),
      items,
    });
  }
  if (window.dataLayer && loadedScripts.gtm) {
    window.dataLayer.push({
      event: 'purchase',
      ecommerce: {
        transaction_id: String(order.order_id),
        currency: 'BRL',
        value: val,
        shipping,
        items,
      },
    });
  }
  if (window.fbq) {
    window.fbq('track', 'Purchase', {
      content_ids: items.map(i => i.item_id),
      content_type: 'product',
      value: val,
      currency: 'BRL',
      num_items: items.reduce((a, b) => a + b.quantity, 0),
    });
  }
}
