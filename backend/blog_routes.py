"""
Sistema de Blog Completo (estilo WordPress/Gutenberg + SEO) — OxxPharma

Funcionalidades:
- Artigos estruturados em blocos (H1-H4, parágrafos ricos, imagens WebP com ALT/legenda,
  colunas 2/3, galerias, citações, callouts, listas, vídeos, CTA, vitrine de produtos, FAQ, HTML)
- Categorias de blog, tags, rascunhos, agendamentos automáticos, destaque, fixado no topo
- Cálculo automático de contagem de palavras, tempo de leitura, sumário (TOC) e HTML semântico
- SEO completo (slug único, focus_keyword, seo_title, seo_description, canonical, og_image,
  schema_type BlogPosting/Article/NewsArticle/HowTo, FAQPage)
- Comentários com moderação no painel admin
"""

import re
import uuid
import math
import html
import logging
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request, Depends, Query
from pydantic import BaseModel

logger = logging.getLogger(__name__)

public_router = APIRouter(prefix="/api/blog", tags=["blog"])
admin_router = APIRouter(prefix="/api/admin/blog", tags=["admin-blog"])

_deps: Dict[str, Any] = {}

DEFAULT_BLOG_CATEGORIES = [
    {"name": "Saúde & Bem-estar", "slug": "saude-bem-estar", "color": "#10b981", "description": "Dicas e conteúdos sobre saúde, prevenção e qualidade de vida.", "order": 1},
    {"name": "Óleos Ozonizados", "slug": "oleos-ozonizados", "color": "#f97316", "description": "Tudo sobre ozonioterapia tópica, benefícios e modos de uso.", "order": 2},
    {"name": "Suplementação", "slug": "suplementacao", "color": "#6366f1", "description": "Guias sobre vitaminas, minerais e suplementos manipulados.", "order": 3},
    {"name": "Novidades OxxPharma", "slug": "novidades-oxxpharma", "color": "#0ea5e9", "description": "Lançamentos, protocolos e comunicados oficiais.", "order": 4},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _gen_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def _slugify(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s.lower()).strip("-")
    return s[:120] or f"artigo-{uuid.uuid4().hex[:6]}"


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", str(raw))
    return re.sub(r"\s+", " ", html.unescape(no_tags)).strip()


async def _ensure_unique_slug(db, collection_name: str, base_slug: str, id_field: str, exclude_id: Optional[str] = None) -> str:
    col = db[collection_name]
    slug = _slugify(base_slug)
    candidate = slug
    idx = 2
    while True:
        q: Dict[str, Any] = {"slug": candidate}
        if exclude_id:
            q[id_field] = {"$ne": exclude_id}
        exists = await col.find_one(q, {"_id": 1})
        if not exists:
            return candidate
        candidate = f"{slug}-{idx}"
        idx += 1


def _extract_metrics_and_toc(blocks: List[dict], fallback_html: str = "") -> Dict[str, Any]:
    """Extrai texto plano, contagem de palavras, tempo de leitura, TOC (H2/H3) e HTML semântico."""
    text_parts: List[str] = []
    toc: List[dict] = []
    html_parts: List[str] = []
    used_anchors: Dict[str, int] = {}

    def _make_anchor(txt: str) -> str:
        base = _slugify(txt)[:60] or "secao"
        cnt = used_anchors.get(base, 0) + 1
        used_anchors[base] = cnt
        return base if cnt == 1 else f"{base}-{cnt}"

    for blk in (blocks or []):
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("type") or "").strip().lower()
        data = blk.get("data") or {}
        if btype == "heading":
            txt = str(data.get("text") or "").strip()
            level = int(data.get("level") or 2)
            level = max(1, min(4, level))
            if txt:
                anchor = _make_anchor(txt)
                blk.setdefault("data", {})["anchor"] = anchor
                text_parts.append(txt)
                if level in (2, 3):
                    toc.append({"id": anchor, "text": txt, "level": level})
                html_parts.append(f"<h{level} id=\"{anchor}\">{html.escape(txt)}</h{level}>")
        elif btype == "paragraph":
            raw_h = str(data.get("html") or "")
            plain = _strip_html(raw_h)
            if plain:
                text_parts.append(plain)
            if raw_h:
                html_parts.append(raw_h)
        elif btype == "columns":
            cols = data.get("columns") or []
            col_html = []
            for col in cols:
                if not isinstance(col, dict):
                    continue
                ct = str(col.get("title") or "").strip()
                ch = str(col.get("html") or "")
                cc = str(col.get("caption") or "").strip()
                if ct:
                    text_parts.append(ct)
                if ch:
                    text_parts.append(_strip_html(ch))
                if cc:
                    text_parts.append(cc)
                col_html.append(f"<div>{f'<h3>{html.escape(ct)}</h3>' if ct else ''}{ch}</div>")
            if col_html:
                html_parts.append(f"<div class=\"blog-columns\">{''.join(col_html)}</div>")
        elif btype == "image":
            cap = str(data.get("caption") or "").strip()
            alt = str(data.get("alt") or "").strip()
            if cap:
                text_parts.append(cap)
            if data.get("url"):
                html_parts.append(f"<figure><img src=\"{html.escape(str(data['url']))}\" alt=\"{html.escape(alt)}\" />{f'<figcaption>{html.escape(cap)}</figcaption>' if cap else ''}</figure>")
        elif btype == "gallery":
            for im in (data.get("images") or []):
                if isinstance(im, dict) and im.get("caption"):
                    text_parts.append(str(im["caption"]))
        elif btype == "quote":
            qt = str(data.get("text") or "").strip()
            qa = str(data.get("author") or "").strip()
            if qt:
                text_parts.append(qt)
                html_parts.append(f"<blockquote><p>{html.escape(qt)}</p>{f'<cite>{html.escape(qa)}</cite>' if qa else ''}</blockquote>")
        elif btype == "callout":
            ct = str(data.get("title") or "").strip()
            cb = str(data.get("text") or "").strip()
            if ct:
                text_parts.append(ct)
            if cb:
                text_parts.append(cb)
        elif btype == "list":
            items = [str(it or "").strip() for it in (data.get("items") or []) if str(it or "").strip()]
            text_parts.extend(items)
            if items:
                tag = "ol" if data.get("style") == "ordered" else "ul"
                html_parts.append(f"<{tag}>" + "".join(f"<li>{html.escape(x)}</li>" for x in items) + f"</{tag}>")
        elif btype == "cta":
            for k in ("title", "text", "button_text"):
                v = str(data.get(k) or "").strip()
                if v:
                    text_parts.append(v)
        elif btype == "faq":
            for fq in (data.get("items") or []):
                if isinstance(fq, dict):
                    q_txt = str(fq.get("question") or "").strip()
                    a_txt = str(fq.get("answer") or "").strip()
                    if q_txt:
                        text_parts.append(q_txt)
                    if a_txt:
                        text_parts.append(a_txt)
        elif btype == "html":
            raw_c = str(data.get("code") or "")
            if raw_c:
                text_parts.append(_strip_html(raw_c))
                html_parts.append(raw_c)

    if not text_parts and fallback_html:
        text_parts.append(_strip_html(fallback_html))

    full_plain = " ".join(text_parts).strip()
    words = [w for w in re.split(r"\s+", full_plain) if w]
    word_count = len(words)
    reading_time_min = max(1, int(math.ceil(word_count / 200.0))) if word_count > 0 else 1
    return {
        "word_count": word_count,
        "reading_time_min": reading_time_min,
        "toc": toc,
        "compiled_html": "\n".join(html_parts) if html_parts else fallback_html,
        "plain_excerpt_fallback": full_plain[:220],
    }


