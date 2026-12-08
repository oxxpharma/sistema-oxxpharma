"""
Monitoramento de Carrinhos Abandonados (LGPD-compliant) — OxxPharma
Coleta metadados legítimos de carrinhos em aberto (usuário logado, dados preenchidos no site,
itens, subtotal, CEP/localização, dispositivo, página e UTM), permite recuperação via
e-mail (3 modelos prontos editáveis) e botão direto de WhatsApp.
"""

import os
import re
import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Depends, Query
from pydantic import BaseModel

import email_service
import discount_rules_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["abandoned-carts"])

_deps: Dict[str, Any] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _gen_id(prefix: str = "abcart_") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def _app_url() -> str:
    url = (os.environ.get("APP_URL") or os.environ.get("FRONTEND_URL") or "https://oxxpharma.com.br").rstrip("/")
    if not url or "localhost" in url:
        return "https://oxxpharma.com.br"
    return url


def _detect_device(ua: str) -> str:
    s = (ua or "").lower()
    if any(k in s for k in ("iphone", "android", "mobile", "ipad", "tablet")):
        return "Celular / Tablet"
    return "Computador"


def _clean_phone_br(phone: Optional[str]) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if not digits:
        return ""
    if len(digits) in (10, 11):
        return "55" + digits
    return digits


ABANDONED_EMAIL_TEMPLATES = [
    {
        "id": "gentle_reminder",
        "name": "1. Lembrete Gentil",
        "badge": "Amigável",
        "subject": "Você deixou alguns itens no seu carrinho na OxxPharma 🛒",
        "intro": (
            "Olá {{customer_name}}, tudo bem? Notamos que você separou alguns produtos especiais no seu carrinho, "
            "mas ainda não concluiu o pedido. Eles continuam aguardando por você!"
        ),
        "cta_text": "Voltar para o meu carrinho",
        "footer_note": "Clique no botão acima para retomar de onde parou de forma rápida e segura.",
    },
    {
        "id": "urgency_stock",
        "name": "2. Estoque Limitado / Urgência",
        "badge": "Alta Conversão",
        "subject": "Seus produtos na OxxPharma ainda estão disponíveis (garanta já!) ⏳",
        "intro": (
            "Olá {{customer_name}}! Os itens que você escolheu têm alta procura e não podemos garantir a reserva "
            "por muito tempo. Finalize sua compra agora para garantir o envio rápido!"
        ),
        "cta_text": "Finalizar minha compra agora",
        "footer_note": "Se tiver qualquer dúvida sobre frete ou forma de pagamento, basta responder a este e-mail.",
    },
    {
        "id": "consultative_help",
        "name": "3. Atendimento & Ajuda Personalizada",
        "badge": "Consultivo",
        "subject": "Ficou com alguma dúvida sobre seu pedido na OxxPharma? 💬",
        "intro": (
            "Olá {{customer_name}}! Vimos que você visitou nossa loja e montou seu carrinho, mas não finalizou. "
            "Se teve alguma dificuldade no pagamento, frete ou quer tirar dúvidas sobre os produtos com nossa equipe, "
            "estamos à disposição para ajudar!"
        ),
        "cta_text": "Retomar meu pedido",
        "footer_note": "Conte sempre com a equipe farmacêutica e de atendimento da OxxPharma.",
    },
]


async def ensure_indexes(db):
    try:
        await db.abandoned_carts.create_index("cart_id", unique=True)
        await db.abandoned_carts.create_index("session_id")
        await db.abandoned_carts.create_index("user_id")
        await db.abandoned_carts.create_index("customer_email")
        await db.abandoned_carts.create_index([("status", 1), ("last_activity_at", -1)])
    except Exception as e:
        logger.warning(f"abandoned_carts.ensure_indexes falhou: {e}")


async def mark_cart_recovered(
    db,
    user_id: Optional[str] = None,
    email: Optional[str] = None,
    session_id: Optional[str] = None,
    order_id: Optional[str] = None,
):
    """Marca carrinhos abandonados abertos do cliente como recuperados ao finalizar um pedido."""
    conds = []
    if user_id:
        conds.append({"user_id": user_id})
    if email:
        conds.append({"customer_email": email.strip().lower()})
    if session_id:
        conds.append({"session_id": session_id})
    if not conds:
        return
    try:
        await db.abandoned_carts.update_many(
            {"$or": conds, "status": {"$in": ["active", "abandoned", "contacted"]}},
            {
                "$set": {
                    "status": "recovered",
                    "recovered_order_id": order_id,
                    "recovered_at": _now_iso(),
                    "updated_at": _now_iso(),
                }
            },
        )
    except Exception as e:
        logger.warning(f"mark_cart_recovered falhou: {e}")


