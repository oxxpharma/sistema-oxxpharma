import React, { useEffect, useState, useRef } from 'react';
import { useParams, Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../../lib/api';
import { formatCurrency, formatDate } from '../../lib/utils';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import ProductCard from '../../components/store/ProductCard';
import { useCart } from '../../contexts/CartContext';
import { useAuth } from '../../contexts/AuthContext';
import { useSiteSettings } from '../../hooks/useSiteSettings';
import { canSeeProductPoints, formatPointsLabel } from '../../lib/pointsVisibility';
import { computeInstallmentDisplay } from '../../lib/installments';
import { evaluateFreeShipping } from '../../lib/freeShipping';
import { trackViewItem } from '../../lib/analytics';
import FreeShippingProgress from '../../components/store/FreeShippingProgress';
import TrustBar from '../../components/store/TrustBar';
import SEOHead from '../../components/SEOHead';
import { ShoppingCart, Minus, Plus, Loader2, ArrowLeft, Award, Check, MessageCircle, Star, Package } from 'lucide-react';
import { toast } from 'sonner';

const PLACEHOLDER = 'https://images.unsplash.com/photo-1587854692152-cbe660dbde88?w=800';

export default function ProductDetails() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const isPreviewParam = searchParams.get('preview') === 'true' || searchParams.get('preview') === '1';
  const { addItem, cart } = useCart();
  const { user } = useAuth();
  const settings = useSiteSettings();
  const [product, setProduct] = useState(null);
  const [related, setRelated] = useState([]);
  const [loading, setLoading] = useState(true);
  const [qty, setQty] = useState(1);
  const [adding, setAdding] = useState(false);

  // Scroll de imagens e vertical sticky centering
  const containerRef = useRef(null);
  const [activeImageIndex, setActiveImageIndex] = useState(0);
  const [selectedVariationId, setSelectedVariationId] = useState(null);
  const [pinnedVariationImg, setPinnedVariationImg] = useState(null);

  // Reviews (exclusivo para visualizacao de avaliacoes aprovadas)
  const [reviewsData, setReviewsData] = useState({ reviews: [], average: 5, count: 0 });

  const images = (product?.images && product.images.length > 0) ? product.images : [PLACEHOLDER];
  const activeVariations = Array.isArray(product?.variations)
    ? product.variations.filter(v => v && v.active !== false && v.label)
    : [];
  const selectedVariation = activeVariations.find(v => v.variation_id === selectedVariationId) || null;
  const variationTypeTitle = product?.variation_type_label || (
    product?.variation_type === 'cor' ? 'Cor' :
    product?.variation_type === 'tamanho' ? 'Tamanho' :
    product?.variation_type === 'tipo' ? 'Tipo' : 'Opção'
  );

  // Carrega reviews aprovadas
  useEffect(() => {
    if (id) {
      api.get(`/api/products/${id}/reviews`)
        .then(data => setReviewsData(data))
        .catch(() => {});
    }
  }, [id]);

  // Scroll tracking para troca automatica de fotos quando houver mais de 1 foto
  useEffect(() => {
    if (images.length <= 1) return;

    const handleScroll = () => {
      if (!containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      const containerTop = rect.top;
      const containerHeight = rect.height;
      const viewportHeight = window.innerHeight;

      // Distancia de scroll dentro do card de detalhes do produto
      const scrollableDist = containerHeight - (viewportHeight * 0.5);
      if (scrollableDist <= 0) return;

      const scrolled = -containerTop + (viewportHeight * 0.2);
      const progress = Math.min(Math.max(scrolled / scrollableDist, 0), 0.999);
      const targetIndex = Math.floor(progress * images.length);

      setActiveImageIndex(targetIndex);
    };

    window.addEventListener('scroll', handleScroll, { passive: true });
    handleScroll();
    return () => window.removeEventListener('scroll', handleScroll);
  }, [images.length]);



  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const query = isPreviewParam ? '?preview=true' : '';
        const data = await api.get(`/api/products/${id}${query}`);
        setProduct(data.product);
        setRelated(data.related || []);
        if (data.product) {
          const eff = (typeof data.product.effective_price === 'number') ? data.product.effective_price : (data.product.discount_price || data.product.price);
          trackViewItem(data.product, eff);
        }
        const actVars = Array.isArray(data.product?.variations)
          ? data.product.variations.filter(v => v && v.active !== false && v.label)
          : [];
        setSelectedVariationId(actVars.length > 0 ? actVars[0].variation_id : null);
        setPinnedVariationImg(null);
        setActiveImageIndex(0);
      } catch (err) {
        toast.error('Produto não encontrado ou indisponível');
      } finally {
        setLoading(false);
      }
    })();
  }, [id, isPreviewParam]);

  const addToCart = async () => {
    if (activeVariations.length > 0 && !selectedVariation) {
      toast.error(`Selecione ${variationTypeTitle.toLowerCase()} antes de adicionar ao carrinho`);
      return;
    }
    setAdding(true);
    try {
      await addItem(product.product_id, qty, selectedVariation?.variation_id || null);
      toast.success(selectedVariation ? `Adicionado (${variationTypeTitle}: ${selectedVariation.label})` : 'Adicionado ao carrinho');
    } catch (err) {
      toast.error(err.message);
    } finally {
      setAdding(false);
    }
  };

  const buyNow = async () => {
    if (activeVariations.length > 0 && !selectedVariation) {
      toast.error(`Selecione ${variationTypeTitle.toLowerCase()} antes de continuar`);
      return;
    }
    setAdding(true);
    try {
      await addItem(product.product_id, qty, selectedVariation?.variation_id || null);
      navigate('/carrinho');
    } catch (err) {
      toast.error(err.message);
    } finally {
      setAdding(false);
    }
  };

  if (loading) return <div className="flex justify-center py-32"><Loader2 className="w-8 h-8 animate-spin text-brand-main" /></div>;
  if (!product) return <div className="max-w-3xl mx-auto p-10 text-center">Produto não encontrado.</div>;

  const tierApplied = product.tier_applied;
  const basePrice = (typeof product.effective_price === 'number') ? product.effective_price : (product.discount_price || product.price);
  const price = (selectedVariation && selectedVariation.price && Number(selectedVariation.price) > 0)
    ? Number(selectedVariation.price)
    : basePrice;
  const effStock = (selectedVariation && selectedVariation.stock !== null && selectedVariation.stock !== undefined && selectedVariation.stock !== '')
    ? Number(selectedVariation.stock)
    : (product.stock || 0);
  const original = (typeof product.original_price === 'number' && product.original_price > 0) ? product.original_price : (product.discount_price || product.price);
  const hasDiscount = price < (product.price || 0);
  const img = pinnedVariationImg || (product.images && product.images[0]) || PLACEHOLDER;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6" data-testid="product-details">
      <SEOHead
        title={product.seo_title || `${product.name}${product.brand ? ' - ' + product.brand : ''} | OxxPharma`}
        description={product.seo_description || (product.description || product.name || '').slice(0, 160)}
        keywords={product.seo_keywords}
        canonical={product.canonical_url || `/produto/${product.slug || product.product_id}`}
        image={img}
        type="product"
        noindex={!product.active || isPreviewParam}
        jsonLd={{
          "@context": "https://schema.org",
          "@type": "Product",
          "name": product.name,
          "description": (product.seo_description || product.description || '').slice(0, 500),
          "image": product.images || [],
          "sku": product.sku || product.product_id,
          "brand": product.brand ? { "@type": "Brand", "name": product.brand } : undefined,
          "offers": {
            "@type": "Offer",
            "priceCurrency": "BRL",
            "price": price,
            "availability": (product.manage_stock === false || (product.stock || 0) > 0) ? "https://schema.org/InStock" : "https://schema.org/OutOfStock",
            "url": typeof window !== 'undefined' ? window.location.href : undefined,
          },
        }}
      />
      <Link to="/" className="inline-flex items-center gap-1.5 text-sm text-txt-secondary hover:text-brand-main mb-4">
        <ArrowLeft className="w-4 h-4" /> Voltar
      </Link>

      {(!product.active || isPreviewParam) && (
        <div className="mb-6 p-4 rounded-2xl bg-amber-50 border-2 border-amber-300 text-amber-950 flex items-center justify-between gap-4 flex-wrap shadow-xs">
          <div className="flex items-center gap-3">
            <span className="px-2.5 py-1 rounded-lg bg-amber-200 text-amber-900 font-bold text-xs uppercase tracking-wider">
              Modo de Pré-visualização
            </span>
            <div className="text-sm">
              {!product.active ? (
                <>
                  <span className="font-semibold text-amber-900">Produto Inativo:</span> Este produto está desativado e <strong>não é exibido na loja pública</strong> nem na página principal.
                </>
              ) : (
                <>
                  <span className="font-semibold text-amber-900">Pré-visualização:</span> Visualizando como administrador (produto ativo na loja).
                </>
              )}
            </div>
          </div>
          <Link
            to={`/backoffice/produtos/${product.product_id}`}
            className="text-xs font-semibold px-3 py-1.5 bg-white border border-amber-300 hover:bg-amber-100 rounded-lg text-amber-900 transition-colors shadow-xs"
          >
            Editar no Admin
          </Link>
        </div>
      )}

      <div ref={containerRef} className="grid md:grid-cols-2 gap-8 rounded-xl border-border p-4 md:p-8 items-start">
        <div
          className="rounded-2xl overflow-hidden md:sticky md:self-start transition-all"
          style={{ top: 'max(96px, calc(50vh - 240px))' }}
          data-testid="product-image-wrap"
        >
          <div className="relative aspect-square flex items-center justify-center bg-gray-50/50 rounded-2xl overflow-hidden">
            {pinnedVariationImg ? (
              <img
                key={pinnedVariationImg}
                src={pinnedVariationImg}
                alt={`${product.name} - ${selectedVariation?.label || ''}`}
                className="w-full h-full object-cover absolute inset-0 transition-opacity duration-300 ease-in-out opacity-100"
                onError={(e) => { e.target.src = PLACEHOLDER; }}
                data-testid="variation-main-image"
              />
            ) : (
              images.map((im, idx) => (
                <img
                  key={idx}
                  src={im}
                  alt={product.name}
                  className={`w-full h-full object-cover absolute inset-0 transition-opacity duration-500 ease-in-out ${
                    idx === activeImageIndex ? 'opacity-100' : 'opacity-0 pointer-events-none'
                  }`}
                  onError={(e) => { e.target.src = PLACEHOLDER; }}
                />
              ))
            )}
            {selectedVariation && (
              <div className="absolute bottom-3 left-3 bg-black/65 backdrop-blur-sm text-white text-xs font-semibold px-3 py-1 rounded-full">
                {variationTypeTitle}: {selectedVariation.label}
              </div>
            )}
          </div>

          {/* Indicadores / Paginação de fotos quando houver mais de 1 foto */}
          {images.length > 1 && (
            <div className="flex items-center justify-center gap-2 mt-4">
              {images.map((im, idx) => (
                <button
                  key={idx}
                  type="button"
                  onClick={() => { setPinnedVariationImg(null); setActiveImageIndex(idx); }}
                  className={`h-2.5 rounded-full transition-all ${
                    !pinnedVariationImg && idx === activeImageIndex
                      ? 'w-7 bg-brand-main shadow-xs'
                      : 'w-2.5 bg-gray-300 hover:bg-gray-400'
                  }`}
                  title={`Foto ${idx + 1}`}
                />
              ))}
            </div>
          )}
        </div>

        <div>
          {product.brand && <Badge variant="brand" className="mb-2">{product.brand}</Badge>}
          <h1 className="font-heading font-black text-2xl md:text-3xl text-txt-primary" data-testid="product-name">{product.name}</h1>
          {/* Iter 61: caracteristicas em toppicos abaixo do nome */}
          {Array.isArray(product.features) && product.features.length > 0 && (
            <ul className="mt-3 space-y-1.5" data-testid="product-features">
              {product.features.map((f, i) => (
                <li key={i} className="flex items-start gap-2 text-sm text-txt-primary">
                  <Check className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
                  <span>{f}</span>
                </li>
              ))}
            </ul>
          )}

          
          {/* Iter 61: descricao rica (HTML se disponivel, senao texto puro) */}
          {product.description_html ? (
            <div
              className="prose prose-sm max-w-none mt-4 text-txt-primary"
              dangerouslySetInnerHTML={{ __html: product.description_html }}
              data-testid="product-description-html"
            />
          ) : (
            <p className="text-sm text-txt-secondary mt-3 leading-relaxed">{product.description}</p>
          )}
          
          {(() => {
            const inst = computeInstallmentDisplay(price, settings);
            if (inst.showInstallments) {
              return (
                <div className="mt-6">
                  <div className="flex items-baseline gap-2 flex-wrap">
                    <span className="font-heading font-black text-3xl md:text-4xl text-txt-primary" data-testid="product-price">
                      {inst.count}x de {formatCurrency(inst.installmentValue)}
                    </span>
                    {inst.interestFree && (
                      <span className="text-lg md:text-xl font-bold text-emerald-700">sem juros</span>
                    )}
                  </div>
                  <div className="mt-1 flex items-baseline gap-2.5 flex-wrap">
                    <span className="text-base font-bold text-txt-secondary">
                      {formatCurrency(price)} {inst.cashLabel}
                    </span>
                    {hasDiscount && <span className="text-sm text-txt-secondary/80 line-through">{formatCurrency(product.price)}</span>}
                    {!hasDiscount && tierApplied && original > price && <span className="text-sm text-txt-secondary/80 line-through">{formatCurrency(original)}</span>}
                  </div>
                </div>
              );
            }
            return (
              <div className="mt-6 flex items-baseline gap-3">
                <span className="font-heading font-black text-4xl text-txt-primary" data-testid="product-price">{formatCurrency(price)}</span>
                {hasDiscount && <span className="text-base text-txt-secondary line-through">{formatCurrency(product.price)}</span>}
                {!hasDiscount && tierApplied && original > price && <span className="text-base text-txt-secondary line-through">{formatCurrency(original)}</span>}
              </div>
            );
          })()}
          {tierApplied && (
            <div className="mt-1 inline-block text-[11px] uppercase tracking-wider bg-brand-light text-brand-main rounded-full px-2.5 py-1 font-bold">
              {tierApplied.label || 'Preço especial para você'}
            </div>
          )}
          {hasDiscount && (
            <div className="text-sm text-emerald-600 font-semibold mt-1">
              Economize {formatCurrency((product.price || 0) - price)}
            </div>
          )}
          {/* Iter 39: preco do clube de beneficios sempre visivel */}
          {typeof product.club_price === 'number' && product.club_price > 0 && product.club_price < price && (
            <div className="mt-3 inline-flex items-center gap-2 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2 text-sm" data-testid="product-club-price">
              <Award className="w-4 h-4 text-emerald-600" />
              <span className="text-txt-secondary">Preço para participante do</span>
              <span className="font-bold text-emerald-700">Clube do Benefícios</span>
              <span className="text-txt-secondary">:</span>
              <span className="font-heading font-black text-emerald-700">{formatCurrency(product.club_price)}</span>
            </div>
          )}
          {canSeeProductPoints(user, settings) && product.points_value > 0 && (
            <div className="mt-2 inline-flex items-center gap-1.5 text-sm font-semibold text-amber-700 bg-amber-50 border border-amber-200 px-3 py-1.5 rounded-lg" data-testid="product-points">
              <Award className="w-4 h-4" />
              Ganhe {formatPointsLabel(product.points_value, settings?.points_visibility_label || 'pontos')} nesta compra
            </div>
          )}

          {/* Seletor de Variações do Produto */}
          {activeVariations.length > 0 && (
            <div className="mt-5 p-3.5 rounded-xl border border-border bg-bg-secondary/30" data-testid="product-variations-selector">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-bold uppercase tracking-wider text-txt-secondary">
                  {variationTypeTitle}:{' '}
                  <strong className="text-txt-primary normal-case text-sm">
                    {selectedVariation?.label || 'Selecione'}
                  </strong>
                </span>
                {selectedVariation?.sku && (
                  <span className="text-[11px] font-mono text-txt-secondary">SKU: {selectedVariation.sku}</span>
                )}
              </div>
              <div className="flex flex-wrap gap-2">
                {activeVariations.map((v) => {
                  const isSel = selectedVariation?.variation_id === v.variation_id;
                  const outOfStock = product.manage_stock !== false && v.stock !== null && v.stock !== undefined && v.stock !== '' && Number(v.stock) <= 0;
                  return (
                    <button
                      key={v.variation_id}
                      type="button"
                      disabled={outOfStock}
                      onClick={() => {
                        setSelectedVariationId(v.variation_id);
                        if (v.image) setPinnedVariationImg(v.image);
                        else setPinnedVariationImg(null);
                      }}
                      className={`group flex items-center gap-2 px-3 py-2 rounded-xl border-2 text-sm font-semibold transition-all ${
                        isSel
                          ? 'border-brand-main bg-brand-light/40 text-txt-primary shadow-xs ring-2 ring-brand-main/20'
                          : 'border-border bg-white text-txt-primary hover:border-brand-main/50'
                      } ${outOfStock ? 'opacity-45 cursor-not-allowed line-through' : 'cursor-pointer'}`}
                      data-testid={`variation-opt-${v.variation_id}`}
                    >
                      {v.image ? (
                        <img src={v.image} alt={v.label} className="w-7 h-7 rounded-md object-cover border border-border shrink-0" />
                      ) : product.variation_type === 'cor' && v.color_hex ? (
                        <span
                          className="w-5 h-5 rounded-full border border-black/15 shrink-0"
                          style={{ backgroundColor: v.color_hex }}
                        />
                      ) : null}
                      <span>{v.label}</span>
                      {v.price && Number(v.price) > 0 && Number(v.price) !== basePrice && (
                        <span className="text-[11px] font-bold text-brand-main">{formatCurrency(v.price)}</span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="mt-6 flex items-center gap-4">
            <div className="flex items-center border border-border rounded-lg">
              <button onClick={() => setQty(Math.max(1, qty - 1))} className="w-10 h-11 flex items-center justify-center hover:bg-bg-secondary" data-testid="qty-minus">
                <Minus className="w-4 h-4" />
              </button>
              <span className="w-10 text-center font-semibold" data-testid="qty-value">{qty}</span>
              <button
                onClick={() => setQty(product.manage_stock === false ? Math.min(99, qty + 1) : Math.min(effStock, qty + 1))}
                className="w-10 h-11 flex items-center justify-center hover:bg-bg-secondary"
                data-testid="qty-plus"
              >
                <Plus className="w-4 h-4" />
              </button>
            </div>
            <span className="text-xs text-txt-secondary">
              {product.manage_stock === false ? 'Em estoque' : (effStock > 0 ? `${effStock} em estoque` : 'Sem estoque')}
            </span>
          </div>

          {/* Iter 61: combo pricing selector */}
          {Array.isArray(product.combo_pricing) && product.combo_pricing.length > 0 && (
            <div className="mt-4 grid grid-cols-2 md:grid-cols-3 gap-2" data-testid="combo-selector">
              {[{ qty: 1, price: price * 1, label: '1 un.', off: 0, unit: price, days: product.consumption_days || null }, ...product.combo_pricing.map(c => ({
                qty: c.qty, price: c.price, label: `${c.qty} un.`, off: c.discount_pct || 0, unit: (c.price / c.qty), days: c.days || null,
              }))].map((opt, idx) => {
                const active = qty === opt.qty;
                return (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => setQty(product.manage_stock === false ? opt.qty : Math.min(product.stock, opt.qty))}
                    className={`text-left rounded-lg border-2 px-3 py-2.5 transition ${active ? 'border-brand-main bg-brand-light/60' : 'border-border hover:border-brand-main/40'}`}
                    data-testid={`combo-opt-${opt.qty}`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="text-sm font-bold text-txt-primary">
                        {opt.label}
                        {opt.days ? <span className="ml-1 text-xs text-txt-secondary font-normal">({opt.days} dias)</span> : null}
                      </div>
                      {opt.off > 0 && <Badge variant="danger" className="text-[10px]">-{opt.off}%</Badge>}
                    </div>
                    <div className="text-xs text-txt-secondary mt-0.5">{formatCurrency(opt.unit)} / un.</div>
                    <div className="text-sm font-heading font-black text-brand-main">{formatCurrency(opt.price)}</div>
                  </button>
                );
              })}
            </div>
          )}

          {/* Iter 42i: feedback de frete gratis baseado no subtotal hipotetico (carrinho atual + este produto) */}
          {(() => {
            const hypoSubtotal = (cart?.subtotal || 0) + (price * qty);
            const fs = evaluateFreeShipping(settings, user, hypoSubtotal);
            if (!fs.applies && (!fs.threshold || fs.threshold <= 0)) return null;
            return (
              <div className="mt-3" data-testid="product-free-shipping-feedback">
                <FreeShippingProgress
                  subtotal={hypoSubtotal}
                  threshold={fs.threshold || 0}
                  remaining={fs.remaining || 0}
                  applies={fs.applies}
                  label={settings?.free_shipping_label || 'Frete grátis'}
                  mini
                />
              </div>
            );
          })()}

          <div className="mt-6 grid grid-cols-2 gap-3">
            <Button
              variant="outline"
              onClick={addToCart}
              loading={adding}
              disabled={!product.active || (product.manage_stock !== false && effStock <= 0)}
              data-testid="add-cart-btn"
            >
              <ShoppingCart className="w-4 h-4" /> {!product.active ? 'Produto inativo' : 'Adicionar'}
            </Button>
            <Button
              onClick={buyNow}
              loading={adding}
              disabled={!product.active || (product.manage_stock !== false && effStock <= 0)}
              data-testid="buy-now-btn"
            >
              {!product.active ? 'Indisponível (Inativo)' : 'Comprar agora'}
            </Button>
          </div>
			
          {/* Iter 61: Comprar pelo WhatsApp */}
          {product.active && settings?.whatsapp?.enabled && settings?.whatsapp?.number && (() => {
            const rawNum = String(settings.whatsapp.number || '').replace(/\D/g, '');
            const publicUrl = typeof window !== 'undefined' ? window.location.href : '';
            const tpl = settings.whatsapp.message_template || 'Olá! Tenho interesse no produto *{product_name}* — R$ {product_price}.\nLink: {product_url}';
            const linePrice = (product.combo_pricing || []).find(c => Number(c.qty) === Number(qty));
            const shownPrice = linePrice ? linePrice.price : (price * qty);
            const msg = tpl
              .replace(/\{product_name\}/g, product.name || '')
              .replace(/\{product_price\}/g, shownPrice.toFixed(2).replace('.', ','))
              .replace(/\{quantity\}/g, String(qty))
              .replace(/\{product_url\}/g, publicUrl);
            const href = `https://wa.me/${rawNum}?text=${encodeURIComponent(msg)}`;
            return (
               
			  
			  <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-3 flex items-center justify-center gap-2 w-full font-bold py-3 transition"
                data-testid="whatsapp-buy-btn"
              >
                Ou se preferir <svg width="20" height="20" viewBox="0 0 32 32" aria-hidden="true"><path fill="#25D366" d="M16 0a16 16 0 00-13.66 24.41L0 32l7.78-2.3A16 16 0 1016 0z"></path><path fill="#fff" d="M23.6 19.27c-.39-.2-2.3-1.13-2.66-1.26-.36-.13-.62-.2-.88.2-.26.39-1.01 1.26-1.24 1.52-.23.26-.46.29-.85.1-2.32-1.16-3.84-2.07-5.37-4.69-.4-.7.4-.64 1.16-2.13.13-.26.06-.49-.03-.68-.1-.2-.88-2.12-1.2-2.9-.32-.76-.64-.66-.88-.67h-.75c-.26 0-.68.1-1.04.49-.36.39-1.36 1.33-1.36 3.24s1.4 3.76 1.59 4.02c.2.26 2.74 4.18 6.64 5.86.93.4 1.65.64 2.21.82.93.3 1.78.25 2.45.15.75-.11 2.3-.94 2.62-1.84.32-.91.32-1.68.23-1.84-.1-.16-.36-.26-.75-.46z"></path></svg> Compre pelo WhatsApp
              </a>
            );
          })()}
		  
		  {/* Iter 68: Itens inclusos no Kit */}
          {product.is_kit && Array.isArray(product.kit_items) && product.kit_items.length > 0 && (
            <div className="mt-4 p-4 rounded-xl bg-orange-50/70 border border-orange-200" data-testid="kit-items-list">
              <div className="text-xs font-bold uppercase tracking-wider text-orange-950 flex items-center gap-1.5 mb-2.5">
                <Package className="w-4 h-4 text-brand-main" />
                Este Kit inclui ({product.kit_items.length} {product.kit_items.length === 1 ? 'item' : 'itens'}):
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {product.kit_items.map((kItem, ki) => (
                  <div key={ki} className="flex items-center gap-2.5 p-2 bg-white rounded-lg border border-orange-100 text-xs shadow-2xs">
                    {kItem.image && (
                      <img src={kItem.image} alt={kItem.name} className="w-10 h-10 rounded-md object-cover shrink-0 border border-gray-100" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="font-semibold text-gray-900 truncate" title={kItem.name}>{kItem.name}</div>
                      <div className="text-txt-secondary text-[11px] flex items-center gap-2 mt-0.5">
                        <span className="font-bold text-orange-800">{kItem.quantity} un</span>
                        {kItem.sku && <span className="font-mono text-gray-400">SKU: {kItem.sku}</span>}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Barra de Benefícios da Loja */}
          <TrustBar variant="compact" />

          {/* Iter 61: campos personalizados (quadros) */}
          {Array.isArray(product.custom_fields) && product.custom_fields.length > 0 && (
            <div className="mt-6 space-y-3" data-testid="product-custom-fields">
              {product.custom_fields.map((cf, i) => (
                <div key={i} className="bg-bg-secondary border border-border rounded-lg p-3">
                  {cf.title && <div className="font-bold text-sm text-txt-primary mb-0.5">{cf.title}</div>}
                  {cf.text && <div className="text-sm text-txt-secondary whitespace-pre-line">{cf.text}</div>}
                </div>
              ))}
            </div>
          )}

          
        </div>
      </div>

      {/* SEÇÃO DE REVIEWS (Avaliações dos Compradores) */}
      <section className="mt-12 bg-white rounded-2xl border border-border p-6 md:p-8 shadow-xs" data-testid="product-reviews-section">
        <div className="flex items-center justify-between flex-wrap gap-4 mb-6">
          <div>
            <h2 className="font-heading font-black text-2xl text-txt-primary flex items-center gap-2.5">
              Reviews
              {reviewsData.count > 0 && (
                <span className="text-xs font-semibold text-txt-secondary bg-gray-100 px-2.5 py-0.5 rounded-full">
                  {reviewsData.count}
                </span>
              )}
            </h2>
            {reviewsData.count > 0 ? (
              <div className="flex items-center gap-2.5 mt-1.5">
                <div className="flex text-amber-400">
                  {[1, 2, 3, 4, 5].map((s) => (
                    <Star
                      key={s}
                      className={`w-4 h-4 ${
                        s <= Math.round(reviewsData.average)
                          ? 'fill-amber-400 text-amber-400'
                          : 'text-gray-300'
                      }`}
                    />
                  ))}
                </div>
                <span className="font-bold text-sm text-txt-primary">{reviewsData.average.toFixed(1)}</span>
                <span className="text-xs text-txt-secondary">com base em {reviewsData.count} avaliação{reviewsData.count > 1 ? 'ões' : ''} de compradores verificados</span>
              </div>
            ) : (
              <p className="text-xs text-txt-secondary mt-1">Avaliações exclusivas de clientes que compraram este produto.</p>
            )}
          </div>
        </div>

        {reviewsData.reviews.length === 0 ? (
          <div className="text-center py-10 bg-gray-50/70 rounded-xl border border-dashed border-gray-200">
            <Star className="w-8 h-8 text-gray-300 mx-auto mb-2" />
            <p className="text-sm text-txt-secondary font-medium">Ainda não há avaliações publicadas para este produto.</p>
            <p className="text-xs text-gray-400 mt-0.5">As avaliações são enviadas exclusivamente por clientes que compraram este item.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {reviewsData.reviews.map((rev) => (
              <div
                key={rev.review_id}
                className="bg-white border border-gray-200 rounded-2xl p-5 shadow-xs flex flex-col justify-between hover:border-gray-300 transition"
              >
                <div>
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <span className="font-bold text-sm text-gray-900">{rev.user_name}</span>
                    <span className="text-xs text-gray-400">{formatDate(rev.created_at)}</span>
                  </div>
                  <div className="flex items-center gap-0.5 mb-3">
                    {[1, 2, 3, 4, 5].map((s) => (
                      <Star
                        key={s}
                        className={`w-4 h-4 ${
                          s <= rev.rating ? 'text-amber-400 fill-amber-400' : 'text-gray-200'
                        }`}
                      />
                    ))}
                  </div>
                  <p className="text-sm text-gray-700 leading-relaxed italic">
                    "{rev.comment}"
                  </p>
                </div>
                {rev.verified_purchase && (
                  <div className="mt-4 pt-2.5 border-t border-gray-100 flex items-center gap-1.5 text-[11px] text-emerald-600 font-semibold">
                    <Check className="w-3.5 h-3.5" /> Compra verificada
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {related.length > 0 && (
        <section className="mt-10">
          <h2 className="font-heading font-black text-xl text-txt-primary mb-4">Produtos relacionados</h2>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {related.map(p => <ProductCard key={p.product_id} product={p} />)}
          </div>
        </section>
      )}
    </div>
  );
}