async def ensure_indexes(db):
    try:
        await db.blog_posts.create_index("post_id", unique=True)
        await db.blog_posts.create_index("slug", unique=True)
        await db.blog_posts.create_index([("status", 1), ("published_at", -1)])
        await db.blog_posts.create_index("category_id")
        await db.blog_posts.create_index("tags")
        await db.blog_categories.create_index("category_id", unique=True)
        await db.blog_categories.create_index("slug", unique=True)
        await db.blog_comments.create_index("comment_id", unique=True)
        await db.blog_comments.create_index([("post_id", 1), ("status", 1), ("created_at", -1)])
        # Seed categorias padrao se estiver vazio
        if await db.blog_categories.count_documents({}) == 0:
            now = _now_iso()
            docs = [
                {
                    "category_id": _gen_id("bcat_"),
                    "name": c["name"],
                    "slug": c["slug"],
                    "color": c["color"],
                    "description": c["description"],
                    "order": c["order"],
                    "seo_title": f"{c['name']} | Blog OxxPharma",
                    "seo_description": c["description"],
                    "created_at": now,
                }
                for c in DEFAULT_BLOG_CATEGORIES
            ]
            await db.blog_categories.insert_many(docs)
    except Exception as e:
        logger.warning(f"blog.ensure_indexes falhou: {e}")


