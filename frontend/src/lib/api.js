// Se o REACT_APP_BACKEND_URL apontar para um host diferente do navegador
// (cenário de preview onde cada job tem URL própria), usa o origin atual
// para evitar problemas de CORS via proxy intermediário (ex: Cloudflare).
// Em produção real (mesmo domínio), o comportamento não muda.
function resolveApiBase() {
  const envUrl = process.env.REACT_APP_BACKEND_URL || '';
  if (envUrl) return envUrl.replace(/\/$/, '');
  if (typeof window === 'undefined') return '';
  return window.location.origin;
}

const API_URL = resolveApiBase();

function getToken() {
  return localStorage.getItem('token');
}

async function request(path, { method = 'GET', body, headers = {}, ...rest } = {}) {
  const token = getToken();
  // Iter 43: backoffice escolhe tenant ativo via dropdown — guardado em localStorage
  // 'admin_tenant'. Frontend publico nao seta esse valor (deixa o backend resolver pelo Host).
  // Iter 43.5: query param ?as_tenant=X sobrescreve tudo (modo PREVIEW). Salva em sessionStorage
  // para sobreviver navegacao entre paginas durante o preview.
  let previewTenant = null;
  try {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get('as_tenant');
    if (fromUrl) {
      sessionStorage.setItem('preview_tenant', fromUrl);
      previewTenant = fromUrl;
    } else {
      previewTenant = sessionStorage.getItem('preview_tenant');
    }
  } catch { /* ignore */ }

  const adminTenant = previewTenant || localStorage.getItem('admin_tenant');
  const tenantHeader = adminTenant && adminTenant !== 'all' ? { 'X-Tenant': adminTenant } : {};
  // Iter 66.4: X-Trusted-Device pra 2FA nao pedir codigo novamente por 7 dias
  const trustedDev = localStorage.getItem('oxx_trusted_device');
  const trustedHeader = trustedDev ? { 'X-Trusted-Device': trustedDev } : {};
  const visitorSid = localStorage.getItem('oxx_visitor_sid');
  const visitorHeader = visitorSid ? { 'X-Visitor-Session': visitorSid } : {};
  // Iter 59: se body for FormData, NAO serializa nem seta Content-Type
  // (o browser injeta o boundary correto sozinho).
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers: {
      ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...tenantHeader,
      ...trustedHeader,
      ...visitorHeader,
      ...headers,
    },
    credentials: 'include',
    body: body ? (isFormData ? body : JSON.stringify(body)) : undefined,
    ...rest,
  });
  const text = await res.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (e) {
      // Resposta nao-JSON (ex: nginx/cloudflare retornando "Internal Server Error" puro).
      data = { detail: text.length > 300 ? `Erro ${res.status}` : text };
    }
  }
  if (!res.ok) {
    let msg;
    if (typeof data?.detail === 'string') {
      msg = data.detail;
    } else if (Array.isArray(data?.detail)) {
      // Iter 45: Erros 422 do Pydantic vem como lista [{loc, msg, ...}]; extrai mensagens legiveis.
      msg = data.detail
        .map((d) => (d?.msg || '').replace(/^Value error,\s*/, ''))
        .filter(Boolean)
        .join(' · ') || `Erro ${res.status}`;
    } else if (data?.detail) {
      msg = JSON.stringify(data.detail);
    } else {
      msg = `Erro ${res.status}`;
    }
    throw new Error(msg);
  }
  return data;
}

export const api = {
  get: (path, opts) => request(path, opts),
  post: (path, body, opts) => request(path, { method: 'POST', body, ...(opts || {}) }),
  put: (path, body, opts) => request(path, { method: 'PUT', body, ...(opts || {}) }),
  del: (path, opts) => request(path, { method: 'DELETE', ...(opts || {}) }),
  delete: (path, opts) => request(path, { method: 'DELETE', ...(opts || {}) }),
};

export { API_URL };
