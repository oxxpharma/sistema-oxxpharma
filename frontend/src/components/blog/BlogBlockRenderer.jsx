import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2, Info, AlertTriangle, Lightbulb, FlaskConical,
  ChevronDown, ArrowRight, ShoppingBag
} from 'lucide-react';
import { formatCurrency } from '../../lib/utils';

function toEmbedVideoUrl(rawUrl) {
  const url = String(rawUrl || '').trim();
  if (!url) return null;
  // YouTube
  const ytMatch = url.match(/(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/|youtube\.com\/shorts\/)([A-Za-z0-9_-]{11})/);
  if (ytMatch) return `https://www.youtube.com/embed/${ytMatch[1]}`;
  // Vimeo
  const vmMatch = url.match(/vimeo\.com\/(?:video\/)?(\d+)/);
  if (vmMatch) return `https://player.vimeo.com/video/${vmMatch[1]}`;
  if (url.startsWith('https://')) return url;
  return null;
}

const CALLOUT_STYLES = {
  tip: { bg: 'bg-emerald-50 border-emerald-200 text-emerald-950', icon: Lightbulb, iconColor: 'text-emerald-600' },
  info: { bg: 'bg-sky-50 border-sky-200 text-sky-950', icon: Info, iconColor: 'text-sky-600' },
  warning: { bg: 'bg-amber-50 border-amber-200 text-amber-950', icon: AlertTriangle, iconColor: 'text-amber-600' },
  science: { bg: 'bg-indigo-50 border-indigo-200 text-indigo-950', icon: FlaskConical, iconColor: 'text-indigo-600' },
};