async def _promote_due_scheduled_posts(db):
    """Publica automaticamente artigos agendados cujo horario ja chegou."""
    now = _now_iso()
    try:
        await db.blog_posts.update_many(
            {"status": "scheduled", "scheduled_for": {"$lte": now, "$ne": None}},
            {"$set": {"status": "published", "published_at": now, "updated_at": now}},
        )
    except Exception:
        pass


# ==================== AUTH DEPS ====================

async def _admin_dep(request: Request):
    get_user = _deps.get("get_current_user")
    is_admin = _deps.get("is_admin_level")
    if not get_user or not is_admin:
        raise HTTPException(status_code=500, detail="blog deps nao configuradas")
    user = await get_user(request)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Acesso negado")
    return user


# ==================== SCHEMAS ====================

class BlogPostPayload(BaseModel):
    title: str
    slug: Optional[str] = None
    subtitle: Optional[str] = None
    excerpt: Optional[str] = None
    featured_image: Optional[str] = None
    featured_image_alt: Optional[str] = None
    featured_image_caption: Optional[str] = None
    blocks: List[Dict[str, Any]] = []
    content_html: Optional[str] = None
    category_id: Optional[str] = None
    tags: List[str] = []
    author_name: Optional[str] = None
    author_bio: Optional[str] = None
    status: str = "draft"  # draft | published | scheduled | archived
    scheduled_for: Optional[str] = None
    published_at: Optional[str] = None
    featured: bool = False
    pinned: bool = False
    allow_comments: bool = True
    # SEO
    focus_keyword: Optional[str] = None
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    seo_keywords: Optional[str] = None
    canonical_url: Optional[str] = None
    og_image: Optional[str] = None
    noindex: bool = False
    schema_type: str = "BlogPosting"


class BlogCategoryPayload(BaseModel):
    name: str
    slug: Optional[str] = None
    description: Optional[str] = None
    color: Optional[str] = "#f97316"
    order: int = 0
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None


class BlogCommentCreate(BaseModel):
    author_name: Optional[str] = None
    author_email: Optional[str] = None
    content: str


class BlogCommentModeration(BaseModel):
    status: str  # approved | rejected | pending


# ==================== PUBLIC ENDPOINTS ====================

@public_router.get("/categories")
async def public_list_blog_categories(request: Request):
    db = request.app.db
    await _promote_due_scheduled_posts(db)
    cats = await db.blog_categories.find({}, {"_id": 0}).sort("order", 1).to_list(100)
    # Contagem de posts publicados por categoria
    pipeline = [
        {"$match": {"status": "published"}},
        {"$group": {"_id": "$category_id", "count": {"$sum": 1}}},
    ]
    counts = {row["_id"]: row["count"] async for row in db.blog_posts.aggregate(pipeline)}
    for c in cats:
        c["posts_count"] = counts.get(c["category_id"], 0)
    return {"categories": cats}


