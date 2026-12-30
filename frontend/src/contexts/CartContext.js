import React, { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react';
import { api } from '../lib/api';
import { useAuth, saveCustomerHint } from './AuthContext';
import { trackAddToCart, trackRemoveFromCart } from '../lib/analytics';

const CartContext = createContext(null);

const GUEST_KEY = 'oxx_guest_cart';
const VISITOR_SID_KEY = 'oxx_visitor_sid';
const CUSTOMER_HINT_KEY = 'oxx_customer_hint_v1';
const SHIPPING_CACHE_KEY = 'oxx_selected_shipping_v1';
const GUEST_LEAD_DISMISSED_KEY = 'oxx_guest_lead_dismissed_v1';

function getOrCreateVisitorSid() {
  try {
    let sid = localStorage.getItem(VISITOR_SID_KEY);
    if (!sid) {
      sid = 'vis_' + Math.random().toString(36).slice(2) + Date.now().toString(36);
      localStorage.setItem(VISITOR_SID_KEY, sid);
    }
    return sid;
  } catch {
    return 'vis_' + Date.now().toString(36);
  }
}

function readCustomerHint() {
  try {
    return JSON.parse(localStorage.getItem(CUSTOMER_HINT_KEY) || '{}') || {};
  } catch {
    return {};
  }
}

function readShippingHint() {
  try {
    const raw = JSON.parse(localStorage.getItem(SHIPPING_CACHE_KEY) || 'null');
    if (!raw || typeof raw !== 'object') return {};
    return {
      cep: raw.cep || undefined,
      city: raw.city || undefined,
      state: raw.state || undefined,
    };
  } catch {
    return {};
  }
}

function readUtms() {
  try {
    const params = new URLSearchParams(window.location.search);
    const utms = {
      utm_source: params.get('utm_source') || sessionStorage.getItem('oxx_utm_source') || undefined,
      utm_medium: params.get('utm_medium') || sessionStorage.getItem('oxx_utm_medium') || undefined,
      utm_campaign: params.get('utm_campaign') || sessionStorage.getItem('oxx_utm_campaign') || undefined,
    };
    if (utms.utm_source) sessionStorage.setItem('oxx_utm_source', utms.utm_source);
    if (utms.utm_medium) sessionStorage.setItem('oxx_utm_medium', utms.utm_medium);
    if (utms.utm_campaign) sessionStorage.setItem('oxx_utm_campaign', utms.utm_campaign);
    return utms;
  } catch {
    return {};
  }
}

function getGuestCart() {
  try { return JSON.parse(localStorage.getItem(GUEST_KEY) || '[]'); } catch { return []; }
}
function setGuestCart(items) {
  localStorage.setItem(GUEST_KEY, JSON.stringify(items));
}

function matchItem(item, product_id, variation_id) {
  return item.product_id === product_id && String(item.variation_id || '') === String(variation_id || '');
}

export function CartProvider({ children }) {
  const { isAuthenticated, user, impersonating } = useAuth();
  const [cart, setCart] = useState({ items: [], subtotal: 0, count: 0 });
  const [loading, setLoading] = useState(false);
  const [showGuestLeadModal, setShowGuestLeadModal] = useState(false);
  const [hintVersion, setHintVersion] = useState(0);
  const trackTimerRef = useRef(null);
  const lastTrackedSigRef = useRef('');

  const hydrateGuest = useCallback(async () => {
    const guest = getGuestCart();
    if (!guest.length) return { items: [], subtotal: 0, count: 0 };
    const items = [];
    let subtotal = 0;
    for (const g of guest) {
      try {
        const { product } = await api.get(`/api/products/${g.product_id}`);
        let price = product.discount_price || product.price;
        let image = (product.images || [])[0] || null;
        let variation_label = null;
        let variation_id = g.variation_id || null;
        let variation_sku = null;
        let stock = product.stock;

        if (variation_id && Array.isArray(product.variations)) {
          const v = product.variations.find(vr => vr.variation_id === variation_id);
          if (v) {
            const typeTitle = product.variation_type_label || (
              product.variation_type === 'cor' ? 'Cor' :
              product.variation_type === 'tamanho' ? 'Tamanho' :
              product.variation_type === 'tipo' ? 'Tipo' : 'Variação'
            );
            variation_label = `${typeTitle}: ${v.label}`;
            if (v.image) image = v.image;
            if (v.price !== null && v.price !== undefined && Number(v.price) > 0) price = Number(v.price);
            if (v.sku) variation_sku = v.sku;
            if (v.stock !== null && v.stock !== undefined && v.stock !== '') stock = Number(v.stock);
          }
        }

        const total = Math.round(price * g.quantity * 100) / 100;
        subtotal += total;
        items.push({
          product_id: product.product_id,
          slug: product.slug || null,
          variation_id,
          variation_label,
          variation_sku,
          item_key: variation_id ? `${product.product_id}::${variation_id}` : product.product_id,
          quantity: g.quantity,
          name: product.name,
          price,
          original_price: product.price,
          image,
          total,
          stock,
          manage_stock: product.manage_stock !== false,
        });
      } catch {}
    }
    return { items, subtotal: Math.round(subtotal * 100) / 100, count: items.length };
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      if (isAuthenticated) {
        const data = await api.get('/api/cart');
        setCart(data);
      } else {
        const data = await hydrateGuest();
        setCart(data);
      }
    } catch {
      setCart({ items: [], subtotal: 0, count: 0 });
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated, hydrateGuest]);

  // Sync guest cart -> server on login
  useEffect(() => {
    const syncGuestToServer = async () => {
      const guest = getGuestCart();
      if (isAuthenticated && guest.length) {
        for (const g of guest) {
          try {
            await api.post('/api/cart/items', {
              product_id: g.product_id,
              quantity: g.quantity,
              ...(g.variation_id ? { variation_id: g.variation_id } : {}),
            });
          } catch {}
        }
        localStorage.removeItem(GUEST_KEY);
      }
      refresh();
    };
    syncGuestToServer();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated, user?.user_id]);

  // Rastreamento LGPD-compliant de Carrinho Abandonado (debounced)
  useEffect(() => {
    if (impersonating) return;
    if (typeof window === 'undefined') return;
    if (window.location.pathname.startsWith('/backoffice')) return;
    if (!cart?.items || cart.items.length === 0) return;

    const hint = readCustomerHint();
    const ship = readShippingHint();
    const utms = readUtms();
    const sid = getOrCreateVisitorSid();

    const payload = {
      session_id: sid,
      items: cart.items.map(i => ({
        product_id: i.product_id,
        name: i.name,
        price: Number(i.price || 0),
        quantity: Number(i.quantity || 1),
        image: i.image || null,
        variation_id: i.variation_id || null,
        variation_label: i.variation_label || null,
      })),
      subtotal: Number(cart.subtotal || 0),
      customer_name: user?.name || hint.name || undefined,
      customer_email: user?.email || hint.email || undefined,
      customer_phone: user?.phone || hint.phone || undefined,
      cep: ship.cep,
      city: ship.city,
      state: ship.state,
      last_page: window.location.pathname + window.location.search,
      referrer: document.referrer || undefined,
      ...utms,
      screen: `${window.screen?.width || 0}x${window.screen?.height || 0}`,
      language: navigator.language || undefined,
      timezone_name: Intl.DateTimeFormat?.().resolvedOptions?.().timeZone || undefined,
    };

    const sig = JSON.stringify({
      s: sid,
      u: user?.user_id || '',
      n: payload.customer_name || '',
      e: payload.customer_email || '',
      p: payload.customer_phone || '',
      c: payload.cep || '',
      items: payload.items.map(i => `${i.product_id}:${i.variation_id || ''}:${i.quantity}`),
    });
    if (sig === lastTrackedSigRef.current) return;

    if (trackTimerRef.current) clearTimeout(trackTimerRef.current);
    trackTimerRef.current = setTimeout(() => {
      lastTrackedSigRef.current = sig;
      api.post('/api/abandoned-carts/track', payload).catch(() => {});
    }, 1500);

    return () => {
      if (trackTimerRef.current) clearTimeout(trackTimerRef.current);
    };
  }, [cart, user?.user_id, user?.name, user?.email, user?.phone, impersonating, hintVersion]);

  // Fecha modal de captura automaticamente se o visitante fizer login
  useEffect(() => {
    if (isAuthenticated && showGuestLeadModal) {
      setShowGuestLeadModal(false);
    }
  }, [isAuthenticated, showGuestLeadModal]);

  const maybePromptGuestLead = () => {
    if (isAuthenticated || impersonating) return;
    try {
      if (sessionStorage.getItem(GUEST_LEAD_DISMISSED_KEY) === '1') return;
      const hint = readCustomerHint();
      if (hint?.name && hint?.email) return;
      setShowGuestLeadModal(true);
    } catch { /* ignore */ }
  };

  const dismissGuestLead = () => {
    try { sessionStorage.setItem(GUEST_LEAD_DISMISSED_KEY, '1'); } catch { /* ignore */ }
    setShowGuestLeadModal(false);
  };

  const submitGuestLead = async ({ name, email, phone }) => {
    saveCustomerHint({ name, email, phone });
    setShowGuestLeadModal(false);
    setHintVersion(v => v + 1);
    // Dispara imediatamente o envio do carrinho abandonado com os dados recem informados
    try {
      if (cart?.items?.length > 0) {
        const ship = readShippingHint();
        const utms = readUtms();
        const sid = getOrCreateVisitorSid();
        await api.post('/api/abandoned-carts/track', {
          session_id: sid,
          items: cart.items.map(i => ({
            product_id: i.product_id,
            name: i.name,
            price: Number(i.price || 0),
            quantity: Number(i.quantity || 1),
            image: i.image || null,
            variation_id: i.variation_id || null,
            variation_label: i.variation_label || null,
          })),
          subtotal: Number(cart.subtotal || 0),
          customer_name: name,
          customer_email: email,
          customer_phone: phone || undefined,
          cep: ship.cep,
          city: ship.city,
          state: ship.state,
          last_page: window.location.pathname + window.location.search,
          referrer: document.referrer || undefined,
          ...utms,
          screen: `${window.screen?.width || 0}x${window.screen?.height || 0}`,
          language: navigator.language || undefined,
          timezone_name: Intl.DateTimeFormat?.().resolvedOptions?.().timeZone || undefined,
        });
      }
    } catch { /* fallback debounced effect still tracks */ }
  };

  const addItem = async (product_id, quantity = 1, variation_id = null) => {
    if (isAuthenticated) {
      const body = { product_id, quantity };
      if (variation_id) body.variation_id = variation_id;
      const data = await api.post('/api/cart/items', body);
      setCart(data);
      const added = (data?.items || []).find(i => matchItem(i, product_id, variation_id));
      if (added) trackAddToCart(added, quantity);
      return data;
    }
    const guest = getGuestCart();
    const existing = guest.find(i => matchItem(i, product_id, variation_id));
    if (existing) existing.quantity += quantity;
    else guest.push({ product_id, quantity, ...(variation_id ? { variation_id } : {}) });
    setGuestCart(guest);
    await refresh();
    trackAddToCart({ product_id, name: 'Produto', price: 0 }, quantity);
    maybePromptGuestLead();
  };

  const updateItem = async (product_id, quantity, variation_id = null) => {
    if (isAuthenticated) {
      const qs = variation_id ? `?variation_id=${encodeURIComponent(variation_id)}` : '';
      const data = await api.put(`/api/cart/items/${product_id}${qs}`, {
        quantity,
        ...(variation_id ? { variation_id } : {}),
      });
      setCart(data);
      return;
    }
    let guest = getGuestCart();
    if (quantity <= 0) guest = guest.filter(i => !matchItem(i, product_id, variation_id));
    else {
      const it = guest.find(i => matchItem(i, product_id, variation_id));
      if (it) it.quantity = quantity;
    }
    setGuestCart(guest);
    await refresh();
  };

  const removeItem = async (product_id, variation_id = null) => {
    const removedItem = (cart?.items || []).find(i => matchItem(i, product_id, variation_id));
    if (removedItem) trackRemoveFromCart(removedItem);
    if (isAuthenticated) {
      const qs = variation_id ? `?variation_id=${encodeURIComponent(variation_id)}` : '';
      const data = await api.del(`/api/cart/items/${product_id}${qs}`);
      setCart(data);
      return;
    }
    const guest = getGuestCart().filter(i => !matchItem(i, product_id, variation_id));
    setGuestCart(guest);
    await refresh();
  };

  const clear = () => setCart({ items: [], subtotal: 0, count: 0 });

  return (
    <CartContext.Provider value={{
      cart, loading, refresh, addItem, updateItem, removeItem, clear,
      showGuestLeadModal, submitGuestLead, dismissGuestLead,
    }}>
      {children}
    </CartContext.Provider>
  );
}

export function useCart() {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error('useCart must be used within CartProvider');
  return ctx;
}
