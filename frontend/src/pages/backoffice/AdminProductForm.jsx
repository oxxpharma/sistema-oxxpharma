import React, { useEffect, useState, useCallback } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { api } from '../../lib/api';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import { Plus, Trash2, Upload, Loader2, ArrowLeft, Save, GripVertical, PlusCircle, Eye, Package } from 'lucide-react';
import { toast } from 'sonner';
import RichTextEditor from '../../components/admin/RichTextEditor';
import SEOFormFields from '../../components/admin/SEOFormFields';
import { optimizeImageFile } from '../../lib/imageOptimizer';

const emptyForm = {
  name: '', description: '', description_html: '', price: 0, discount_price: null,
  category: '', categories: [], subcategory: '', subcategories: [], images: [], stock: 0,
  manage_stock: true,
  active: true, featured: false, brand: '', points_value: 0,
  weight: null, length_cm: null, width_cm: null, height_cm: null,
  pricing_tiers: [],
  sku: '', ean: '',
  price_by_tenant: {},
  consumption_days: null,
  features: [],
  custom_fields: [],
  combo_pricing: [],
  slug: '', seo_title: '', seo_description: '', seo_keywords: '', canonical_url: '',
  is_kit: false,
  kit_items: [],
  variation_type: '',
  variation_type_label: '',
  variations: [],
};