class AbandonedCartTrackIn(BaseModel):
    session_id: str
    items: List[Dict[str, Any]] = []
    subtotal: float = 0.0
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    cep: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    last_page: Optional[str] = None
    referrer: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None
    screen: Optional[str] = None
    language: Optional[str] = None
    timezone_name: Optional[str] = None


@router.post("/abandoned-carts/track")
async def track_abandoned_cart(body: AbandonedCartTrackIn, request: Request):
    """Endpoint público/autenticado para registrar/atualizar carrinhos em andamento (LGPD)."""
    db = request.app.db
    get_opt_user = _deps.get("get_optional_user")
    user = await get_opt_user(request) if get_opt_user else None

    sid = (body.session_id or "").strip()[:80]
    if not sid:
        return {"ok": False, "reason": "missing_session_id"}

    now = _now_iso()
    user_id = user.get("user_id") if user else None

    # Localiza registro aberto existente para este usuario ou sessao
    find_or = [{"session_id": sid}]
    if user_id:
        find_or.append({"user_id": user_id})
    existing = await db.abandoned_carts.find_one(
        {"$or": find_or, "status": {"$in": ["active", "abandoned", "contacted"]}},
        {"_id": 0},
    )

    clean_items = []
    calc_sub = 0.0
    for it in (body.items or [])[:50]:
        qty = int(it.get("quantity") or 1)
        price = round(float(it.get("price") or 0), 2)
        if qty <= 0:
            continue
        line_tot = round(float(it.get("total") or (price * qty)), 2)
        calc_sub = round(calc_sub + line_tot, 2)
        clean_items.append({
            "product_id": it.get("product_id"),
            "name": (it.get("name") or "Produto")[:160],
            "image": it.get("image"),
            "price": price,
            "quantity": qty,
            "total": line_tot,
            "sku": it.get("sku"),
            "variation_id": it.get("variation_id"),
            "variation_label": it.get("variation_label"),
        })

    # Se esvaziou o carrinho, nao marca como abandonado
    if not clean_items:
        if existing:
            await db.abandoned_carts.update_one(
                {"cart_id": existing["cart_id"]},
                {"$set": {"status": "cleared", "items": [], "subtotal": 0.0, "updated_at": now}},
            )
        return {"ok": True, "tracked": False}

    subtotal = round(float(body.subtotal or calc_sub), 2)

    # Enriquecimento LGPD: prioriza dados do usuario autenticado, fallback para hint/cache do proprio site
    c_name = (user.get("name") if user else None) or body.customer_name or (existing.get("customer_name") if existing else None)
    c_email = (user.get("email") if user else None) or body.customer_email or (existing.get("customer_email") if existing else None)
    c_phone = (user.get("phone") if user else None) or body.customer_phone or (existing.get("customer_phone") if existing else None)
    if c_email:
        c_email = str(c_email).strip().lower()

    # Endereco / localizacao
    c_cep = body.cep or (existing.get("cep") if existing else None)
    c_city = body.city or (existing.get("city") if existing else None)
    c_state = body.state or (existing.get("state") if existing else None)

    if user and (not c_cep or not c_city or not c_state):
        addrs = user.get("addresses") or []
        def_a = next((a for a in addrs if a.get("is_default")), addrs[0] if addrs else None)
        if def_a:
            c_cep = c_cep or def_a.get("zip_code")
            c_city = c_city or def_a.get("city")
            c_state = c_state or def_a.get("state")
            c_phone = c_phone or def_a.get("phone")

    if c_cep and not c_state:
        c_state = discount_rules_service.extract_state_from_address_or_cep(None, c_cep)

    # IP e dispositivo
    ip_addr = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "")
    ua = (request.headers.get("user-agent") or "")[:300]
    device = _detect_device(ua)

    doc_fields = {
        "session_id": sid,
        "user_id": user_id or (existing.get("user_id") if existing else None),
        "customer_name": (c_name or "").strip() or None,
        "customer_email": c_email or None,
        "customer_phone": (c_phone or "").strip() or None,
        "items": clean_items,
        "items_count": sum(i["quantity"] for i in clean_items),
        "subtotal": subtotal,
        "cep": (c_cep or "").strip() or None,
        "city": (c_city or "").strip() or None,
        "state": (c_state or "").strip().upper() or None,
        "ip_address": ip_addr or None,
        "user_agent": ua or None,
        "device_type": device,
        "last_page": (body.last_page or "")[:200] or None,
        "referrer": (body.referrer or (existing.get("referrer") if existing else "") or "")[:300] or None,
        "utm_source": body.utm_source or (existing.get("utm_source") if existing else None),
        "utm_medium": body.utm_medium or (existing.get("utm_medium") if existing else None),
        "utm_campaign": body.utm_campaign or (existing.get("utm_campaign") if existing else None),
        "screen": body.screen or (existing.get("screen") if existing else None),
        "language": body.language or (existing.get("language") if existing else None),
        "timezone_name": body.timezone_name or (existing.get("timezone_name") if existing else None),
        "last_activity_at": now,
        "updated_at": now,
    }

    if existing:
        await db.abandoned_carts.update_one(
            {"cart_id": existing["cart_id"]},
            {"$set": doc_fields},
        )
        return {"ok": True, "tracked": True, "cart_id": existing["cart_id"]}

    new_doc = {
        "cart_id": _gen_id("abcart_"),
        "status": "active",
        "contact_history": [],
        "created_at": now,
        **doc_fields,
    }
    await db.abandoned_carts.insert_one(new_doc)
    return {"ok": True, "tracked": True, "cart_id": new_doc["cart_id"]}


