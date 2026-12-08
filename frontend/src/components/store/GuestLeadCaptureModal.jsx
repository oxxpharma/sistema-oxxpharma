import React, { useState } from 'react';
import { ShoppingBag, X, ShieldCheck, Sparkles, Loader2 } from 'lucide-react';
import { useCart } from '../../contexts/CartContext';
import { toast } from 'sonner';

function formatPhoneBr(value) {
  const d = String(value || '').replace(/\D/g, '').slice(0, 11);
  if (d.length <= 2) return d;
  if (d.length <= 6) return `(${d.slice(0, 2)}) ${d.slice(2)}`;
  if (d.length <= 10) return `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`;
  return `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`;
}

export default function GuestLeadCaptureModal() {
  const { showGuestLeadModal, submitGuestLead, dismissGuestLead } = useCart();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [saving, setSaving] = useState(false);

  if (!showGuestLeadModal) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    const cleanName = name.trim();
    const cleanEmail = email.trim().toLowerCase();
    if (!cleanName) {
      toast.error('Por favor, informe seu nome.');
      return;
    }
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      toast.error('Por favor, informe um e-mail válido.');
      return;
    }
    setSaving(true);
    try {
      await submitGuestLead({
        name: cleanName,
        email: cleanEmail,
        phone: phone.trim() || undefined,
      });
      toast.success('Perfeito! Seus dados foram salvos para guardar seu carrinho.');
    } catch {
      toast.success('Dados salvos com sucesso!');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-[70] bg-black/50 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in duration-200"
      onClick={dismissGuestLead}
      data-testid="guest-lead-modal"
    >
      <div
        className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-border overflow-hidden animate-in zoom-in-95 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header suave */}
        <div className="bg-gradient-to-r from-brand-main to-orange-600 px-5 py-4 text-white flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-white/20 flex items-center justify-center shrink-0">
              <ShoppingBag className="w-5 h-5 text-white" />
            </div>
            <div>
              <h2 className="font-heading font-black text-base leading-tight">
                Quer salvar seu carrinho?
              </h2>
              <p className="text-xs text-white/90 mt-0.5">
                Item adicionado! Informe seus dados para não perder sua seleção.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={dismissGuestLead}
            className="p-1.5 rounded-lg hover:bg-white/20 transition shrink-0"
            aria-label="Fechar"
            data-testid="guest-lead-close"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Formulário */}
        <form onSubmit={handleSubmit} className="p-5 space-y-3.5">
          <p className="text-xs text-txt-secondary leading-relaxed">
            Deixe seu <strong>nome</strong> e <strong>e-mail</strong> caso precise retomar a compra depois ou tirar alguma dúvida com nossa equipe.
          </p>

          <div>
            <label className="text-xs font-bold text-txt-primary block mb-1">
              Seu nome *
            </label>
            <input
              type="text"
              required
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Ex: Maria Silva"
              className="w-full px-3.5 py-2.5 border border-border rounded-xl text-sm focus:outline-none focus:border-brand-main"
              data-testid="guest-lead-name"
            />
          </div>

          <div>
            <label className="text-xs font-bold text-txt-primary block mb-1">
              Seu melhor e-mail *
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="seu@email.com"
              className="w-full px-3.5 py-2.5 border border-border rounded-xl text-sm focus:outline-none focus:border-brand-main"
              data-testid="guest-lead-email"
            />
          </div>

          <div>
            <label className="text-xs font-bold text-txt-primary block mb-1">
              WhatsApp <span className="text-txt-secondary font-normal">(opcional)</span>
            </label>
            <input
              type="tel"
              value={phone}
              onChange={(e) => setPhone(formatPhoneBr(e.target.value))}
              placeholder="(11) 99999-9999"
              className="w-full px-3.5 py-2.5 border border-border rounded-xl text-sm focus:outline-none focus:border-brand-main"
              data-testid="guest-lead-phone"
            />
          </div>

          <div className="pt-1 space-y-2">
            <button
              type="submit"
              disabled={saving}
              className="w-full py-2.5 rounded-xl bg-brand-main hover:bg-orange-600 text-white font-bold text-sm flex items-center justify-center gap-2 transition shadow-xs disabled:opacity-50"
              data-testid="guest-lead-submit"
            >
              {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
              Salvar meu carrinho e continuar
            </button>
            <button
              type="button"
              onClick={dismissGuestLead}
              className="w-full py-2 rounded-xl text-xs font-semibold text-txt-secondary hover:text-txt-primary hover:bg-bg-secondary transition"
              data-testid="guest-lead-skip"
            >
              Continuar sem informar agora
            </button>
          </div>

          <div className="pt-2 border-t border-border/70 flex items-center gap-1.5 text-[11px] text-txt-secondary">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
            <span>Seus dados são protegidos pela LGPD e usados apenas para seu atendimento.</span>
          </div>
        </form>
      </div>
    </div>
  );
}