export default function AdminProductForm() {
  const nav = useNavigate();
  const { productId } = useParams();
  const isEdit = !!productId;

  const [form, setForm] = useState(emptyForm);
  const [categories, setCategories] = useState([]);
  const [subcategories, setSubcategories] = useState([]);
  const [userCats, setUserCats] = useState([]);
  const [availableProducts, setAvailableProducts] = useState([]);
  const [fieldTemplates, setFieldTemplates] = useState([]);
  const [showTplManage, setShowTplManage] = useState(false);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [loading, setLoading] = useState(true);

  // Reset form to clean state (used after "Salvar e adicionar novo")
  const resetForm = useCallback(() => {
    setForm({ ...emptyForm, category: categories?.[0]?.name || '' });
    if (typeof window !== 'undefined') window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [categories]);

  const loadRefs = useCallback(async () => {
    const [c, sc, uc, tpls, prods] = await Promise.all([
      api.get('/api/admin/categories').catch(() => api.get('/api/categories')),
      api.get('/api/admin/subcategories').catch(() => ({ subcategories: [] })),
      api.get('/api/admin/user-categories').catch(() => ({ categories: [] })),
      api.get('/api/admin/product-field-templates').catch(() => ({ templates: [] })),
      api.get('/api/admin/products?limit=500').catch(() => api.get('/api/products?limit=500')).catch(() => ({ products: [] })),
    ]);
    setCategories(c.categories || []);
    setSubcategories(sc.subcategories || []);
    setUserCats(uc.categories || []);
    setFieldTemplates(tpls.templates || []);
    setAvailableProducts(prods.products || []);
    return c.categories || [];
  }, []);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const cats = await loadRefs();
        if (isEdit) {
          let prod = null;
          try {
            prod = await api.get(`/api/admin/products/${productId}`);
          } catch { /* fallback below */ }
          if (!prod) {
            const p = await api.get('/api/admin/products?limit=200');
            prod = (p.products || []).find(x => x.product_id === productId);
          }
          if (prod) {
            setForm({
              name: prod.name, description: prod.description, description_html: prod.description_html || '',
              price: prod.price, discount_price: prod.discount_price,
              category: prod.category,
              categories: Array.isArray(prod.categories) ? prod.categories : [],
              subcategory: prod.subcategory || '',
              subcategories: Array.isArray(prod.subcategories) ? prod.subcategories : [],
              images: prod.images || [],
              stock: prod.stock,
              manage_stock: prod.manage_stock !== false,
              active: prod.active, featured: prod.featured,
              brand: prod.brand || '', points_value: prod.points_value || 0,
              weight: prod.weight ?? null, length_cm: prod.length_cm ?? null,
              width_cm: prod.width_cm ?? null, height_cm: prod.height_cm ?? null,
              pricing_tiers: Array.isArray(prod.pricing_tiers) ? prod.pricing_tiers : [],
              sku: prod.sku || '', ean: prod.ean || '',
              price_by_tenant: prod.price_by_tenant || {},
              consumption_days: prod.consumption_days ?? null,
              features: Array.isArray(prod.features) ? prod.features : [],
              custom_fields: Array.isArray(prod.custom_fields) ? prod.custom_fields : [],
              combo_pricing: Array.isArray(prod.combo_pricing) ? prod.combo_pricing : [],
              slug: prod.slug || '',
              seo_title: prod.seo_title || '',
              seo_description: prod.seo_description || '',
              seo_keywords: prod.seo_keywords || '',
              canonical_url: prod.canonical_url || '',
              is_kit: !!prod.is_kit,
              kit_items: Array.isArray(prod.kit_items) ? prod.kit_items : [],
              variation_type: prod.variation_type || '',
              variation_type_label: prod.variation_type_label || '',
              variations: Array.isArray(prod.variations) ? prod.variations : [],
            });
          } else {
            toast.error('Produto nao encontrado');
            nav('/backoffice/produtos');
          }
        } else {
          setForm(f => ({ ...f, category: cats?.[0]?.name || '' }));
        }
      } finally { setLoading(false); }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [productId]);

  const uploadImage = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) { toast.error('Imagem deve ter no máx 10MB'); return; }
    setUploading(true);
    try {
      const opt = await optimizeImageFile(file, { maxWidth: 1200, maxHeight: 1200, quality: 0.84 });
      setForm(f => ({ ...f, images: [...(f.images || []), opt.dataUrl] }));
      toast.success(`Foto adicionada e otimizada em ${opt.savedPercent}% (WebP: ${opt.readableOptimized})`);
    } catch (err) {
      toast.error('Falha ao processar imagem');
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const removeImage = (i) => setForm(f => ({ ...f, images: f.images.filter((_, idx) => idx !== i) }));

  const buildPayload = () => {
    const tiers = (form.pricing_tiers || [])
      .filter(t => t && (t.price > 0))
      .filter(t => t.type !== 'category' || t.user_category_id)
      .filter(t => t.type !== 'network' || t.network_type)
      .map(t => ({ type: t.type, user_category_id: t.user_category_id || null, network_type: t.network_type || null, price: parseFloat(t.price) || 0, label: t.label || '' }));
    return {
      ...form,
      price: parseFloat(form.price),
      discount_price: form.discount_price ? parseFloat(form.discount_price) : null,
      stock: form.manage_stock !== false ? (parseInt(form.stock, 10) || 0) : 0,
      manage_stock: form.manage_stock !== false,
      points_value: parseFloat(form.points_value || 0),
      pricing_tiers: tiers,
      sku: form.sku?.trim() || null,
      ean: form.ean?.trim() || null,
      price_by_tenant: Object.fromEntries(
        Object.entries(form.price_by_tenant || {})
          .map(([k, v]) => [k, parseFloat(v) || 0])
          .filter(([, v]) => v > 0)
      ),
      consumption_days: form.consumption_days ? parseInt(form.consumption_days, 10) : null,
      features: (form.features || []).map(f => String(f || '').trim()).filter(Boolean),
      custom_fields: (form.custom_fields || [])
        .map(f => ({ title: String(f.title || '').trim(), text: String(f.text || '').trim() }))
        .filter(f => f.title || f.text),
      combo_pricing: (form.combo_pricing || [])
        .map(c => ({
          qty: parseInt(c.qty, 10) || 0,
          price: parseFloat(c.price) || 0,
          discount_pct: parseFloat(c.discount_pct) || 0,
          days: c.days ? parseInt(c.days, 10) : null,
        }))
        .filter(c => c.qty > 0 && c.price > 0)
        .sort((a, b) => a.qty - b.qty),
      category: (Array.isArray(form.categories) && form.categories.length > 0)
        ? (categories.find(c => c.category_id === form.categories[0])?.name || form.category || '')
        : (form.category || ''),
      subcategory: (Array.isArray(form.subcategories) && form.subcategories.length > 0)
        ? (subcategories.find(sc => sc.subcategory_id === form.subcategories[0])?.name || form.subcategory || '')
        : (form.subcategory || ''),
      categories: Array.isArray(form.categories) ? form.categories : [],
      subcategories: Array.isArray(form.subcategories) ? form.subcategories : [],
      is_kit: !!form.is_kit,
      kit_items: form.is_kit
        ? (form.kit_items || [])
            .filter(it => it && it.product_id)
            .map(it => ({
              product_id: it.product_id,
              name: String(it.name || '').trim(),
              sku: String(it.sku || '').trim(),
              quantity: Math.max(1, parseInt(it.quantity, 10) || 1),
              image: it.image || '',
              price: parseFloat(it.price) || 0,
            }))
        : [],
      variation_type: form.variation_type || null,
      variation_type_label: (form.variation_type_label || '').trim() || null,
      variations: form.variation_type
        ? (form.variations || [])
            .filter(v => v && String(v.label || '').trim())
            .map(v => ({
              variation_id: v.variation_id || undefined,
              label: String(v.label || '').trim(),
              color_hex: v.color_hex || null,
              image: v.image || null,
              sku: String(v.sku || '').trim() || null,
              price: v.price !== '' && v.price !== null && v.price !== undefined && parseFloat(v.price) > 0 ? parseFloat(v.price) : null,
              stock: v.stock !== '' && v.stock !== null && v.stock !== undefined ? Math.max(0, parseInt(v.stock, 10) || 0) : null,
              active: v.active !== false,
            }))
        : [],
    };
  };

  const save = async ({ addAnother = false } = {}) => {
    setSaving(true);
    try {
      const payload = buildPayload();
      if (isEdit) await api.put(`/api/admin/products/${productId}`, payload);
      else await api.post('/api/admin/products', payload);
      toast.success(isEdit ? 'Produto atualizado' : 'Produto criado');
      if (addAnother && !isEdit) {
        resetForm();
      } else {
        nav('/backoffice/produtos');
      }
    } catch (err) { toast.error(err.message); }
    finally { setSaving(false); }
  };

  const handleSubmit = (e) => { e.preventDefault(); save({ addAnother: false }); };

  if (loading) return <div className="p-10 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>;

  return (
    <div data-testid="admin-product-form-page" className="max-w-5xl mx-auto pb-24">
      {/* Header sticky */}
      <div className="sticky top-0 bg-bg-primary z-20 pb-4 -mx-4 px-4 md:mx-0 md:px-0 mb-6 border-b border-border">
        <div className="flex items-center justify-between flex-wrap gap-3 pt-2">
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => nav('/backoffice/produtos')} className="p-2 hover:bg-bg-secondary rounded-lg" data-testid="back-btn"><ArrowLeft className="w-5 h-5" /></button>
            <h1 className="font-heading font-black text-2xl md:text-3xl text-txt-primary">{isEdit ? 'Editar produto' : 'Novo produto'}</h1>
          </div>
          <div className="flex gap-2 flex-wrap items-center">
            <Button type="button" variant="ghost" onClick={() => nav('/backoffice/produtos')} data-testid="cancel-btn">Cancelar</Button>
            {isEdit && (
              <a
                href={`/produto/${form.slug || productId}?preview=true`}
                target="_blank"
                rel="noreferrer"
                className="h-10 px-3.5 rounded-xl border border-gray-300 bg-white hover:bg-sky-50 hover:text-sky-700 hover:border-sky-300 text-gray-700 text-sm font-semibold inline-flex items-center gap-2 transition-colors shadow-xs"
                title="Pré-visualizar produto na loja (abre em nova aba)"
                data-testid="preview-product-btn"
              >
                <Eye className="w-4 h-4 text-sky-600" /> Pré-visualizar
              </a>
            )}
            {!isEdit && (
              <Button type="button" variant="outline" loading={saving} onClick={() => save({ addAnother: true })} data-testid="save-and-add-btn">
                <PlusCircle className="w-4 h-4" /> Salvar e adicionar novo
              </Button>
            )}
            <Button type="button" loading={saving} onClick={() => save({ addAnother: false })} data-testid="save-product-btn">
              <Save className="w-4 h-4" /> Salvar
            </Button>
          </div>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4 bg-bg-primary" data-testid="product-form">
        <Input label="Nome*" required value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} />

        <div>
          <label className="text-sm font-bold text-txt-secondary block mb-1.5">Descrição*</label>
          <RichTextEditor
            value={form.description_html || form.description || ''}
            onChange={(html) => {
              const text = html.replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
              setForm({ ...form, description_html: html, description: text || html });
            }}
            minHeight={340}
          />
        </div>

        <div className="border border-border rounded-lg p-4 bg-bg-secondary/40">
          <div className="flex items-center justify-between mb-2">
            <div>
              <div className="font-bold text-sm">Características</div>
              <div className="text-xs text-txt-secondary">Aparecem em tópicos abaixo do nome do produto na página.</div>
            </div>
            <Button type="button" size="sm" variant="outline" onClick={() => setForm({ ...form, features: [...(form.features || []), ''] })} data-testid="add-feature-btn">
              <Plus className="w-3 h-3" /> Item
            </Button>
          </div>
          {(form.features || []).length === 0 && <div className="text-xs text-txt-secondary py-2">Nenhum item ainda.</div>}
          <div className="space-y-2">
            {(form.features || []).map((feat, idx) => (
              <div key={idx} className="flex items-center gap-2">
                <GripVertical className="w-4 h-4 text-txt-secondary shrink-0" />
                <input type="text" value={feat}
                  onChange={(e) => { const arr = [...form.features]; arr[idx] = e.target.value; setForm({ ...form, features: arr }); }}
                  placeholder="Ex: Fórmula 100% natural"
                  className="flex-1 px-3 py-2 border border-border rounded text-sm"
                  data-testid={`feature-input-${idx}`} />
                <button type="button" className="p-1.5 text-red-600 hover:bg-red-50 rounded" onClick={() => setForm({ ...form, features: form.features.filter((_, i) => i !== idx) })}>
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="border border-border rounded-lg p-4 bg-bg-secondary/40">
          <div className="flex items-center justify-between mb-2 flex-wrap gap-2">
            <div>
              <div className="font-bold text-sm">Campos personalizados</div>
              <div className="text-xs text-txt-secondary">Quadros com Título + Texto abaixo do botão de compra.</div>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <select className="px-2 py-1.5 border border-border rounded text-xs"
                onChange={(e) => {
                  const tpl = fieldTemplates.find(t => t.template_id === e.target.value);
                  if (tpl) {
                    // Iter 66: aplica APENAS os titulos — nao copia o texto do produto anterior
                    const titlesOnly = (tpl.fields || []).map(f => ({ title: f.title || '', text: '' }));
                    setForm({ ...form, custom_fields: [...(form.custom_fields || []), ...titlesOnly] });
                    toast.success(`Template "${tpl.name}" aplicado (só títulos)`);
                  }
                  e.target.value = '';
                }} data-testid="apply-tpl-select">
                <option value="">Aplicar template…</option>
                {fieldTemplates.map(t => <option key={t.template_id} value={t.template_id}>{t.name}</option>)}
              </select>
              <Button type="button" size="sm" variant="outline" onClick={async () => {
                if (!(form.custom_fields || []).length) { toast.error('Adicione ao menos um campo antes de salvar.'); return; }
                const name = window.prompt('Nome do template:');
                if (!name) return;
                try {
                  await api.post('/api/admin/product-field-templates', { name, fields: form.custom_fields });
                  toast.success('Template salvo');
                  const r = await api.get('/api/admin/product-field-templates');
                  setFieldTemplates(r.templates || []);
                } catch (err) { toast.error(err.message); }
              }} data-testid="save-tpl-btn">
                <Save className="w-3 h-3" /> Salvar template
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setShowTplManage(true)} data-testid="manage-tpl-btn" disabled={!fieldTemplates.length}>
                Gerenciar
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={() => setForm({ ...form, custom_fields: [...(form.custom_fields || []), { title: '', text: '' }] })} data-testid="add-custom-field-btn">
                <Plus className="w-3 h-3" /> Campo
              </Button>
            </div>
          </div>
          {(form.custom_fields || []).length === 0 && <div className="text-xs text-txt-secondary py-2">Nenhum campo ainda.</div>}
          <div className="space-y-2">
            {(form.custom_fields || []).map((f, idx) => (
              <div key={idx} className="bg-white border border-border rounded p-3 space-y-2">
                <div className="flex items-center gap-2">
                  <input type="text" value={f.title || ''} placeholder="Título (ex: Envio rápido)"
                    onChange={e => { const arr = [...form.custom_fields]; arr[idx] = { ...arr[idx], title: e.target.value }; setForm({ ...form, custom_fields: arr }); }}
                    className="flex-1 px-3 py-2 border border-border rounded text-sm font-semibold" data-testid={`cf-title-${idx}`} />
                  <button type="button" className="p-1.5 text-red-600 hover:bg-red-50 rounded" onClick={() => setForm({ ...form, custom_fields: form.custom_fields.filter((_, i) => i !== idx) })}>
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
                <textarea value={f.text || ''} rows={2} placeholder="Texto explicativo…"
                  onChange={e => { const arr = [...form.custom_fields]; arr[idx] = { ...arr[idx], text: e.target.value }; setForm({ ...form, custom_fields: arr }); }}
                  className="w-full px-3 py-2 border border-border rounded text-sm" data-testid={`cf-text-${idx}`} />
              </div>
            ))}
          </div>
        </div>

        <div className="border border-border rounded-lg p-4 bg-bg-secondary/40">
          <div className="flex items-center justify-between mb-2">
            <div>
              <div className="font-bold text-sm">Combo de quantidade</div>
              <div className="text-xs text-txt-secondary">Preços especiais quando o cliente compra múltiplas unidades. Substitui outros descontos (cupom/pontos desabilitam o combo).</div>
            </div>
            <Button type="button" size="sm" variant="outline" onClick={() => setForm({ ...form, combo_pricing: [...(form.combo_pricing || []), { qty: (form.combo_pricing?.length || 0) + 2, price: 0, discount_pct: 0, days: null }] })} data-testid="add-combo-btn">
              <Plus className="w-3 h-3" /> Combo
            </Button>
          </div>
          {(form.combo_pricing || []).length === 0 && <div className="text-xs text-txt-secondary py-2">Nenhum combo. O preço unitário se aplica a qualquer quantidade.</div>}
          <div className="space-y-2">
            {(form.combo_pricing || []).map((c, idx) => (
              <div key={idx} className="grid grid-cols-12 gap-2 bg-white border border-border rounded p-2 items-center">
                <div className="col-span-2">
                  <label className="text-xs text-txt-secondary">Qtd.</label>
                  <input type="number" min="2" value={c.qty || ''} onChange={e => { const arr=[...form.combo_pricing]; arr[idx]={...arr[idx], qty: e.target.value}; setForm({...form, combo_pricing: arr}); }} className="w-full px-2 py-1 border border-border rounded text-sm" data-testid={`combo-qty-${idx}`} />
                </div>
                <div className="col-span-4">
                  <label className="text-xs text-txt-secondary">Preço TOTAL (R$)</label>
                  <input type="number" step="0.01" value={c.price || ''} onChange={e => { const arr=[...form.combo_pricing]; arr[idx]={...arr[idx], price: e.target.value}; setForm({...form, combo_pricing: arr}); }} className="w-full px-2 py-1 border border-border rounded text-sm" data-testid={`combo-price-${idx}`} />
                </div>
                <div className="col-span-2">
                  <label className="text-xs text-txt-secondary">% off</label>
                  <input type="number" step="1" value={c.discount_pct || ''} onChange={e => { const arr=[...form.combo_pricing]; arr[idx]={...arr[idx], discount_pct: e.target.value}; setForm({...form, combo_pricing: arr}); }} className="w-full px-2 py-1 border border-border rounded text-sm" data-testid={`combo-off-${idx}`} />
                </div>
                <div className="col-span-3">
                  <label className="text-xs text-txt-secondary">Dura (dias)</label>
                  <input type="number" min="1" value={c.days || ''} onChange={e => { const arr=[...form.combo_pricing]; arr[idx]={...arr[idx], days: e.target.value}; setForm({...form, combo_pricing: arr}); }} className="w-full px-2 py-1 border border-border rounded text-sm" placeholder="Ex: 60" data-testid={`combo-days-${idx}`} />
                </div>
                <div className="col-span-1 flex justify-end pt-4">
                  <button type="button" className="p-1.5 text-red-600 hover:bg-red-50 rounded" onClick={() => setForm({ ...form, combo_pricing: form.combo_pricing.filter((_, i) => i !== idx) })}>
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-sm font-bold text-txt-secondary block mb-1">Categorias*</label>
            <div className="max-h-40 overflow-y-auto border border-border rounded-lg p-2 space-y-1 bg-white">
              {categories.map(c => {
                const ids = Array.isArray(form.categories) ? form.categories : [];
                const checked = ids.includes(c.category_id);
                return (
                  <label key={c.category_id} className="flex items-center gap-2 text-sm cursor-pointer hover:bg-bg-secondary/50 rounded px-1 py-0.5">
                    <input type="checkbox" checked={checked}
                      onChange={() => {
                        const next = checked ? ids.filter(x => x !== c.category_id) : [...ids, c.category_id];
                        const primaryName = next.length ? (categories.find(cc => cc.category_id === next[0])?.name || form.category) : '';
                        setForm({ ...form, categories: next, category: primaryName });
                      }}
                      data-testid={`cat-check-${c.category_id}`} />
                    <span>{c.name}</span>
                  </label>
                );
              })}
            </div>
          </div>
          <div>
            <label className="text-sm font-bold text-txt-secondary block mb-1">Subcategorias</label>
            <div className="max-h-40 overflow-y-auto border border-border rounded-lg p-2 space-y-1 bg-white">
              {subcategories.length === 0 && <div className="text-xs text-txt-secondary py-2">Nenhuma subcategoria cadastrada.</div>}
              {subcategories.map(sc => {
                const ids = Array.isArray(form.subcategories) ? form.subcategories : [];
                const checked = ids.includes(sc.subcategory_id);
                return (
                  <label key={sc.subcategory_id} className="flex items-center gap-2 text-sm cursor-pointer hover:bg-bg-secondary/50 rounded px-1 py-0.5">
                    <input type="checkbox" checked={checked}
                      onChange={() => {
                        const next = checked ? ids.filter(x => x !== sc.subcategory_id) : [...ids, sc.subcategory_id];
                        const primaryName = next.length ? (subcategories.find(ss => ss.subcategory_id === next[0])?.name || '') : '';
                        setForm({ ...form, subcategories: next, subcategory: primaryName });
                      }}
                      data-testid={`subcat-check-${sc.subcategory_id}`} />
                    <span>{sc.name}</span>
                  </label>
                );
              })}
            </div>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          <Input label="Marca" value={form.brand} onChange={e => setForm({ ...form, brand: e.target.value })} />
          <Input label="Tempo de consumo (dias)" type="number" min="0" value={form.consumption_days ?? ''} onChange={e => setForm({ ...form, consumption_days: e.target.value })} placeholder="Ex: 30" data-testid="prod-consumption" />
          <div />
        </div>
        <div className="grid grid-cols-3 gap-3">
          <Input label="Preço*" type="number" step="0.01" required value={form.price} onChange={e => setForm({ ...form, price: e.target.value })} />
          <Input label="Preço promocional" type="number" step="0.01" value={form.discount_price || ''} onChange={e => setForm({ ...form, discount_price: e.target.value || null })} />
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label className="block text-sm font-medium text-txt-primary">Estoque</label>
              <label className="inline-flex items-center gap-1.5 text-xs text-txt-muted cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={form.manage_stock !== false}
                  onChange={e => setForm({ ...form, manage_stock: e.target.checked })}
                  className="rounded text-brand-main focus:ring-brand-main h-3.5 w-3.5"
                  data-testid="toggle-manage-stock"
                />
                <span className="font-medium text-txt-secondary">Controlar estoque</span>
              </label>
            </div>
            {form.manage_stock !== false ? (
              <Input
                type="number"
                min="0"
                required
                value={form.stock}
                onChange={e => setForm({ ...form, stock: e.target.value })}
                placeholder="Ex: 100"
                data-testid="input-stock"
              />
            ) : (
              <div className="h-11 px-4 bg-blue-50/80 border border-blue-200 rounded-lg flex items-center justify-between text-xs text-blue-800">
                <span className="font-semibold flex items-center gap-2">
                  <span className="inline-block w-2 h-2 rounded-full bg-blue-500 animate-pulse" />
                  Desativado · Venda Ilimitada
                </span>
                <span className="text-[11px] text-blue-600 bg-blue-100 px-2 py-0.5 rounded font-medium">Sem controle</span>
              </div>
            )}
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3">
          <Input label="Pontos por unidade" type="number" step="0.01" value={form.points_value} onChange={e => setForm({ ...form, points_value: e.target.value })} placeholder="Ex: 10" />
        </div>

        {/* Iter 68: Configuração de Kit de Produtos */}
        <div className={`border-2 rounded-xl p-4 md:p-5 transition-all ${form.is_kit ? 'border-orange-500 bg-orange-50/20' : 'border-border bg-bg-secondary/40'}`}>
          <div className="flex items-start justify-between flex-wrap gap-3">
            <div className="flex items-start gap-3">
              <div className={`p-2.5 rounded-lg shrink-0 ${form.is_kit ? 'bg-orange-500 text-white shadow-sm' : 'bg-gray-200 text-gray-600'}`}>
                <Package className="w-5 h-5" />
              </div>
              <div>
                <label className="text-base font-bold text-txt-primary flex items-center gap-2.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={!!form.is_kit}
                    onChange={e => {
                      const checked = e.target.checked;
                      setForm(f => ({
                        ...f,
                        is_kit: checked,
                        kit_items: checked && (!f.kit_items || f.kit_items.length === 0)
                          ? [{ product_id: '', name: '', sku: '', quantity: 1, image: '', price: 0 }]
                          : (f.kit_items || [])
                      }));
                    }}
                    className="w-5 h-5 text-orange-600 rounded border-gray-300 focus:ring-orange-500 cursor-pointer"
                    data-testid="is-kit-checkbox"
                  />
                  <span>Este produto é um Kit de Produtos</span>
                </label>
                <p className="text-xs text-txt-secondary mt-1 max-w-2xl leading-relaxed">
                  Marque se este item for um kit/conjunto composto por múltiplos produtos da loja. Você selecionará quais produtos integram o kit e o sistema puxará o SKU e detalhes de cada um para constar no resumo do pedido e na fatura de separação.
                </p>
              </div>
            </div>
            {form.is_kit && (
              <span className="text-xs font-bold uppercase tracking-wider px-3 py-1 rounded-full bg-orange-100 text-orange-800 border border-orange-300 self-start">
                Modo Kit Ativo ({form.kit_items?.filter(it => it.product_id).length || 0} {form.kit_items?.filter(it => it.product_id).length === 1 ? 'item' : 'itens'})
              </span>
            )}
          </div>

          {form.is_kit && (
            <div className="mt-5 pt-5 border-t border-orange-200 space-y-4" data-testid="kit-items-section">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h4 className="font-bold text-sm text-txt-primary flex items-center gap-1.5">
                    📦 Composição do Kit (Produtos Integrantes)
                  </h4>
                  <p className="text-xs text-txt-secondary">
                    Puxe os produtos da loja abaixo. O SKU de cada produto será preenchido automaticamente.
                  </p>
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="border-orange-300 hover:bg-orange-100/70 text-orange-800 font-semibold text-xs"
                  onClick={() => {
                    setForm(f => ({
                      ...f,
                      kit_items: [...(f.kit_items || []), { product_id: '', name: '', sku: '', quantity: 1, image: '', price: 0 }]
                    }));
                  }}
                  data-testid="add-kit-item-btn"
                >
                  <Plus className="w-3.5 h-3.5 mr-1" /> Adicionar Produto ao Kit
                </Button>
              </div>

              {/* Lista de itens do Kit */}
              {(!form.kit_items || form.kit_items.length === 0) ? (
                <div className="p-4 text-center border border-dashed border-orange-300 rounded-lg text-xs text-orange-800 bg-white">
                  Nenhum produto adicionado ao kit ainda. Clique no botão acima para adicionar o primeiro item.
                </div>
              ) : (
                <div className="space-y-3">
                  {form.kit_items.map((kItem, idx) => (
                    <div key={idx} className="bg-white border border-orange-200 rounded-xl p-3.5 shadow-2xs flex flex-col md:flex-row md:items-center gap-3">
                      <div className="flex items-center gap-2 text-xs font-bold text-orange-700 bg-orange-100 px-2 py-1 rounded shrink-0 self-start md:self-center">
                        Item #{idx + 1}
                      </div>

                      {/* Seletor de Produto */}
                      <div className="flex-1 min-w-[220px]">
                        <label className="text-[11px] font-bold text-txt-secondary block mb-1">Selecione o produto da loja*</label>
                        <select
                          value={kItem.product_id || ''}
                          onChange={e => {
                            const selId = e.target.value;
                            const found = availableProducts.find(p => p.product_id === selId);
                            const next = [...form.kit_items];
                            next[idx] = {
                              ...next[idx],
                              product_id: selId,
                              name: found ? found.name : '',
                              sku: found ? (found.sku || '') : '',
                              image: found && found.images?.length ? found.images[0] : '',
                              price: found ? (found.discount_price || found.price || 0) : 0,
                            };
                            setForm(f => ({ ...f, kit_items: next }));
                          }}
                          className="w-full h-10 px-3 border border-border rounded-lg text-sm bg-bg-primary focus:outline-none focus:ring-2 focus:ring-orange-500 font-medium"
                          data-testid={`kit-item-select-${idx}`}
                        >
                          <option value="">-- Selecione o produto --</option>
                          {availableProducts
                            .filter(p => !productId || p.product_id !== productId)
                            .map(p => (
                              <option key={p.product_id} value={p.product_id}>
                                {p.sku ? `[SKU: ${p.sku}] ` : ''}{p.name} — R$ {(p.discount_price || p.price || 0).toFixed(2)}
                              </option>
                            ))}
                        </select>
                      </div>

                      {/* SKU puxado automaticamente */}
                      <div className="w-full md:w-36 shrink-0">
                        <label className="text-[11px] font-bold text-txt-secondary block mb-1">SKU do Item</label>
                        <input
                          type="text"
                          value={kItem.sku || ''}
                          readOnly
                          placeholder="Sem SKU"
                          className="w-full h-10 px-3 border border-orange-200 rounded-lg text-xs bg-orange-50/50 font-mono font-bold text-orange-950"
                          title="SKU obtido do cadastro do produto selecionado"
                        />
                      </div>

                      {/* Quantidade no kit */}
                      <div className="w-full md:w-28 shrink-0">
                        <label className="text-[11px] font-bold text-txt-secondary block mb-1">Qtd no Kit</label>
                        <input
                          type="number"
                          min="1"
                          step="1"
                          value={kItem.quantity || 1}
                          onChange={e => {
                            const val = Math.max(1, parseInt(e.target.value, 10) || 1);
                            const next = [...form.kit_items];
                            next[idx] = { ...next[idx], quantity: val };
                            setForm(f => ({ ...f, kit_items: next }));
                          }}
                          className="w-full h-10 px-3 border border-border rounded-lg text-sm font-bold text-center"
                          data-testid={`kit-item-qty-${idx}`}
                        />
                      </div>

                      {/* Remover item */}
                      <div className="shrink-0 flex items-center justify-end md:self-end md:mb-1">
                        <button
                          type="button"
                          onClick={() => {
                            setForm(f => ({ ...f, kit_items: f.kit_items.filter((_, i) => i !== idx) }));
                          }}
                          className="p-2 text-red-500 hover:text-red-700 hover:bg-red-50 rounded-lg transition-colors"
                          title="Remover este item do kit"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Resumo informativo dos SKUs do Kit */}
              {form.kit_items && form.kit_items.filter(it => it.product_id).length > 0 && (
                <div className="bg-orange-100/70 border border-orange-200 rounded-lg p-3 text-xs text-orange-950 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-bold">SKUs integrantes para separação:</span>{' '}
                    <span className="font-mono font-semibold">
                      {form.kit_items
                        .filter(it => it.product_id)
                        .map(it => `${it.quantity}x ${it.sku || it.name}`)
                        .join(' + ')}
                    </span>
                  </div>
                  <div className="text-[11px] text-orange-800">
                    Total de unidades físicas no kit:{' '}
                    <b>{form.kit_items.filter(it => it.product_id).reduce((acc, it) => acc + (parseInt(it.quantity, 10) || 1), 0)} itens</b>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <Input
              label={form.is_kit ? "SKU Geral do Kit (opcional)" : "SKU (codigo interno)"}
              value={form.sku}
              onChange={e => setForm({ ...form, sku: e.target.value })}
              placeholder={form.is_kit ? "Ex: KIT-MOMCARE" : "Ex: VITC-500-30"}
              data-testid="prod-sku"
            />
            {form.is_kit && (
              <span className="text-[11px] text-orange-700 block mt-1 font-medium">
                💡 Como este produto é um kit, a separação utilizará os SKUs individuais de cada item configurado acima.
              </span>
            )}
          </div>
          <Input label="EAN (codigo de barras)" value={form.ean} onChange={e => setForm({ ...form, ean: e.target.value })} placeholder="Ex: 7891234567890" data-testid="prod-ean" />
        </div>

        <div className="border border-indigo-200 rounded-xl p-4 bg-indigo-50/40 space-y-3" data-testid="product-variations-section">
          <div className="flex items-start justify-between gap-3 flex-wrap">
            <div>
              <div className="font-bold text-sm text-indigo-950 flex items-center gap-2">
                🎨 Variações do Produto (Cor, Tamanho, Tipo ou Personalizado)
              </div>
              <div className="text-xs text-indigo-800/80 mt-0.5">
                Adicione opções de variação com <strong>foto específica</strong>. Ao clicar na variação na loja, a foto principal do produto é substituída automaticamente e a opção aparece discriminada nos detalhes do pedido.
              </div>
            </div>
            <select
              value={form.variation_type || ''}
              onChange={(e) => {
                const vt = e.target.value;
                setForm(f => ({
                  ...f,
                  variation_type: vt,
                  variation_type_label: vt === 'personalizado' ? (f.variation_type_label || '') : '',
                  variations: vt && (!f.variations || f.variations.length === 0)
                    ? [{ variation_id: `var_${Date.now().toString(36)}`, label: '', color_hex: '#FF6B00', image: '', sku: '', price: '', stock: '', active: true }]
                    : (f.variations || []),
                }));
              }}
              className="px-3 py-2 border border-indigo-300 rounded-lg text-sm bg-white font-medium text-txt-primary"
              data-testid="variation-type-select"
            >
              <option value="">Sem variações</option>
              <option value="cor">Cor</option>
              <option value="tamanho">Tamanho</option>
              <option value="tipo">Tipo</option>
              <option value="personalizado">Personalizado</option>
            </select>
          </div>

          {form.variation_type && (
            <div className="space-y-3 pt-2 border-t border-indigo-200/70">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-end">
                <div>
                  <label className="text-xs font-bold text-txt-secondary block mb-1">
                    {form.variation_type === 'personalizado' ? 'Nome do tipo de variação *' : 'Rótulo exibido na loja (opcional)'}
                  </label>
                  <input
                    type="text"
                    value={form.variation_type_label || ''}
                    onChange={e => setForm(f => ({ ...f, variation_type_label: e.target.value }))}
                    placeholder={
                      form.variation_type === 'cor' ? 'Ex: Cor' :
                      form.variation_type === 'tamanho' ? 'Ex: Tamanho / Volume' :
                      form.variation_type === 'tipo' ? 'Ex: Tipo / Versão' :
                      'Ex: Sabor, Fragrância, Dosagem...'
                    }
                    className="w-full px-3 py-2 border border-border rounded-lg text-sm bg-white"
                    data-testid="variation-type-label"
                  />
                </div>
                <div className="flex justify-end">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setForm(f => ({
                      ...f,
                      variations: [
                        ...(f.variations || []),
                        {
                          variation_id: `var_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
                          label: '',
                          color_hex: '#FF6B00',
                          image: '',
                          sku: '',
                          price: '',
                          stock: '',
                          active: true,
                        },
                      ],
                    }))}
                    data-testid="add-variation-btn"
                  >
                    <Plus className="w-3.5 h-3.5" /> Adicionar opção
                  </Button>
                </div>
              </div>

              <div className="space-y-2.5">
                {(form.variations || []).map((v, idx) => {
                  const updateVar = (patch) => {
                    const next = [...(form.variations || [])];
                    next[idx] = { ...next[idx], ...patch };
                    setForm(f => ({ ...f, variations: next }));
                  };
                  const removeVar = () => {
                    setForm(f => ({ ...f, variations: (f.variations || []).filter((_, i) => i !== idx) }));
                  };
                  const uploadVarImage = async (e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    if (file.size > 10 * 1024 * 1024) { toast.error('Imagem deve ter no máx 10MB'); return; }
                    try {
                      const opt = await optimizeImageFile(file, { maxWidth: 1200, maxHeight: 1200, quality: 0.84 });
                      updateVar({ image: opt.dataUrl });
                      toast.success(`Foto da variação otimizada (${opt.readableOptimized})`);
                    } catch {
                      toast.error('Erro ao otimizar imagem da variação');
                    } finally {
                      e.target.value = '';
                    }
                  };
                  return (
                    <div key={v.variation_id || idx} className="bg-white border border-indigo-200/80 rounded-xl p-3 flex flex-col md:flex-row gap-3 items-start md:items-center">
                      {/* Foto da variação */}
                      <div className="shrink-0 flex flex-col items-center gap-1">
                        <div className="relative w-16 h-16 rounded-lg border border-border overflow-hidden bg-bg-secondary flex items-center justify-center group">
                          {v.image ? (
                            <>
                              <img src={v.image} alt={v.label || 'Variação'} className="w-full h-full object-cover" />
                              <button
                                type="button"
                                onClick={() => updateVar({ image: '' })}
                                className="absolute inset-0 bg-black/55 opacity-0 group-hover:opacity-100 flex items-center justify-center text-white transition"
                                title="Remover foto"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </>
                          ) : (
                            <label className="w-full h-full flex flex-col items-center justify-center cursor-pointer text-[10px] text-txt-secondary hover:text-brand-main">
                              <Upload className="w-4 h-4 mb-0.5" />
                              <span>Foto</span>
                              <input type="file" accept="image/*" className="hidden" onChange={uploadVarImage} />
                            </label>
                          )}
                        </div>
                        {v.image && (
                          <label className="text-[10px] text-brand-main font-semibold cursor-pointer hover:underline">
                            Trocar
                            <input type="file" accept="image/*" className="hidden" onChange={uploadVarImage} />
                          </label>
                        )}
                      </div>

                      {/* Campos da variação */}
                      <div className="flex-1 grid grid-cols-1 sm:grid-cols-12 gap-2 w-full">
                        {form.variation_type === 'cor' && (
                          <div className="sm:col-span-2">
                            <label className="text-[10px] font-bold text-txt-secondary block mb-0.5">Cor</label>
                            <input
                              type="color"
                              value={v.color_hex || '#FF6B00'}
                              onChange={e => updateVar({ color_hex: e.target.value })}
                              className="w-full h-9 rounded border border-border cursor-pointer p-0.5 bg-white"
                            />
                          </div>
                        )}
                        <div className={form.variation_type === 'cor' ? 'sm:col-span-3' : 'sm:col-span-4'}>
                          <label className="text-[10px] font-bold text-txt-secondary block mb-0.5">Opção *</label>
                          <input
                            type="text"
                            value={v.label || ''}
                            onChange={e => updateVar({ label: e.target.value })}
                            placeholder={form.variation_type === 'cor' ? 'Ex: Azul Marinho' : form.variation_type === 'tamanho' ? 'Ex: 500ml / G' : 'Ex: Lavanda'}
                            className="w-full px-2.5 py-1.5 border border-border rounded-lg text-sm"
                          />
                        </div>
                        <div className="sm:col-span-2">
                          <label className="text-[10px] font-bold text-txt-secondary block mb-0.5">SKU (opc.)</label>
                          <input
                            type="text"
                            value={v.sku || ''}
                            onChange={e => updateVar({ sku: e.target.value })}
                            placeholder="SKU var."
                            className="w-full px-2.5 py-1.5 border border-border rounded-lg text-sm font-mono"
                          />
                        </div>
                        <div className="sm:col-span-2">
                          <label className="text-[10px] font-bold text-txt-secondary block mb-0.5">Preço R$ (opc.)</label>
                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            value={v.price ?? ''}
                            onChange={e => updateVar({ price: e.target.value })}
                            placeholder="Usa base"
                            className="w-full px-2.5 py-1.5 border border-border rounded-lg text-sm"
                          />
                        </div>
                        <div className="sm:col-span-2">
                          <label className="text-[10px] font-bold text-txt-secondary block mb-0.5">Estoque (opc.)</label>
                          <input
                            type="number"
                            min="0"
                            value={v.stock ?? ''}
                            onChange={e => updateVar({ stock: e.target.value })}
                            placeholder="Usa geral"
                            className="w-full px-2.5 py-1.5 border border-border rounded-lg text-sm"
                          />
                        </div>
                        <div className="sm:col-span-1 flex items-end justify-end gap-1 pb-1">
                          <button
                            type="button"
                            onClick={removeVar}
                            className="p-2 text-red-500 hover:bg-red-50 rounded-lg transition"
                            title="Remover variação"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div className="border border-border rounded-lg p-4 bg-bg-secondary/40">
          <div className="font-bold text-sm mb-1">Preço por marca (opcional)</div>
          <div className="text-xs text-txt-secondary mb-3">Se deixar em branco, todas as marcas usam o preço base acima.</div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-bold text-txt-secondary block mb-1">OxxPharma</label>
              <input type="number" step="0.01" placeholder="Usa preço base" value={form.price_by_tenant?.oxxpharma ?? ''} onChange={e => setForm({ ...form, price_by_tenant: { ...(form.price_by_tenant || {}), oxxpharma: e.target.value } })} className="w-full px-3 py-2 border border-border rounded-lg text-sm" data-testid="price-tenant-oxxpharma" />
            </div>
            <div>
              <label className="text-xs font-bold text-txt-secondary block mb-1">Pharmakon</label>
              <input type="number" step="0.01" placeholder="Usa preço base" value={form.price_by_tenant?.pharmakon ?? ''} onChange={e => setForm({ ...form, price_by_tenant: { ...(form.price_by_tenant || {}), pharmakon: e.target.value } })} className="w-full px-3 py-2 border border-border rounded-lg text-sm" data-testid="price-tenant-pharmakon" />
            </div>
          </div>
        </div>

        <div className="border border-border rounded-lg p-4 bg-bg-secondary/40">
          <div className="flex items-center justify-between mb-2">
            <div>
              <div className="font-bold text-sm">Preços por contexto (opcional)</div>
              <div className="text-xs text-txt-secondary">Substitui o preço base quando a regra é atendida. Se houver mais de uma regra válida, vale o menor preço.</div>
            </div>
            <Button type="button" size="sm" variant="outline" onClick={() => setForm({ ...form, pricing_tiers: [...(form.pricing_tiers || []), { type: 'logged', user_category_id: null, price: 0, label: '' }] })} data-testid="add-tier-btn">
              <Plus className="w-3 h-3" /> Regra
            </Button>
          </div>
          {(form.pricing_tiers || []).length === 0 && (<div className="text-xs text-txt-secondary py-2">Nenhuma regra. O preço base se aplica a todos.</div>)}
          <div className="space-y-2">
            {(form.pricing_tiers || []).map((t, idx) => {
              const update = (patch) => {
                const next = [...form.pricing_tiers];
                next[idx] = { ...next[idx], ...patch };
                if (patch.type && patch.type !== 'category') next[idx].user_category_id = null;
                if (patch.type && patch.type !== 'network') next[idx].network_type = null;
                setForm({ ...form, pricing_tiers: next });
              };
              const remove = () => setForm({ ...form, pricing_tiers: form.pricing_tiers.filter((_, i) => i !== idx) });
              return (
                <div key={idx} className="grid grid-cols-1 md:grid-cols-12 gap-2 bg-white border border-border rounded-lg p-2 items-center">
                  <select className="md:col-span-3 px-2 py-1.5 border border-border rounded text-sm" value={t.type} onChange={e => update({ type: e.target.value })}>
                    <option value="guest">Não logado</option>
                    <option value="logged">Logado (qualquer)</option>
                    <option value="category">Categoria de usuário</option>
                    <option value="network">Rede do usuário</option>
                    <option value="referral_active">Ativo no Programa de Benefícios</option>
                  </select>
                  {t.type === 'category' ? (
                    <select className="md:col-span-4 px-2 py-1.5 border border-border rounded text-sm" value={t.user_category_id || ''} onChange={e => update({ user_category_id: e.target.value || null })}>
                      <option value="">Selecione a categoria...</option>
                      {userCats.map(c => <option key={c.category_id} value={c.category_id}>{c.name}</option>)}
                    </select>
                  ) : t.type === 'network' ? (
                    <select className="md:col-span-4 px-2 py-1.5 border border-border rounded text-sm" value={t.network_type || ''} onChange={e => update({ network_type: e.target.value || null })}>
                      <option value="">Selecione a rede...</option>
                      <option value="customer">Consumidor</option>
                      <option value="network_1">Equipe 1 (Corporativa)</option>
                      <option value="network_2">Equipe 2 (Propagandista)</option>
                    </select>
                  ) : (
                    <input className="md:col-span-4 px-2 py-1.5 border border-border rounded text-sm" value={t.label || ''} placeholder="Rótulo (opcional)" onChange={e => update({ label: e.target.value })} />
                  )}
                  <input type="number" min="0" step="0.01" className="md:col-span-3 px-2 py-1.5 border border-border rounded text-sm" placeholder="Preço (R$)" value={t.price} onChange={e => update({ price: parseFloat(e.target.value) || 0 })} />
                  <Button type="button" variant="outline" size="sm" onClick={remove} className="md:col-span-2"><Trash2 className="w-3 h-3 text-red-500" /></Button>
                </div>
              );
            })}
          </div>
        </div>

        <SEOFormFields
          values={form}
          onChange={(key, val) => setForm(f => ({ ...f, [key]: val }))}
          onAutoGenerate={() => {
            const prodName = form.name || 'produto';
            const brandName = form.brand ? ` - ${form.brand}` : '';
            const priceVal = form.price ? ` - R$ ${form.price.toFixed(2)}` : '';
            const autoSlug = prodName.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '');
            const autoTitle = `${prodName}${brandName}${priceVal}`;
            const autoDesc = form.description ? form.description.slice(0, 155) : `Compre ${prodName}${brandName} na OxxPharma com os melhores preços e entrega rápida.`;
            const autoKeywords = [prodName, form.brand, form.category, 'oxxpharma', 'farmacia'].filter(Boolean).join(', ');

            setForm(prev => ({
              ...prev,
              slug: prev.slug || autoSlug,
              seo_title: prev.seo_title || autoTitle,
              seo_description: prev.seo_description || autoDesc,
              seo_keywords: prev.seo_keywords || autoKeywords,
            }));
          }}
          defaultType="produto"
        />

        <div className="grid grid-cols-4 gap-3">
          <Input label="Peso (kg)" type="number" step="0.001" value={form.weight ?? ''} onChange={e => setForm({ ...form, weight: e.target.value ? parseFloat(e.target.value) : null })} placeholder="0.300" data-testid="prod-weight" />
          <Input label="Comprimento (cm)" type="number" step="0.1" value={form.length_cm ?? ''} onChange={e => setForm({ ...form, length_cm: e.target.value ? parseFloat(e.target.value) : null })} placeholder="16" data-testid="prod-length" />
          <Input label="Largura (cm)" type="number" step="0.1" value={form.width_cm ?? ''} onChange={e => setForm({ ...form, width_cm: e.target.value ? parseFloat(e.target.value) : null })} placeholder="11" data-testid="prod-width" />
          <Input label="Altura (cm)" type="number" step="0.1" value={form.height_cm ?? ''} onChange={e => setForm({ ...form, height_cm: e.target.value ? parseFloat(e.target.value) : null })} placeholder="6" data-testid="prod-height" />
        </div>

        <div>
          <label className="block text-sm font-medium text-txt-primary mb-1.5">Imagens</label>
          <div className="flex flex-wrap gap-2 mb-2">
            {(form.images || []).map((src, i) => (
              <div key={i} className="relative w-20 h-20 rounded-lg overflow-hidden bg-bg-secondary group">
                <img src={src} alt="" className="w-full h-full object-cover" />
                <button type="button" onClick={() => removeImage(i)} className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 flex items-center justify-center text-white">
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
            <label className="w-20 h-20 rounded-lg border-2 border-dashed border-border hover:border-brand-main/50 cursor-pointer flex items-center justify-center">
              {uploading ? <Loader2 className="w-5 h-5 animate-spin text-brand-main" /> : <Upload className="w-5 h-5 text-txt-secondary" />}
              <input type="file" accept="image/*" className="hidden" onChange={uploadImage} data-testid="image-upload" />
            </label>
          </div>
          <p className="text-xs text-txt-secondary">Clique para enviar imagens do produto (máx 3MB).</p>
        </div>

        <div className="flex gap-4">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.active} onChange={e => setForm({ ...form, active: e.target.checked })} /> Ativo</label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.featured} onChange={e => setForm({ ...form, featured: e.target.checked })} /> Destaque</label>
        </div>

        {/* Bottom actions (mirror header for long forms) */}
        <div className="flex flex-wrap gap-2 pt-4 border-t border-border">
          <Button type="submit" loading={saving} data-testid="save-product-btn-bottom"><Save className="w-4 h-4" /> Salvar</Button>
          {!isEdit && (
            <Button type="button" variant="outline" loading={saving} onClick={() => save({ addAnother: true })} data-testid="save-and-add-btn-bottom">
              <PlusCircle className="w-4 h-4" /> Salvar e adicionar novo
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={() => nav('/backoffice/produtos')}>Cancelar</Button>
        </div>
      </form>

      {showTplManage && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4" onClick={() => setShowTplManage(false)}>
          <div className="bg-white rounded-2xl max-w-md w-full max-h-[90vh] flex flex-col overflow-hidden" onClick={e => e.stopPropagation()}>
            <div className="border-b border-border p-5 flex items-center justify-between shrink-0">
              <h2 className="font-heading font-black text-lg">Gerenciar templates</h2>
              <button onClick={() => setShowTplManage(false)} className="p-1 hover:bg-bg-secondary rounded text-xl leading-none">×</button>
            </div>
            <div className="flex-1 overflow-y-auto p-5 space-y-2">
              {fieldTemplates.length === 0 && <div className="text-sm text-txt-secondary text-center py-6">Nenhum template salvo.</div>}
              {fieldTemplates.map(t => (
                <div key={t.template_id} className="flex items-center justify-between border border-border rounded-lg p-3 gap-2">
                  <div className="min-w-0">
                    <div className="font-semibold text-sm truncate">{t.name}</div>
                    <div className="text-xs text-txt-secondary">{(t.fields || []).length} campo(s)</div>
                  </div>
                  <button type="button" className="p-2 text-red-600 hover:bg-red-50 rounded" data-testid={`del-tpl-${t.template_id}`}
                    onClick={async () => {
                      if (!window.confirm(`Excluir o template "${t.name}"?`)) return;
                      try {
                        await api.del(`/api/admin/product-field-templates/${t.template_id}`);
                        toast.success('Template excluído');
                        const r = await api.get('/api/admin/product-field-templates');
                        setFieldTemplates(r.templates || []);
                      } catch (err) { toast.error(err.message); }
                    }}>
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              ))}
            </div>
            <div className="p-5 border-t border-border shrink-0">
              <Button type="button" variant="outline" onClick={() => setShowTplManage(false)}>Fechar</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