# ==================== ADMIN ENDPOINTS ====================

async def _admin_dep(request: Request):
    get_user = _deps.get("get_current_user")
    is_admin = _deps.get("is_admin_level")
    if not get_user or not is_admin:
        raise HTTPException(status_code=500, detail="abandoned_carts deps nao configuradas")
    user = await get_user(request)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Acesso negado")
    return user


@router.get("/admin/abandoned-carts/templates")
async def admin_list_abandoned_templates(user: dict = Depends(_admin_dep)):
    return {"templates": ABANDONED_EMAIL_TEMPLATES}


@router.get("/admin/abandoned-carts")
async def admin_list_abandoned_carts(
    request: Request,
    status: str = "all",
    search: Optional[str] = None,
    min_minutes: int = Query(0, ge=0, le=43200),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    user: dict = Depends(_admin_dep),
):
    db = request.app.db
    q: Dict[str, Any] = {"status": {"$ne": "cleared"}, "items.0": {"$exists": True}}

    if status == "abandoned":
        q["status"] = {"$in": ["active", "abandoned"]}
    elif status in ("contacted", "recovered"):
        q["status"] = status

    if min_minutes > 0 and status != "recovered":
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=min_minutes)).isoformat()
        q["last_activity_at"] = {"$lte": cutoff}

    if search and search.strip():
        s = search.strip()
        q["$or"] = [
            {"customer_name": {"$regex": s, "$options": "i"}},
            {"customer_email": {"$regex": s, "$options": "i"}},
            {"customer_phone": {"$regex": s, "$options": "i"}},
            {"city": {"$regex": s, "$options": "i"}},
            {"cep": {"$regex": s, "$options": "i"}},
            {"items.name": {"$regex": s, "$options": "i"}},
        ]

    total = await db.abandoned_carts.count_documents(q)
    carts = await db.abandoned_carts.find(q, {"_id": 0}).sort("last_activity_at", -1).skip((page - 1) * limit).limit(limit).to_list(limit)

    # Enriquecimento extra a partir do cadastro de usuarios caso tenha email ou user_id
    uids = list({c["user_id"] for c in carts if c.get("user_id")})
    emails = list({c["customer_email"] for c in carts if c.get("customer_email") and not c.get("user_id")})
    user_map_id: Dict[str, Dict] = {}
    user_map_email: Dict[str, Dict] = {}
    if uids or emails:
        u_or = []
        if uids:
            u_or.append({"user_id": {"$in": uids}})
        if emails:
            u_or.append({"email": {"$in": emails}})
        async for u in db.users.find({"$or": u_or}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "phone": 1, "cpf": 1, "addresses": 1}):
            if u.get("user_id"):
                user_map_id[u["user_id"]] = u
            if u.get("email"):
                user_map_email[u["email"].lower()] = u

    for c in carts:
        u = user_map_id.get(c.get("user_id")) or user_map_email.get((c.get("customer_email") or "").lower())
        if u:
            c["customer_name"] = c.get("customer_name") or u.get("name")
            c["customer_email"] = c.get("customer_email") or u.get("email")
            c["customer_phone"] = c.get("customer_phone") or u.get("phone")
            c["customer_cpf"] = u.get("cpf")
            if not c.get("city") or not c.get("cep"):
                addrs = u.get("addresses") or []
                da = next((a for a in addrs if a.get("is_default")), addrs[0] if addrs else None)
                if da:
                    c["cep"] = c.get("cep") or da.get("zip_code")
                    c["city"] = c.get("city") or da.get("city")
                    c["state"] = c.get("state") or da.get("state")
                    c["customer_phone"] = c.get("customer_phone") or da.get("phone")

    # KPIs agregados
    base_non_cleared = {"status": {"$ne": "cleared"}, "items.0": {"$exists": True}}
    all_docs = await db.abandoned_carts.find(
        base_non_cleared,
        {"_id": 0, "status": 1, "subtotal": 1, "customer_email": 1, "customer_phone": 1},
    ).to_list(5000)

    open_carts = [d for d in all_docs if d.get("status") in ("active", "abandoned", "contacted")]
    recovered = [d for d in all_docs if d.get("status") == "recovered"]
    contacted = [d for d in all_docs if d.get("status") == "contacted"]
    total_all = len(open_carts) + len(recovered)
    stats = {
        "total_abandoned": len(open_carts),
        "total_value_abandoned": round(sum(float(d.get("subtotal") or 0) for d in open_carts), 2),
        "total_contacted": len(contacted),
        "total_recovered": len(recovered),
        "recovered_value": round(sum(float(d.get("subtotal") or 0) for d in recovered), 2),
        "recovery_rate_pct": round((len(recovered) / total_all) * 100, 1) if total_all > 0 else 0.0,
        "with_email": sum(1 for d in open_carts if d.get("customer_email")),
        "with_phone": sum(1 for d in open_carts if d.get("customer_phone")),
    }

    return {
        "carts": carts,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
        "stats": stats,
    }