function FaqAccordion({ items }) {
  const [openIdx, setOpenIdx] = useState(0);
  if (!Array.isArray(items) || !items.length) return null;
  return (
    <div className="my-8 rounded-2xl border border-border bg-white overflow-hidden divide-y divide-border">
      {items.map((item, idx) => {
        const isOpen = openIdx === idx;
        return (
          <div key={idx}>
            <button
              type="button"
              onClick={() => setOpenIdx(isOpen ? -1 : idx)}
              className="w-full px-5 py-4 text-left flex items-center justify-between gap-3 hover:bg-bg-secondary/40 transition"
            >
              <span className="font-heading font-bold text-base text-txt-primary">{item.question}</span>
              <ChevronDown className={`w-4 h-4 text-brand-main shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
            </button>
            {isOpen && (
              <div className="px-5 pb-4 text-sm text-txt-secondary leading-relaxed whitespace-pre-line">
                {item.answer}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

export default function BlogBlockRenderer({ blocks = [], productsMap = {}, fallbackHtml = '' }) {
  if ((!Array.isArray(blocks) || blocks.length === 0) && fallbackHtml) {
    return (
      <div
        className="prose prose-base max-w-none prose-headings:font-heading prose-headings:font-black prose-a:text-brand-main prose-img:rounded-2xl"
        dangerouslySetInnerHTML={{ __html: fallbackHtml }}
      />
    );
  }

  return (
    <div className="space-y-6 blog-article-body" data-testid="blog-blocks-content">
      {(blocks || []).map((blk, idx) => {
        if (!blk || !blk.type) return null;
        const d = blk.data || {};
        const key = blk.id || idx;

        switch (blk.type) {
          case 'heading': {
            const lvl = Math.max(1, Math.min(4, Number(d.level || 2)));
            const align = d.align === 'center' ? 'text-center' : d.align === 'right' ? 'text-right' : 'text-left';
            const clsByLvl = {
              1: 'font-heading font-black text-3xl md:text-4xl text-txt-primary mt-8 mb-3 leading-tight',
              2: 'font-heading font-black text-2xl md:text-[26px] text-txt-primary mt-8 mb-3 leading-snug scroll-mt-24',
              3: 'font-heading font-bold text-xl text-txt-primary mt-6 mb-2 leading-snug scroll-mt-24',
              4: 'font-heading font-bold text-lg text-txt-primary mt-5 mb-2',
            };
            const Tag = `h${lvl}`;
            return (
              <Tag key={key} id={d.anchor || undefined} className={`${clsByLvl[lvl]} ${align}`}>
                {d.text}
              </Tag>
            );
          }

          case 'paragraph': {
            if (!d.html) return null;
            return (
              <div
                key={key}
                className="prose prose-base max-w-none text-txt-primary leading-relaxed prose-headings:font-heading prose-headings:font-bold prose-a:text-brand-main prose-a:underline prose-strong:text-txt-primary"
                dangerouslySetInnerHTML={{ __html: d.html }}
              />
            );
          }

          case 'image': {
            if (!d.url) return null;
            const widthCls =
              d.width === 'full'
                ? 'w-full'
                : d.width === 'wide'
                ? 'w-full md:w-[106%] md:-ml-[3%]'
                : d.width === 'compact'
                ? 'max-w-md mx-auto'
                : 'max-w-3xl mx-auto';
            const imgEl = (
              <img
                src={d.url}
                alt={d.alt || d.caption || 'Imagem do artigo'}
                loading="lazy"
                className="w-full h-auto rounded-2xl border border-border/60 shadow-xs object-cover"
              />
            );
            return (
              <figure key={key} className={`my-6 ${widthCls}`}>
                {d.link ? (
                  <a href={d.link} target="_blank" rel="noopener noreferrer">{imgEl}</a>
                ) : imgEl}
                {d.caption && (
                  <figcaption className="text-xs text-txt-secondary text-center mt-2 italic">
                    {d.caption}
                  </figcaption>
                )}
              </figure>
            );
          }

          case 'columns': {
            const cols = Array.isArray(d.columns) ? d.columns : [];
            if (!cols.length) return null;
            const layout = d.layout || '50-50';
            const gridCls =
              layout === '3-equal'
                ? 'grid-cols-1 md:grid-cols-3'
                : layout === '60-40'
                ? 'grid-cols-1 md:grid-cols-12'
                : layout === '40-60'
                ? 'grid-cols-1 md:grid-cols-12'
                : 'grid-cols-1 md:grid-cols-2';

            return (
              <div key={key} className={`grid ${gridCls} gap-6 my-6 items-start`}>
                {cols.map((col, ci) => {
                  const spanCls =
                    layout === '60-40'
                      ? (ci === 0 ? 'md:col-span-7' : 'md:col-span-5')
                      : layout === '40-60'
                      ? (ci === 0 ? 'md:col-span-5' : 'md:col-span-7')
                      : '';
                  return (
                    <div key={ci} className={`space-y-3 ${spanCls}`}>
                      {col.image && (
                        <figure>
                          <img
                            src={col.image}
                            alt={col.image_alt || col.title || 'Imagem da coluna'}
                            loading="lazy"
                            className="w-full h-auto rounded-xl border border-border/60 object-cover"
                          />
                          {col.caption && (
                            <figcaption className="text-xs text-txt-secondary mt-1.5 text-center italic">
                              {col.caption}
                            </figcaption>
                          )}
                        </figure>
                      )}
                      {col.title && (
                        <h3 className="font-heading font-bold text-lg text-txt-primary">{col.title}</h3>
                      )}
                      {col.html && (
                        <div
                          className="prose prose-sm max-w-none text-txt-primary leading-relaxed prose-a:text-brand-main"
                          dangerouslySetInnerHTML={{ __html: col.html }}
                        />
                      )}
                    </div>
                  );
                })}
              </div>
            );
          }

          case 'gallery': {
            const imgs = (d.images || []).filter(i => i && i.url);
            if (!imgs.length) return null;
            const colCnt = Number(d.columns || 3);
            const gCls = colCnt === 2 ? 'grid-cols-1 sm:grid-cols-2' : colCnt === 4 ? 'grid-cols-2 md:grid-cols-4' : 'grid-cols-1 sm:grid-cols-2 md:grid-cols-3';
            return (
              <div key={key} className={`grid ${gCls} gap-3 my-6`}>
                {imgs.map((im, ii) => (
                  <figure key={ii} className="overflow-hidden rounded-xl border border-border/70 bg-white">
                    <img
                      src={im.url}
                      alt={im.alt || im.caption || `Foto ${ii + 1}`}
                      loading="lazy"
                      className="w-full aspect-[4/3] object-cover hover:scale-105 transition-transform duration-300"
                    />
                    {im.caption && (
                      <figcaption className="px-3 py-2 text-xs text-txt-secondary text-center">{im.caption}</figcaption>
                    )}
                  </figure>
                ))}
              </div>
            );
          }

          case 'quote': {
            if (!d.text) return null;
            return (
              <blockquote key={key} className="my-6 pl-5 pr-4 py-4 border-l-4 border-brand-main bg-orange-50/50 rounded-r-xl">
                <p className="text-base md:text-lg italic text-txt-primary font-medium leading-relaxed">
                  “{d.text}”
                </p>
                {d.author && (
                  <cite className="block not-italic text-xs font-bold text-brand-main mt-2">
                    — {d.author}
                  </cite>
                )}
              </blockquote>
            );
          }

          case 'callout': {
            const st = CALLOUT_STYLES[d.variant] || CALLOUT_STYLES.tip;
            const Icon = st.icon;
            return (
              <div key={key} className={`my-6 p-4 md:p-5 rounded-2xl border ${st.bg} flex items-start gap-3.5`}>
                <Icon className={`w-5 h-5 shrink-0 mt-0.5 ${st.iconColor}`} />
                <div className="space-y-1 min-w-0">
                  {d.title && <div className="font-heading font-bold text-sm">{d.title}</div>}
                  <div className="text-sm leading-relaxed whitespace-pre-line">{d.text}</div>
                </div>
              </div>
            );
          }

          case 'list': {
            const items = (d.items || []).filter(Boolean);
            if (!items.length) return null;
            if (d.style === 'check') {
              return (
                <ul key={key} className="my-5 space-y-2.5">
                  {items.map((it, ii) => (
                    <li key={ii} className="flex items-start gap-2.5 text-sm md:text-base text-txt-primary">
                      <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0 mt-0.5" />
                      <span>{it}</span>
                    </li>
                  ))}
                </ul>
              );
            }
            if (d.style === 'ordered') {
              return (
                <ol key={key} className="my-5 list-decimal pl-6 space-y-2 text-sm md:text-base text-txt-primary">
                  {items.map((it, ii) => <li key={ii}>{it}</li>)}
                </ol>
              );
            }
            return (
              <ul key={key} className="my-5 list-disc pl-6 space-y-2 text-sm md:text-base text-txt-primary">
                {items.map((it, ii) => <li key={ii}>{it}</li>)}
              </ul>
            );
          }

          case 'video': {
            const embed = toEmbedVideoUrl(d.url);
            if (!embed) return null;
            return (
              <figure key={key} className="my-6">
                <div className="relative w-full aspect-video rounded-2xl overflow-hidden border border-border bg-black shadow-sm">
                  <iframe
                    src={embed}
                    title={d.caption || 'Vídeo do artigo'}
                    className="absolute inset-0 w-full h-full"
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                    allowFullScreen
                  />
                </div>
                {d.caption && (
                  <figcaption className="text-xs text-txt-secondary text-center mt-2 italic">{d.caption}</figcaption>
                )}
              </figure>
            );
          }

          case 'cta': {
            const isInternal = d.button_url && String(d.button_url).startsWith('/');
            return (
              <div key={key} className="my-8 rounded-2xl bg-gradient-to-r from-brand-main to-orange-600 text-white p-6 md:p-8 flex flex-col md:flex-row items-start md:items-center justify-between gap-4 shadow-md">
                <div className="space-y-1">
                  {d.title && <h3 className="font-heading font-black text-xl md:text-2xl">{d.title}</h3>}
                  {d.text && <p className="text-sm text-white/90 max-w-xl">{d.text}</p>}
                </div>
                {d.button_text && d.button_url && (
                  isInternal ? (
                    <Link
                      to={d.button_url}
                      className="shrink-0 inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-white text-brand-main hover:bg-orange-50 font-heading font-black text-sm shadow transition"
                    >
                      {d.button_text} <ArrowRight className="w-4 h-4" />
                    </Link>
                  ) : (
                    <a
                      href={d.button_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="shrink-0 inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-white text-brand-main hover:bg-orange-50 font-heading font-black text-sm shadow transition"
                    >
                      {d.button_text} <ArrowRight className="w-4 h-4" />
                    </a>
                  )
                )}
              </div>
            );
          }

          case 'product_showcase': {
            const ids = Array.isArray(d.product_ids) ? d.product_ids : [];
            const resolved = ids.map(pid => productsMap[pid]).filter(Boolean);
            if (!resolved.length) return null;
            return (
              <div key={key} className="my-8 p-5 rounded-2xl bg-bg-secondary/60 border border-border">
                <div className="font-heading font-black text-base text-txt-primary mb-3 flex items-center gap-2">
                  <ShoppingBag className="w-4 h-4 text-brand-main" />
                  {d.title || 'Produtos Recomendados'}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
                  {resolved.map(p => {
                    const price = p.discount_price || p.price;
                    return (
                      <Link
                        key={p.product_id}
                        to={`/produto/${p.slug || p.product_id}`}
                        className="bg-white rounded-xl border border-border hover:border-brand-main p-3 flex items-center gap-3 transition group"
                      >
                        <img
                          src={(p.images && p.images[0]) || 'https://images.unsplash.com/photo-1587854692152-cbe660dbde88?w=200'}
                          alt={p.name}
                          className="w-16 h-16 rounded-lg object-cover bg-bg-secondary shrink-0"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-bold text-txt-primary line-clamp-2 group-hover:text-brand-main">{p.name}</div>
                          <div className="text-sm font-heading font-black text-brand-main mt-1">{formatCurrency(price)}</div>
                        </div>
                      </Link>
                    );
                  })}
                </div>
              </div>
            );
          }

          case 'faq': {
            const items = (d.items || []).filter(i => i && i.question && i.answer);
            if (!items.length) return null;
            return (
              <div key={key} className="my-8">
                {d.title && <h2 className="font-heading font-black text-2xl text-txt-primary mb-3">{d.title}</h2>}
                <FaqAccordion items={items} />
              </div>
            );
          }

          case 'divider': {
            return <hr key={key} className="my-8 border-border" />;
          }

          case 'html': {
            if (!d.code) return null;
            return <div key={key} className="my-6" dangerouslySetInnerHTML={{ __html: d.code }} />;
          }

          default:
            return null;
        }
      })}
    </div>
  );
}
