import React, { useState } from 'react';
import { Outlet, NavLink, useNavigate, Link } from 'react-router-dom';
import {
  LayoutDashboard, Package, FolderTree, ShoppingBag, Users, LogOut, Store, Menu,
  Network, Award, FileText, Settings, Wallet, Receipt, Mail, Webhook, CreditCard,
  Star, Truck, Palette, FileEdit, Repeat, ChevronDown, Tag, Ticket, UserCheck, Send,
  GitMerge, Calculator, LayoutGrid, Shield, ShoppingCart, Zap, ShieldAlert, Database,
  PanelLeftClose, PanelLeftOpen, Terminal, Percent, Headphones, MessageSquare, Newspaper,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import BrandLogo from '../components/branding/BrandLogo';
import TenantSwitcher from '../components/admin/TenantSwitcher';

// ====== Menu agrupado em seções ======
// perm: chave no objeto `can` do AuthContext. Sem `perm` => visível para todo admin.
//  - integrations: apenas super_admin (Maxx, Melhor Envio, webhooks, configs)
//  - financial: super_admin + admin + financeiro
//  - commercial: super_admin + admin + comercial
//  - editProducts: super_admin + admin
//  - manageRoles: super_admin (gestão de papéis/usuários administrativos)
const NAV_GROUPS = [
  {
    key: 'principal',
    label: 'Principal',
    items: [
      { to: '/backoffice', icon: LayoutDashboard, label: 'Dashboard', end: true, testId: 'nav-dashboard', perm: 'viewDashboard' },
      { to: '/backoffice/produtos', icon: Package, label: 'Produtos', testId: 'nav-products', perm: 'editProducts' },
      { to: '/backoffice/categorias', icon: FolderTree, label: 'Categorias', testId: 'nav-categories', perm: 'editProducts' },
    ],
  },
  {
    key: 'vendas',
    label: 'Vendas',
    items: [
      { to: '/backoffice/pedidos', icon: ShoppingBag, label: 'Pedidos', testId: 'nav-orders', perm: 'editOrders' },
      { to: '/backoffice/avaliacoes', icon: Star, label: 'Avaliações (Reviews)', testId: 'nav-reviews', perm: 'editProducts' },
      { to: '/backoffice/campanhas', icon: Send, label: 'Campanhas Recompra', testId: 'nav-campaigns', perm: 'integrations' },
      { to: '/backoffice/carrinhos-abandonados', icon: ShoppingCart, label: 'Carrinhos Abandonados', testId: 'nav-abandoned-carts', perm: 'commercial' },
      { to: '/backoffice/pdv', icon: ShoppingCart, label: 'PDV (Balcão)', testId: 'nav-pdv', perm: 'editOrders' },
      { to: '/backoffice/campanha', icon: Zap, label: 'Campanha Multi', testId: 'nav-campaign', perm: 'integrations' },
      { to: '/backoffice/cupons', icon: Ticket, label: 'Cupons', testId: 'nav-coupons', perm: 'editCoupons' },
      { to: '/backoffice/descontos', icon: Percent, label: 'Regras de Desconto', testId: 'nav-discounts', perm: 'editCoupons' },
      { to: '/backoffice/faturamento', icon: Receipt, label: 'Faturamento', testId: 'nav-invoices', perm: 'financial' },
      { to: '/backoffice/pagamentos', icon: Wallet, label: 'Pagamentos', testId: 'nav-payments', perm: 'integrations' },
      { to: '/backoffice/catalogo-pg', icon: Database, label: 'Catálogo PostgreSQL', testId: 'nav-pg-catalog', perm: 'integrations' },
      { to: '/backoffice/frete', icon: Truck, label: 'Frete', testId: 'nav-shipping', perm: 'integrations' },
    ],
  },
  {
    key: 'mmn',
    label: 'Equipe / Cashbacks',
    items: [
      { to: '/backoffice/redes', icon: Network, label: 'Redes', testId: 'nav-networks', perm: 'commercial' },
      { to: '/backoffice/candidatos', icon: Award, label: 'Candidatos', testId: 'nav-candidates', perm: 'commercial' },
      { to: '/backoffice/adesoes-indicacao', icon: UserCheck, label: 'Adesões pendentes', testId: 'nav-referral-enrollments', perm: 'commercial' },
      { to: '/backoffice/programa-aprovados', icon: UserCheck, label: 'Aprovados no programa', testId: 'nav-referral-approved', perm: 'commercial' },
      { to: '/backoffice/relatorio-comissoes', icon: FileText, label: 'Rel. cashbacks', testId: 'nav-commissions-report', perm: 'financial' },
      { to: '/backoffice/comissoes-por-geracao', icon: Network, label: 'Cashback por geração', testId: 'nav-commissions-by-gen', perm: 'financial' },
      { to: '/backoffice/recalcular-comissoes', icon: Calculator, label: 'Recalcular Cashbacks', testId: 'nav-recalc-commissions', perm: 'financial' },
      { to: '/backoffice/pontos', icon: Star, label: 'Rel. pontos', testId: 'nav-points', perm: 'financial' },
      { to: '/backoffice/cartao', icon: CreditCard, label: 'Cartão Benefícios', testId: 'nav-card', perm: 'financial' },
      { to: '/backoffice/maxx', icon: Repeat, label: 'Maxx Equipe', testId: 'nav-maxx', perm: 'integrations' },
      { to: '/backoffice/maxx-pendentes', icon: Send, label: 'Pontos pendentes', testId: 'nav-maxx-pending', perm: 'integrations' },
      { to: '/backoffice/supressao-rede', icon: Shield, label: 'Supressão de rede', testId: 'nav-network-suppression', perm: 'commercial' },
      { to: '/backoffice/convenio', icon: Store, label: 'Convênio (Empresas)', testId: 'nav-convenio', perm: 'commercial' },
      { to: '/backoffice/convenio/faturamento', icon: Receipt, label: 'Convênio · Faturamento', testId: 'nav-convenio-billing', perm: 'financial' },
      { to: '/backoffice/bonus-garantia', icon: Award, label: 'Bônus de Garantia', testId: 'nav-warranty-bonus', perm: 'commercial' },
      { to: '/backoffice/igvd', icon: Ticket, label: 'IGVD · Vouchers', testId: 'nav-igvd', perm: 'integrations' },
      { to: '/backoffice/melhor-envio', icon: Truck, label: 'Melhor Envio', testId: 'nav-melhor-envio', perm: 'integrations' },
      { to: '/backoffice/opery', icon: Store, label: 'Opery (ERP)', testId: 'nav-opery', perm: 'integrations' },
    ],
  },
  {
    key: 'conteudo',
    label: 'Conteúdo',
    items: [
      { to: '/backoffice/blog', icon: Newspaper, label: 'Blog (Artigos)', testId: 'nav-blog', perm: 'editProducts' },
      { to: '/backoffice/aparencia', icon: Palette, label: 'Aparência', testId: 'nav-appearance', perm: 'integrations' },
      { to: '/backoffice/page-builder', icon: LayoutGrid, label: 'Page Builder', testId: 'nav-page-builder', perm: 'integrations' },
      { to: '/backoffice/paginas', icon: FileEdit, label: 'Páginas (CMS)', testId: 'nav-pages', perm: 'integrations' },
    ],
  },
  {
    key: 'comunicacao',
    label: 'Comunicação',
    items: [
      { to: '/backoffice/chat-atendimento', icon: Headphones, label: 'Atendimento Chat', testId: 'nav-chat-agent' },
      { to: '/backoffice/chat-monitor', icon: MessageSquare, label: 'Monitor de Chat', testId: 'nav-chat-monitor', perm: 'commercial' },
      { to: '/backoffice/emails', icon: Mail, label: 'Emails', testId: 'nav-emails', perm: 'integrations' },
      { to: '/backoffice/webhook', icon: Webhook, label: 'API Sync', testId: 'nav-webhook', perm: 'integrations' },
    ],
  },
  {
    key: 'sistema',
    label: 'Sistema',
    items: [
      { to: '/backoffice/usuarios', icon: Users, label: 'Usuários', testId: 'nav-users', perm: 'commercial' },
      { to: '/backoffice/usuarios/duplicados', icon: GitMerge, label: 'Fundir duplicatas', testId: 'nav-merge-users', perm: 'manageRoles' },
      { to: '/backoffice/categorias-usuarios', icon: Tag, label: 'Cat. de usuários', testId: 'nav-user-categories', perm: 'commercial' },
      { to: '/backoffice/perfis', icon: Shield, label: 'Perfis de Acesso', testId: 'nav-roles', perm: 'manageRoles' },
      { to: '/backoffice/marcas', icon: Store, label: 'Marcas (multi-tenant)', testId: 'nav-tenants', perm: 'manageRoles' },
      { to: '/backoffice/auditoria', icon: ShieldAlert, label: 'Auditoria & Logs', testId: 'nav-audit-logs' },
      { to: '/backoffice/logs', icon: Terminal, label: 'Logs do Servidor', testId: 'nav-system-logs', perm: 'integrations' },
      { to: '/backoffice/configuracoes', icon: Settings, label: 'Configurações', testId: 'nav-settings', perm: 'integrations' },
    ],
  },
];

export default function BackofficeLayout() {
  const { user, logout, can, role } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem('admin_sidebar_collapsed') === 'true';
    } catch {
      return false;
    }
  });

  const toggleSidebarCollapsed = () => {
    setSidebarCollapsed(prev => {
      const next = !prev;
      try {
        localStorage.setItem('admin_sidebar_collapsed', String(next));
      } catch {}
      return next;
    });
  };

  // Filtra itens que dependem de permissao (comercial, financial, integrations, editProducts)
  const visibleGroups = NAV_GROUPS.map(g => ({
    ...g,
    items: g.items.filter(it => !it.perm || can?.[it.perm]),
  })).filter(g => g.items.length > 0);

  // Estado: quais grupos estão colapsados (default = todos abertos)
  const [collapsed, setCollapsed] = useState(() => {
    try { return JSON.parse(localStorage.getItem('admin_nav_collapsed') || '{}'); }
    catch { return {}; }
  });
  const toggleGroup = (key) => {
    const next = { ...collapsed, [key]: !collapsed[key] };
    setCollapsed(next);
    localStorage.setItem('admin_nav_collapsed', JSON.stringify(next));
  };

  const onLogout = async () => {
    await logout();
    navigate('/');
  };

  return (
    <div className="min-h-screen bg-bg-secondary flex" data-testid="backoffice-layout">
      {/* Sidebar */}
      <aside
        className={`fixed lg:sticky top-0 left-0 z-40 h-screen ${
          sidebarCollapsed ? 'lg:w-16' : 'lg:w-64'
        } w-64 bg-txt-primary text-white flex flex-col transition-all duration-200 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        {/* Header (logo) - fixo no topo */}
        <div className={`p-4 border-b border-white/10 flex items-center ${sidebarCollapsed ? 'justify-center' : 'justify-start'} flex-shrink-0`}>
          {!sidebarCollapsed ? (
            <div className="min-w-0 overflow-hidden">
              <Link to="/backoffice" className="flex items-center gap-2">
                <BrandLogo
                  slot="admin_sidebar"
                  variant="dark"
                  textClassName="font-heading font-black text-base leading-none text-white truncate"
                />
              </Link>
              <div className="text-[11px] text-white/60 mt-1 ml-1 truncate">Painel Admin</div>
            </div>
          ) : (
            <div className="flex items-center justify-center">
              <Link to="/backoffice" title="Painel Admin">
                <BrandLogo
                  slot="admin_sidebar"
                  variant="dark"
                  showIcon={true}
                  textClassName="hidden"
                />
              </Link>
            </div>
          )}
        </div>

        {/* Nav - SCROLLÁVEL */}
        <nav className="flex-1 overflow-y-auto overflow-x-hidden px-2 py-3 space-y-1 admin-nav-scroll">
          {visibleGroups.map((group, gIdx) => {
            const isCollapsed = !!collapsed[group.key];
            if (sidebarCollapsed) {
              return (
                <div key={group.key} className="space-y-1">
                  {gIdx > 0 && <div className="my-2 border-t border-white/10 mx-2" title={group.label} />}
                  {group.items.map(item => (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end={item.end}
                      onClick={() => setMobileOpen(false)}
                      data-testid={item.testId}
                      title={item.label}
                      className={({ isActive }) =>
                        `flex items-center justify-center p-2.5 rounded-lg text-[13px] font-medium transition ${
                          isActive
                            ? 'bg-brand-main text-white shadow-sm'
                            : 'text-white/70 hover:bg-white/10 hover:text-white'
                        }`
                      }
                    >
                      <item.icon className="w-4 h-4 flex-shrink-0" />
                    </NavLink>
                  ))}
                </div>
              );
            }

            return (
              <div key={group.key} className="pb-1">
                <button
                  type="button"
                  onClick={() => toggleGroup(group.key)}
                  className="w-full flex items-center justify-between px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest text-white/40 hover:text-white/70 transition"
                  data-testid={`nav-group-${group.key}`}
                >
                  <span>{group.label}</span>
                  <ChevronDown className={`w-3 h-3 transition-transform ${isCollapsed ? '-rotate-90' : ''}`} />
                </button>
                {!isCollapsed && (
                  <div className="space-y-0.5 mt-1">
                    {group.items.map(item => (
                      <NavLink
                        key={item.to}
                        to={item.to}
                        end={item.end}
                        onClick={() => setMobileOpen(false)}
                        data-testid={item.testId}
                        className={({ isActive }) =>
                          `flex items-center gap-3 px-3 py-2 rounded-lg text-[13px] font-medium transition ${
                            isActive
                              ? 'bg-brand-main text-white shadow-sm'
                              : 'text-white/70 hover:bg-white/10 hover:text-white'
                          }`
                        }
                      >
                        <item.icon className="w-4 h-4 flex-shrink-0" />
                        <span className="truncate">{item.label}</span>
                      </NavLink>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        {/* Footer - fixo no rodapé */}
        <div className="p-2 border-t border-white/10 space-y-1 flex-shrink-0">
          <Link
            to="/"
            title={sidebarCollapsed ? "Ver loja" : undefined}
            className={`flex items-center ${sidebarCollapsed ? 'justify-center p-2.5' : 'gap-3 px-3 py-2'} rounded-lg text-[13px] text-white/70 hover:bg-white/10 hover:text-white transition`}
            data-testid="go-to-store"
          >
            <Store className="w-4 h-4 shrink-0" /> {!sidebarCollapsed && <span>Ver loja</span>}
          </Link>
          <button
            onClick={onLogout}
            title={sidebarCollapsed ? "Sair" : undefined}
            className={`w-full flex items-center ${sidebarCollapsed ? 'justify-center p-2.5' : 'gap-3 px-3 py-2'} rounded-lg text-[13px] text-white/70 hover:bg-white/10 hover:text-white transition`}
            data-testid="admin-logout"
          >
            <LogOut className="w-4 h-4 shrink-0" /> {!sidebarCollapsed && <span>Sair</span>}
          </button>
          {!sidebarCollapsed && (
            <div className="pt-1 px-3 text-[10px] text-white/40 truncate">
              {user?.email}
              {role && role !== 'customer' && (
                <span className="ml-1 px-1.5 py-0.5 rounded bg-brand-main/30 text-white/90 uppercase tracking-wider">
                  {role === 'super_admin' ? 'Super' : role.charAt(0).toUpperCase() + role.slice(1)}
                </span>
              )}
            </div>
          )}
        </div>
      </aside>

      {mobileOpen && <div className="fixed inset-0 bg-black/50 z-30 lg:hidden" onClick={() => setMobileOpen(false)} />}

      {/* Main */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="bg-white border-b border-border px-4 h-14 flex items-center justify-between gap-3">
          <button onClick={() => setMobileOpen(true)} className="p-2 hover:bg-bg-secondary rounded-lg lg:hidden" data-testid="mobile-menu-btn">
            <Menu className="w-5 h-5" />
          </button>
          <div className="lg:hidden">
            <BrandLogo slot="admin_topbar" variant="light" textClassName="font-heading font-black" />
          </div>

          {/* Toggle sidebar no desktop header */}
          <div className="hidden lg:flex items-center gap-2">
            <button
              type="button"
              onClick={toggleSidebarCollapsed}
              className="p-2 text-txt-secondary hover:text-txt-primary hover:bg-bg-secondary rounded-lg transition"
              title={sidebarCollapsed ? "Expandir menu lateral" : "Recolher menu lateral"}
              data-testid="topbar-toggle-sidebar"
            >
              {sidebarCollapsed ? <PanelLeftOpen className="w-5 h-5 text-brand-main" /> : <PanelLeftClose className="w-5 h-5" />}
            </button>
          </div>

          {/* Espaco flex no desktop */}
          <div className="hidden lg:block flex-1" />
          {/* Iter 43: seletor de tenant (visivel sempre no header do admin) */}
          <TenantSwitcher />
        </header>
        <main className="flex-1 overflow-x-hidden p-4 md:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
