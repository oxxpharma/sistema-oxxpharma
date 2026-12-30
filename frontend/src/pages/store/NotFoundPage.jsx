import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Search, Home, ShoppingBag, Newspaper, ArrowLeft } from 'lucide-react';
import SEOHead from '../../components/SEOHead';

export default function NotFoundPage() {
  const [q, setQ] = useState('');
  const navigate = useNavigate();

  const onSearch = (e) => {
    e.preventDefault();
    if (!q.trim()) return;
    navigate(`/buscar?q=${encodeURIComponent(q.trim())}`);
  };

  return (
    <div className="max-w-3xl mx-auto px-4 py-16 md:py-24 text-center" data-testid="not-found-page">
      <SEOHead
        title="Página não encontrada (404) | OxxPharma"
        description="A página solicitada não foi encontrada. Explore nosso catálogo de produtos e artigos."
        noindex
      />
      <div className="inline-flex items-center justify-center w-20 h-20 rounded-full bg-brand-light text-brand-main font-heading font-black text-3xl mb-5">
        404
      </div>
      <h1 className="font-heading font-black text-2xl md:text-4xl text-txt-primary">
        Página não encontrada
      </h1>
      <p className="text-sm md:text-base text-txt-secondary mt-3 max-w-lg mx-auto">
        O link que você acessou pode ter sido alterado ou removido. Use a busca abaixo ou navegue pelas categorias da loja.
      </p>

      <form onSubmit={onSearch} className="mt-6 max-w-md mx-auto flex gap-2">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-txt-secondary absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Buscar produto ou categoria..."
            className="w-full pl-10 pr-3 py-2.5 rounded-xl border border-border bg-white text-sm focus:outline-none focus:border-brand-main"
          />
        </div>
        <button
          type="submit"
          className="px-4 py-2.5 rounded-xl bg-brand-main hover:bg-brand-hover text-white font-bold text-sm transition"
        >
          Buscar
        </button>
      </form>

      <div className="mt-8 flex flex-wrap items-center justify-center gap-3 text-sm">
        <Link to="/" className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white border border-border hover:border-brand-main font-semibold text-txt-primary transition">
          <Home className="w-4 h-4 text-brand-main" /> Início
        </Link>
        <Link to="/produtos" className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white border border-border hover:border-brand-main font-semibold text-txt-primary transition">
          <ShoppingBag className="w-4 h-4 text-brand-main" /> Ver Produtos
        </Link>
        <Link to="/blog" className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white border border-border hover:border-brand-main font-semibold text-txt-primary transition">
          <Newspaper className="w-4 h-4 text-brand-main" /> Blog
        </Link>
        <button
          type="button"
          onClick={() => navigate(-1)}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-txt-secondary hover:text-txt-primary font-semibold transition"
        >
          <ArrowLeft className="w-4 h-4" /> Voltar
        </button>
      </div>
    </div>
  );
}