class SendAbandonedEmailIn(BaseModel):
    template_id: str = "gentle_reminder"
    subject: Optional[str] = None
    intro_text: Optional[str] = None
    cta_text: Optional[str] = None
    coupon_code: Optional[str] = None


@router.post("/admin/abandoned-carts/{cart_id}/send-email")
async def admin_send_abandoned_email(cart_id: str, body: SendAbandonedEmailIn, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    cart = await db.abandoned_carts.find_one({"cart_id": cart_id}, {"_id": 0})
    if not cart:
        raise HTTPException(status_code=404, detail="Carrinho abandonado não encontrado")

    to_email = (cart.get("customer_email") or "").strip()
    if not to_email:
        raise HTTPException(status_code=400, detail="Este carrinho não possui e-mail coletado.")

    tpl = next((t for t in ABANDONED_EMAIL_TEMPLATES if t["id"] == body.template_id), ABANDONED_EMAIL_TEMPLATES[0])
    cust_name = cart.get("customer_name") or "Cliente"
    subject = (body.subject or tpl["subject"]).replace("{{customer_name}}", cust_name)
    intro = (body.intro_text or tpl["intro"]).replace("{{customer_name}}", cust_name)
    cta_text = body.cta_text or tpl["cta_text"]
    cart_url = f"{_app_url()}/carrinho"

    # Monta tabela bonita dos itens
    rows_html = ""
    for it in cart.get("items") or []:
        var_badge = f'<div style="font-size:11px;color:#9A3412;">Variação: {it["variation_label"]}</div>' if it.get("variation_label") else ""
        price_fmt = f"R$ {float(it.get('total') or 0):.2f}".replace(".", ",")
        rows_html += (
            f'<tr>'
            f'<td style="padding:10px 8px;border-bottom:1px solid #EEE;">'
            f'<strong>{it.get("name")}</strong>{var_badge}'
            f'<div style="font-size:12px;color:#666;">Qtd: {it.get("quantity", 1)}</div>'
            f'</td>'
            f'<td style="padding:10px 8px;border-bottom:1px solid #EEE;text-align:right;font-weight:bold;white-space:nowrap;">{price_fmt}</td>'
            f'</tr>'
        )

    sub_fmt = f"R$ {float(cart.get('subtotal') or 0):.2f}".replace(".", ",")
    coupon_block = ""
    if body.coupon_code and body.coupon_code.strip():
        c_code = body.coupon_code.strip().upper()
        coupon_block = (
            f'<div style="background:#ECFDF5;border:1px dashed #10B981;border-radius:10px;padding:14px;margin:16px 0;text-align:center;">'
            f'<div style="font-size:11px;color:#047857;text-transform:uppercase;font-weight:bold;">Cupom especial para finalizar hoje</div>'
            f'<div style="font-family:monospace;font-size:20px;font-weight:900;color:#065F46;margin-top:4px;">{c_code}</div>'
            f'</div>'
        )

    inner_html = f"""
<div style="font-family:Arial,sans-serif;max-width:580px;margin:0 auto;padding:24px;color:#1E293B;line-height:1.6;">
  <h2 style="color:#E8731A;margin-top:0;">{subject}</h2>
  <p style="font-size:14px;">{intro}</p>
  <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;margin:16px 0;border:1px solid #EEE;border-radius:8px;">
    <thead>
      <tr style="background:#FAFAFA;">
        <th style="padding:8px;text-align:left;color:#64748B;">Produto</th>
        <th style="padding:8px;text-align:right;color:#64748B;">Valor</th>
      </tr>
    </thead>
    <tbody>{rows_html}</tbody>
    <tfoot>
      <tr>
        <td style="padding:10px 8px;text-align:right;font-weight:bold;">Subtotal</td>
        <td style="padding:10px 8px;text-align:right;font-weight:900;color:#E8731A;font-size:15px;">{sub_fmt}</td>
      </tr>
    </tfoot>
  </table>
  {coupon_block}
  <div style="text-align:center;margin:24px 0;">
    <a href="{cart_url}" style="display:inline-block;background:#E8731A;color:#FFFFFF;text-decoration:none;font-weight:bold;font-size:15px;padding:14px 28px;border-radius:10px;">
      {cta_text}
    </a>
  </div>
  <p style="font-size:12px;color:#64748B;text-align:center;">{tpl["footer_note"]}</p>
</div>
"""
    wrapped = await email_service.wrap_email_html(db, inner_html)
    res = await email_service.send_email(
        db,
        to_email,
        subject,
        wrapped,
        meta={"slug": f"abandoned_cart_{tpl['id']}", "cart_id": cart_id},
    )

    now = _now_iso()
    entry = {
        "contact_id": _gen_id("cnt_"),
        "channel": "email",
        "template_id": tpl["id"],
        "template_name": tpl["name"],
        "subject": subject,
        "to": to_email,
        "sent": bool(res.get("sent")),
        "sent_by": user.get("email") or user.get("user_id"),
        "sent_at": now,
    }
    await db.abandoned_carts.update_one(
        {"cart_id": cart_id},
        {
            "$set": {"status": "contacted", "last_contacted_at": now, "updated_at": now},
            "$push": {"contact_history": entry},
        },
    )
    return {"ok": True, "email_result": res, "entry": entry}


class LogWhatsAppIn(BaseModel):
    message: Optional[str] = None


@router.post("/admin/abandoned-carts/{cart_id}/log-whatsapp")
async def admin_log_abandoned_whatsapp(cart_id: str, body: LogWhatsAppIn, request: Request, user: dict = Depends(_admin_dep)):
    db = request.app.db
    cart = await db.abandoned_carts.find_one({"cart_id": cart_id}, {"_id": 0})
    if not cart:
        raise HTTPException(status_code=404, detail="Carrinho não encontrado")
    phone = _clean_phone_br(cart.get("customer_phone"))
    if not phone:
        raise HTTPException(status_code=400, detail="Este carrinho não possui telefone coletado.")

    cust_name = cart.get("customer_name") or "Olá"
    items_txt = ", ".join([f"{it.get('quantity', 1)}x {it.get('name')}" for it in (cart.get("items") or [])[:4]])
    default_msg = (
        f"Olá {cust_name}! 😊 Somos da OxxPharma. Vimos que você deixou alguns itens no seu carrinho "
        f"({items_txt}). Podemos te ajudar a finalizar seu pedido? Link do carrinho: {_app_url()}/carrinho"
    )
    msg = (body.message or default_msg).strip()
    wa_url = f"https://wa.me/{phone}?text={quote(msg)}"

    now = _now_iso()
    entry = {
        "contact_id": _gen_id("cnt_"),
        "channel": "whatsapp",
        "to": phone,
        "message": msg,
        "sent_by": user.get("email") or user.get("user_id"),
        "sent_at": now,
    }
    await db.abandoned_carts.update_one(
        {"cart_id": cart_id},
        {
            "$set": {"status": "contacted", "last_contacted_at": now, "updated_at": now},
            "$push": {"contact_history": entry},
        },
    )
    return {"ok": True, "whatsapp_url": wa_url, "entry": entry}


@router.delete("/admin/abandoned-carts/{cart_id}")
async def admin_delete_abandoned_cart(cart_id: str, request: Request, user: dict = Depends(_admin_dep)):
    res = await request.app.db.abandoned_carts.delete_one({"cart_id": cart_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Carrinho não encontrado")
    return {"ok": True, "deleted": True}


def register_abandoned_cart_routes(app, deps: Dict[str, Any]):
    _deps["get_current_user"] = deps["get_current_user"]
    _deps["get_optional_user"] = deps["get_optional_user"]
    _deps["is_admin_level"] = deps["is_admin_level"]
    app.include_router(router)
