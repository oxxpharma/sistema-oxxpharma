import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { api } from '../lib/api';
import { clearCheckoutLocalState } from '../components/store/ShippingCalculator';

const AuthContext = createContext(null);

const ADMIN_ROLES = new Set(['admin', 'super_admin', 'financeiro', 'comercial', 'estoque']);
const IMPERSONATE_KEY = 'impersonation_return_token';
const CUSTOMER_HINT_KEY = 'oxx_customer_hint_v1';
const CHAT_SESSION_KEY = 'oxx_chat_session_v1';

export function saveCustomerHint(hint = {}) {
  try {
    const prev = JSON.parse(localStorage.getItem(CUSTOMER_HINT_KEY) || '{}') || {};
    const next = {
      name: (hint.name || prev.name || '').trim() || undefined,
      email: (hint.email || prev.email || '').trim().toLowerCase() || undefined,
      phone: (hint.phone || prev.phone || '').trim() || undefined,
      updated_at: new Date().toISOString(),
    };
    if (next.name || next.email || next.phone) {
      localStorage.setItem(CUSTOMER_HINT_KEY, JSON.stringify(next));
    }
  } catch { /* ignore */ }
}

function clearSessionBoundCaches() {
  clearCheckoutLocalState();
  try {
    localStorage.removeItem(CHAT_SESSION_KEY);
  } catch { /* ignore */ }
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [impersonating, setImpersonating] = useState(false);
  const [impersonator, setImpersonator] = useState(null);

  const refresh = useCallback(async () => {
    const token = localStorage.getItem('token');
    if (!token) {
      setUser(null);
      setLoading(false);
      return null;
    }
    try {
      const u = await api.get('/api/auth/me');
      setUser(u);
      if (u && !sessionStorage.getItem(IMPERSONATE_KEY)) {
        saveCustomerHint({ name: u.name, email: u.email, phone: u.phone });
      }
      // Detecta se o token atual eh impersonated (decodifica sem verificar)
      try {
        const payload = JSON.parse(atob(token.split('.')[1]));
        if (payload.impersonated) {
          setImpersonating(true);
          setImpersonator({
            user_id: payload.impersonator_user_id,
            email: payload.impersonator_email,
            role: payload.impersonator_role,
          });
        } else {
          setImpersonating(false);
          setImpersonator(null);
        }
      } catch { /* ignore */ }
      return u;
    } catch {
      localStorage.removeItem('token');
      clearSessionBoundCaches();
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  const login = async (email, password) => {
    const data = await api.post('/api/auth/login', { email, password });
    // Iter 66.4: 2FA obrigatorio para roles sensiveis
    if (data.requires_2fa) {
      return { requires_2fa: true, pending_token: data.pending_token, email_masked: data.email_masked, role: data.role, email };
    }
    clearSessionBoundCaches();
    localStorage.setItem('token', data.token);
    sessionStorage.removeItem(IMPERSONATE_KEY);
    setImpersonating(false);
    setImpersonator(null);
    setUser(data.user);
    if (data.user) saveCustomerHint({ name: data.user.name, email: data.user.email, phone: data.user.phone });
    return data.user;
  };

  const verify2FA = async ({ email, code, pending_token }) => {
    const data = await api.post('/api/auth/2fa/verify', { email, code, pending_token });
    clearSessionBoundCaches();
    localStorage.setItem('token', data.token);
    if (data.trusted_device_token) {
      localStorage.setItem('oxx_trusted_device', data.trusted_device_token);
    }
    setUser(data.user);
    if (data.user) saveCustomerHint({ name: data.user.name, email: data.user.email, phone: data.user.phone });
    return data.user;
  };

  const resend2FA = async ({ email, pending_token }) => {
    return api.post('/api/auth/2fa/resend', { email, pending_token });
  };

  const register = async (payload) => {
    const data = await api.post('/api/auth/register', payload);
    clearSessionBoundCaches();
    localStorage.setItem('token', data.token);
    setUser(data.user);
    if (data.user) saveCustomerHint({ name: data.user.name, email: data.user.email, phone: data.user.phone });
    return data.user;
  };

  const logout = async () => {
    try { await api.post('/api/auth/logout'); } catch {}
    localStorage.removeItem('token');
    clearSessionBoundCaches();
    // NOTA: NAO removemos oxx_trusted_device — ele identifica o dispositivo, nao a sessao.
    // O usuario mantem "dispositivo confiavel" por 7 dias mesmo apos logout.
    sessionStorage.removeItem(IMPERSONATE_KEY);
    setImpersonating(false);
    setImpersonator(null);
    setUser(null);
  };

  // Inicia impersonation: guarda o token atual (admin) e usa o novo token (target)
  const startImpersonation = async (targetUserId) => {
    const originalToken = localStorage.getItem('token');
    const data = await api.post(`/api/admin/users/${targetUserId}/impersonate`);
    clearSessionBoundCaches();
    sessionStorage.setItem(IMPERSONATE_KEY, originalToken);
    localStorage.setItem('token', data.token);
    setImpersonating(true);
    setImpersonator(data.impersonator);
    setUser(data.user);
    return data.user;
  };

  // Termina impersonation: restaura o token original
  const stopImpersonation = async () => {
    try { await api.post('/api/auth/impersonate/stop'); } catch {}
    clearSessionBoundCaches();
    const orig = sessionStorage.getItem(IMPERSONATE_KEY);
    if (orig) {
      localStorage.setItem('token', orig);
      sessionStorage.removeItem(IMPERSONATE_KEY);
    }
    setImpersonating(false);
    setImpersonator(null);
    await refresh();
  };

  const role = user?.role || (user ? 'customer' : null);
  const isAdmin = ADMIN_ROLES.has(role) || (user?.access_level ?? 99) <= 1;
  // Super admin STRICT: apenas quem tem role='super_admin'. Admin (novo) NAO vira super.
  const isSuperAdmin = role === 'super_admin';
  const isChatAgent = Boolean(user?.is_chat_agent) || isAdmin;
  const canImpersonate = ['super_admin', 'admin', 'comercial'].includes(role);
  const can = {
    integrations: isSuperAdmin,               // Maxx, Melhor Envio, Webhooks, settings avancadas
    financial: ['super_admin', 'admin', 'financeiro'].includes(role),
    commercial: ['super_admin', 'admin', 'comercial'].includes(role),
    // Iter 48: perfil Estoque tem acesso a Produtos/Categorias/Pedidos/Cupons
    stock: ['super_admin', 'admin', 'estoque'].includes(role),
    // Iter 48: Estoque nao ve dashboard (metricas agregadas / faturamento total)
    viewDashboard: !['estoque'].includes(role),
    impersonate: canImpersonate,
    editProducts: ['super_admin', 'admin', 'estoque', 'comercial'].includes(role),
    editOrders: ['super_admin', 'admin', 'comercial', 'estoque'].includes(role),
    editCoupons: ['super_admin', 'admin', 'comercial', 'estoque'].includes(role),
    manageRoles: isSuperAdmin,
    chatAgent: isChatAgent,
  };

  return (
    <AuthContext.Provider value={{
      user, loading, role,
      isAuthenticated: !!user, isAdmin, isSuperAdmin, isChatAgent, can,
      impersonating, impersonator,
      login, register, logout, refresh, setUser,
      verify2FA, resend2FA,
      startImpersonation, stopImpersonation,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