@public_router.get("/tags")
async def public_list_blog_tags(request: Request):
    db = request.app.db
    await _promote_due_scheduled_posts(db)
    pipeline = [
        {"$match": {"status": "published"}},
        {"$unwind": "$tags"},
        {"$group": {"_id": "$tags", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 40},
    ]
    tags = [{"tag": row["_id"], "count": row["count"]} async for row in db.blog_posts.aggregate(pipeline) if row.get("_id")]
    return {"tags": tags}


@public_router.get("/posts")
async def public_list_blog_posts(
    request: Request,
    category: Optional[str] = None,
    tag: Optional[str] = None,
    search: Optional[str] = None,
    featured: Optional[bool] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(12, ge=1, le=50),
):
    db = request.app.db
    await _promote_due_scheduled_posts(db)

    q: Dict[str, Any] = {"status": "published"}
    active_category = None
    if category and category.strip():
        cat = await db.blog_categories.find_one(
            {"$or": [{"slug": category.strip()}, {"category_id": category.strip()}]},
            {"_id": 0},
        )
        if cat:
            active_category = cat
            q["category_id"] = cat["category_id"]
        else:
            q["category_slug"] = category.strip()
    if tag and tag.strip():
        q["tags"] = tag.strip().lower()
    if featured is not None:
        q["featured"] = bool(featured)
    if search and search.strip():
        rx = {"$regex": search.strip(), "$options": "i"}
        q["$or"] = [
            {"title": rx},
            {"subtitle": rx},
            {"excerpt": rx},
            {"tags": rx},
            {"content_html": rx},
        ]

    total = await db.blog_posts.count_documents(q)
    skip = (page - 1) * limit
    proj = {
        "_id": 0,
        "blocks": 0,
        "content_html": 0,
    }
    posts = await db.blog_posts.find(q, proj).sort([("pinned", -1), ("published_at", -1), ("created_at", -1)]).skip(skip).limit(limit).to_list(limit)

    # Destaque principal (para a página inicial do blog sem filtros)
    featured_post = None
    if page == 1 and not category and not tag and not search:
        featured_post = await db.blog_posts.find_one(
            {"status": "published", "featured": True},
            proj,
            sort=[("pinned", -1), ("published_at", -1)],
        )

    return {
        "posts": posts,
        "featured_post": featured_post,
        "active_category": active_category,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
    }


@public_router.get("/posts/{slug_or_id}")
async def public_get_blog_post(
    slug_or_id: str,
    request: Request,
    preview: bool = Query(False),
):
    db = request.app.db
    await _promote_due_scheduled_posts(db)

    post = await db.blog_posts.find_one(
        {"$or": [{"slug": slug_or_id}, {"post_id": slug_or_id}]},
        {"_id": 0},
    )
    if not post:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")

    if post.get("status") != "published":
        # Só permite preview para admin autenticado
        is_allowed = False
        if preview:
            try:
                get_opt = _deps.get("get_optional_user")
                is_admin = _deps.get("is_admin_level")
                u = await get_opt(request) if get_opt else None
                if u and is_admin and is_admin(u):
                    is_allowed = True
            except Exception:
                pass
        if not is_allowed:
            raise HTTPException(status_code=404, detail="Artigo não encontrado")
    else:
        # Incrementa visualizações apenas para artigos publicados (fora de preview)
        await db.blog_posts.update_one({"post_id": post["post_id"]}, {"$inc": {"views_count": 1}})
        post["views_count"] = int(post.get("views_count") or 0) + 1

    # Enriquecer blocos de vitrine de produtos com dados frescos do catálogo
    prod_ids = set()
    for blk in (post.get("blocks") or []):
        if isinstance(blk, dict) and blk.get("type") == "product_showcase":
            for pid in ((blk.get("data") or {}).get("product_ids") or []):
                if pid:
                    prod_ids.add(str(pid))
    products_map: Dict[str, dict] = {}
    if prod_ids:
        prods = await db.products.find(
            {"product_id": {"$in": list(prod_ids)}, "active": True},
            {"_id": 0, "product_id": 1, "name": 1, "slug": 1, "price": 1, "discount_price": 1, "images": 1, "brand": 1},
        ).to_list(50)
        products_map = {p["product_id"]: p for p in prods}

    # Artigos relacionados (mesma categoria ou recentes)
    rel_q: Dict[str, Any] = {"status": "published", "post_id": {"$ne": post["post_id"]}}
    if post.get("category_id"):
        rel_q["category_id"] = post["category_id"]
    related = await db.blog_posts.find(
        rel_q,
        {"_id": 0, "blocks": 0, "content_html": 0},
    ).sort("published_at", -1).limit(3).to_list(3)
    if len(related) < 3:
        existing_ids = {post["post_id"]} | {r["post_id"] for r in related}
        extra = await db.blog_posts.find(
            {"status": "published", "post_id": {"$nin": list(existing_ids)}},
            {"_id": 0, "blocks": 0, "content_html": 0},
        ).sort("published_at", -1).limit(3 - len(related)).to_list(3)
        related.extend(extra)

    # Comentários aprovados
    comments = await db.blog_comments.find(
        {"post_id": post["post_id"], "status": "approved"},
        {"_id": 0, "author_email": 0},
    ).sort("created_at", -1).to_list(100)

    return {
        "post": post,
        "products_map": products_map,
        "related": related,
        "comments": comments,
    }


@public_router.post("/posts/{post_id}/comments")
async def public_create_comment(post_id: str, body: BlogCommentCreate, request: Request):
    db = request.app.db
    post = await db.blog_posts.find_one({"post_id": post_id, "status": "published"}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")
    if not post.get("allow_comments", True):
        raise HTTPException(status_code=400, detail="Comentários desativados para este artigo")

    content = (body.content or "").strip()
    if len(content) < 3:
        raise HTTPException(status_code=400, detail="Escreva um comentário com pelo menos 3 caracteres")

    get_opt = _deps.get("get_optional_user")
    is_admin = _deps.get("is_admin_level")
    auth_user = await get_opt(request) if get_opt else None

    a_name = (body.author_name or (auth_user.get("name") if auth_user else "") or "").strip()[:100]
    a_email = ((body.author_email or (auth_user.get("email") if auth_user else "") or "").strip().lower() or None)
    if not a_name:
        raise HTTPException(status_code=400, detail="Informe seu nome")

    auto_approve = bool(auth_user and is_admin and is_admin(auth_user))
    doc = {
        "comment_id": _gen_id("bcmt_"),
        "post_id": post_id,
        "post_title": post.get("title"),
        "post_slug": post.get("slug"),
        "user_id": auth_user.get("user_id") if auth_user else None,
        "author_name": a_name,
        "author_email": a_email,
        "content": content[:2000],
        "status": "approved" if auto_approve else "pending",
        "created_at": _now_iso(),
    }
    await db.blog_comments.insert_one(dict(doc))
    doc.pop("author_email", None)
    return {
        "ok": True,
        "comment": doc,
        "message": "Comentário publicado!" if auto_approve else "Comentário enviado! Ele aparecerá assim que for aprovado pela moderação.",
    }


# ==================== ADMIN ENDPOINTS ====================

@admin_router.get("/posts")
async def admin_list_blog_posts(
    request: Request,
    status: str = "all",
    category_id: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    user: dict = Depends(_admin_dep),
):
    db = request.app.db
    await _promote_due_scheduled_posts(db)

    q: Dict[str, Any] = {}
    if status and status != "all":
        q["status"] = status
    if category_id:
        q["category_id"] = category_id
    if search and search.strip():
        rx = {"$regex": search.strip(), "$options": "i"}
        q["$or"] = [{"title": rx}, {"slug": rx}, {"tags": rx}, {"author_name": rx}]

    total = await db.blog_posts.count_documents(q)
    skip = (page - 1) * limit
    posts = await db.blog_posts.find(
        q,
        {"_id": 0, "blocks": 0, "content_html": 0},
    ).sort([("pinned", -1), ("updated_at", -1), ("created_at", -1)]).skip(skip).limit(limit).to_list(limit)

    published_cnt = await db.blog_posts.count_documents({"status": "published"})
    draft_cnt = await db.blog_posts.count_documents({"status": "draft"})
    scheduled_cnt = await db.blog_posts.count_documents({"status": "scheduled"})
    pending_comments = await db.blog_comments.count_documents({"status": "pending"})

    views_agg = await db.blog_posts.aggregate([
        {"$group": {"_id": None, "total_views": {"$sum": {"$ifNull": ["$views_count", 0]}}}},
    ]).to_list(1)
    total_views = int((views_agg[0] or {}).get("total_views") or 0) if views_agg else 0

    return {
        "posts": posts,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
        "kpis": {
            "total": published_cnt + draft_cnt + scheduled_cnt,
            "published": published_cnt,
            "draft": draft_cnt,
            "scheduled": scheduled_cnt,
            "total_views": total_views,
            "pending_comments": pending_comments,
        },
    }


@admin_router.get("/posts/{post_id}")
async def admin_get_blog_post(post_id: str, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    post = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not post:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")
    return {"post": post}


async def _build_post_document(db, data: BlogPostPayload, user: dict, existing: Optional[dict] = None) -> dict:
    title = (data.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="O título do artigo é obrigatório")

    exclude_id = existing["post_id"] if existing else None
    slug = await _ensure_unique_slug(db, "blog_posts", data.slug or title, "post_id", exclude_id=exclude_id)

    cat_name = None
    cat_slug = None
    cat_color = None
    if data.category_id:
        cat = await db.blog_categories.find_one({"category_id": data.category_id}, {"_id": 0})
        if cat:
            cat_name = cat.get("name")
            cat_slug = cat.get("slug")
            cat_color = cat.get("color")

    clean_tags = []
    seen_t = set()
    for t in (data.tags or []):
        s = str(t or "").strip().lower()
        if s and s not in seen_t:
            seen_t.add(s)
            clean_tags.append(s[:50])

    blocks = data.blocks if isinstance(data.blocks, list) else []
    metrics = _extract_metrics_and_toc(blocks, data.content_html or "")

    status = (data.status or "draft").strip().lower()
    if status not in ("draft", "published", "scheduled", "archived"):
        status = "draft"

    now = _now_iso()
    published_at = data.published_at or (existing.get("published_at") if existing else None)
    if status == "published" and not published_at:
        published_at = now
    scheduled_for = data.scheduled_for if status == "scheduled" else None

    excerpt = (data.excerpt or "").strip() or metrics["plain_excerpt_fallback"]

    schema_type = data.schema_type if data.schema_type in ("BlogPosting", "Article", "NewsArticle", "HowTo") else "BlogPosting"

    return {
        "title": title,
        "slug": slug,
        "subtitle": (data.subtitle or "").strip() or None,
        "excerpt": excerpt,
        "featured_image": (data.featured_image or "").strip() or None,
        "featured_image_alt": (data.featured_image_alt or "").strip() or title,
        "featured_image_caption": (data.featured_image_caption or "").strip() or None,
        "blocks": blocks,
        "content_html": metrics["compiled_html"],
        "toc": metrics["toc"],
        "word_count": metrics["word_count"],
        "reading_time_min": metrics["reading_time_min"],
        "category_id": data.category_id or None,
        "category_name": cat_name,
        "category_slug": cat_slug,
        "category_color": cat_color,
        "tags": clean_tags,
        "author_id": (existing.get("author_id") if existing else None) or user.get("user_id"),
        "author_name": (data.author_name or "").strip() or (existing.get("author_name") if existing else None) or user.get("name") or "Equipe OxxPharma",
        "author_bio": (data.author_bio or "").strip() or None,
        "status": status,
        "published_at": published_at,
        "scheduled_for": scheduled_for,
        "featured": bool(data.featured),
        "pinned": bool(data.pinned),
        "allow_comments": bool(data.allow_comments),
        # SEO
        "focus_keyword": (data.focus_keyword or "").strip() or None,
        "seo_title": (data.seo_title or "").strip() or f"{title} | Blog OxxPharma",
        "seo_description": (data.seo_description or "").strip() or excerpt[:160],
        "seo_keywords": (data.seo_keywords or "").strip() or ", ".join(clean_tags),
        "canonical_url": (data.canonical_url or "").strip() or None,
        "og_image": (data.og_image or "").strip() or (data.featured_image or "").strip() or None,
        "noindex": bool(data.noindex),
        "schema_type": schema_type,
        "updated_at": now,
    }


@admin_router.post("/posts")
async def admin_create_blog_post(data: BlogPostPayload, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    fields = await _build_post_document(db, data, user, existing=None)
    now = _now_iso()
    doc = {
        "post_id": _gen_id("post_"),
        "views_count": 0,
        "created_at": now,
        **fields,
    }
    await db.blog_posts.insert_one(dict(doc))
    return {"ok": True, "post": doc}


@admin_router.put("/posts/{post_id}")
async def admin_update_blog_post(post_id: str, data: BlogPostPayload, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    existing = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")
    fields = await _build_post_document(db, data, user, existing=existing)
    await db.blog_posts.update_one({"post_id": post_id}, {"$set": fields})
    updated = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    return {"ok": True, "post": updated}


@admin_router.post("/posts/{post_id}/duplicate")
async def admin_duplicate_blog_post(post_id: str, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    orig = await db.blog_posts.find_one({"post_id": post_id}, {"_id": 0})
    if not orig:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")
    now = _now_iso()
    new_title = f"{orig['title']} (Cópia)"
    new_slug = await _ensure_unique_slug(db, "blog_posts", f"{orig['slug']}-copia", "post_id")
    copy_doc = {
        **orig,
        "post_id": _gen_id("post_"),
        "title": new_title,
        "slug": new_slug,
        "status": "draft",
        "published_at": None,
        "scheduled_for": None,
        "views_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    await db.blog_posts.insert_one(dict(copy_doc))
    return {"ok": True, "post": copy_doc}


@admin_router.delete("/posts/{post_id}")
async def admin_delete_blog_post(post_id: str, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    res = await db.blog_posts.delete_one({"post_id": post_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Artigo não encontrado")
    await db.blog_comments.delete_many({"post_id": post_id})
    return {"ok": True, "deleted": True}


# ==================== ADMIN CATEGORIES ====================

@admin_router.get("/categories")
async def admin_list_blog_categories(request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    cats = await db.blog_categories.find({}, {"_id": 0}).sort("order", 1).to_list(200)
    pipeline = [{"$group": {"_id": "$category_id", "count": {"$sum": 1}}}]
    counts = {row["_id"]: row["count"] async for row in db.blog_posts.aggregate(pipeline)}
    for c in cats:
        c["posts_count"] = counts.get(c["category_id"], 0)
    return {"categories": cats}


@admin_router.post("/categories")
async def admin_create_blog_category(data: BlogCategoryPayload, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Nome da categoria é obrigatório")
    slug = await _ensure_unique_slug(db, "blog_categories", data.slug or name, "category_id")
    doc = {
        "category_id": _gen_id("bcat_"),
        "name": name,
        "slug": slug,
        "description": (data.description or "").strip() or None,
        "color": (data.color or "#f97316").strip(),
        "order": int(data.order or 0),
        "seo_title": (data.seo_title or "").strip() or f"{name} | Blog OxxPharma",
        "seo_description": (data.seo_description or "").strip() or (data.description or "").strip() or None,
        "created_at": _now_iso(),
    }
    await db.blog_categories.insert_one(dict(doc))
    return {"ok": True, "category": doc}


@admin_router.put("/categories/{category_id}")
async def admin_update_blog_category(category_id: str, data: BlogCategoryPayload, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    existing = await db.blog_categories.find_one({"category_id": category_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Nome da categoria é obrigatório")
    slug = await _ensure_unique_slug(db, "blog_categories", data.slug or name, "category_id", exclude_id=category_id)
    updates = {
        "name": name,
        "slug": slug,
        "description": (data.description or "").strip() or None,
        "color": (data.color or "#f97316").strip(),
        "order": int(data.order or 0),
        "seo_title": (data.seo_title or "").strip() or f"{name} | Blog OxxPharma",
        "seo_description": (data.seo_description or "").strip() or (data.description or "").strip() or None,
        "updated_at": _now_iso(),
    }
    await db.blog_categories.update_one({"category_id": category_id}, {"$set": updates})
    await db.blog_posts.update_many(
        {"category_id": category_id},
        {"$set": {"category_name": name, "category_slug": slug, "category_color": updates["color"]}},
    )
    updated = await db.blog_categories.find_one({"category_id": category_id}, {"_id": 0})
    return {"ok": True, "category": updated}


@admin_router.delete("/categories/{category_id}")
async def admin_delete_blog_category(category_id: str, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    res = await db.blog_categories.delete_one({"category_id": category_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Categoria não encontrada")
    await db.blog_posts.update_many(
        {"category_id": category_id},
        {"$set": {"category_id": None, "category_name": None, "category_slug": None, "category_color": None}},
    )
    return {"ok": True, "deleted": True}


# ==================== ADMIN COMMENTS MODERATION ====================

@admin_router.get("/comments")
async def admin_list_blog_comments(
    request: Request,
    status: str = "all",
    page: int = Query(1, ge=1),
    limit: int = Query(30, ge=1, le=100),
    user: dict = Depends(_admin_dep),
):
    db = request.app.db
    q: Dict[str, Any] = {}
    if status and status != "all":
        q["status"] = status
    total = await db.blog_comments.count_documents(q)
    skip = (page - 1) * limit
    comments = await db.blog_comments.find(q, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    return {"comments": comments, "total": total, "page": page}


@admin_router.put("/comments/{comment_id}")
async def admin_moderate_blog_comment(
    comment_id: str,
    body: BlogCommentModeration,
    request: Request,
    user: dict = Depends(_admin_dep),
):
    db = request.app.db
    st = (body.status or "").strip().lower()
    if st not in ("approved", "rejected", "pending"):
        raise HTTPException(status_code=400, detail="Status inválido")
    res = await db.blog_comments.update_one(
        {"comment_id": comment_id},
        {"$set": {"status": st, "moderated_by": user.get("email"), "moderated_at": _now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    return {"ok": True, "status": st}


@admin_router.delete("/comments/{comment_id}")
async def admin_delete_blog_comment(comment_id: str, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    res = await db.blog_comments.delete_one({"comment_id": comment_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Comentário não encontrado")
    return {"ok": True, "deleted": True}


def register_blog_routes(app, deps: Dict[str, Any]):
    _deps["get_current_user"] = deps["get_current_user"]
    _deps["get_optional_user"] = deps["get_optional_user"]
    _deps["is_admin_level"] = deps["is_admin_level"]
    app.include_router(public_router)
    app.include_router(admin_router)
