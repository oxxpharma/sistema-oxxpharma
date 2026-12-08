"""Modulo de envio de emails via Resend.

Resend API key e From sao armazenados em settings (MongoDB) e podem ser alterados
pelo admin via /backoffice/emails. Se email_enabled=False ou API key ausente, send_email
apenas loga e retorna sem erro (fallback silencioso).
"""
import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
import resend

logger = logging.getLogger(__name__)


def render_template(text: str, ctx: Dict[str, Any]) -> str:
    """Substitui {{var}} e {{obj.campo}} por valores do contexto."""
    if not text:
        return ""

    def replacer(match):
        path = match.group(1).strip()
        parts = path.split(".")
        val = ctx
        for p in parts:
            if isinstance(val, dict):
                val = val.get(p)
            else:
                val = getattr(val, p, None)
            if val is None:
                break
        return "" if val is None else str(val)

    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", replacer, text)


async def get_template(db, slug: str, tenant: Optional[str] = None) -> Optional[Dict]:
    """Iter 43: busca template por slug, preferindo a versao do tenant especifico.
    Se nao houver versao para o tenant, faz fallback para o template "global" (sem tenant).
    Slugs sao unicos quando combinados com tenant (ou globais).
    """
    if tenant:
        t = await db.email_templates.find_one({"slug": slug, "tenant": tenant}, {"_id": 0})
        if t:
            return t
    # Fallback: template sem tenant especifico (compatibilidade)
    return await db.email_templates.find_one(
        {"slug": slug, "$or": [{"tenant": None}, {"tenant": {"$exists": False}}]},
        {"_id": 0},
    ) or await db.email_templates.find_one({"slug": slug}, {"_id": 0})


async def wrap_email_html(db, inner_html: str) -> str:
    """Envelopa o HTML do template com um cabecalho (logo topo) e rodape (logo pequena + link loja),
    lendo configs da loja do site_settings. Se logo nao configurada, usa nome."""
    from server import _get_site_settings  # evita circular
    s = await _get_site_settings(db)

    store_name = (s.get("store_name") or "OxxPharma").strip()
    raw_logo_url = (s.get("logo_url") or "").strip()
    sizes = s.get("logo_sizes") or {}
    header_cfg = sizes.get("email_header") or {"height": 48, "max_width": 200}
    footer_cfg = sizes.get("email_footer") or {"height": 32, "max_width": 140}
    brand_color = (s.get("brand_primary_color") or "#E8731A").strip()
    app_url = ""
    try:
        import os
        app_url = os.environ.get("APP_URL") or os.environ.get("FRONTEND_URL") or os.environ.get("BACKEND_URL") or ""
    except Exception:
        pass
    app_url = app_url.rstrip("/")
    if not app_url or app_url == "#" or "localhost" in app_url:
        app_url = "https://oxxpharma.com.br"

    # Define URL da imagem da logo para o e-mail
    if raw_logo_url.startswith(("http://", "https://")):
        logo_img_url = raw_logo_url
    elif raw_logo_url:
        # Logo salva no admin (base64) -> rota pública binária
        logo_img_url = f"{app_url}/api/site-settings/logo"
    else:
        # Fallback estático
        logo_img_url = f"{app_url}/logo.png"

    # Topo
    if logo_img_url:
        header_html = (
            f'<a href="{app_url}" style="text-decoration:none;display:inline-block;" target="_blank">'
            f'<img src="{logo_img_url}" alt="{store_name}" '
            f'height="{int(header_cfg.get("height", 48))}" '
            f'style="height:{int(header_cfg.get("height", 48))}px;max-width:{int(header_cfg.get("max_width", 200))}px;width:auto;object-fit:contain;display:block;border:0;outline:none;" />'
            f'</a>'
        )
    else:
        header_html = (
            f'<a href="{app_url}" style="text-decoration:none;display:inline-block;color:{brand_color};'
            f'font-family:Arial,sans-serif;font-weight:900;font-size:22px;">{store_name}</a>'
        )

    # Rodape
    if logo_img_url:
        footer_brand = (
            f'<a href="{app_url}" style="text-decoration:none;display:inline-block;" target="_blank">'
            f'<img src="{logo_img_url}" alt="{store_name}" '
            f'height="{int(footer_cfg.get("height", 32))}" '
            f'style="height:{int(footer_cfg.get("height", 32))}px;max-width:{int(footer_cfg.get("max_width", 140))}px;width:auto;'
            f'object-fit:contain;display:inline-block;vertical-align:middle;border:0;outline:none;" />'
            f'</a>'
        )
    else:
        footer_brand = (
            f'<span style="color:{brand_color};font-family:Arial,sans-serif;font-weight:800;font-size:14px;">{store_name}</span>'
        )

    year = datetime.now(timezone.utc).year
    return f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#F5F5F5;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#F5F5F5;padding:24px 8px;">
<tr><td align="center">
<table role="presentation" width="600" cellspacing="0" cellpadding="0" border="0" style="background:#FFFFFF;border-radius:12px;overflow:hidden;max-width:600px;width:100%;">
  <tr><td style="padding:24px 24px 8px 24px;border-bottom:1px solid #EEE;">{header_html}</td></tr>
  <tr><td>{inner_html}</td></tr>
  <tr><td style="background:#FAFAFA;padding:20px 24px;border-top:1px solid #EEE;text-align:center;">
    <div style="margin-bottom:8px;">{footer_brand}</div>
    <div style="font-family:Arial,sans-serif;font-size:11px;color:#888;">
      <a href="{app_url}" style="color:#888;text-decoration:underline;">Visitar a loja</a>
      &nbsp;&middot;&nbsp; &copy; {year} {store_name}. Todos os direitos reservados.
    </div>
  </td></tr>
</table>
</td></tr></table>
</body></html>"""



async def send_email(db, to: List[str] | str, subject: str, html: str, text: Optional[str] = None, meta: Optional[Dict] = None) -> Dict:
    """Envia email via Resend. Tolerante a falhas: loga e retorna {sent:false, reason} em caso de erro."""
    from server import get_settings, now_iso  # evita circular
    settings = await get_settings(db)
    log_entry = {
        "log_id": f"mail_{uuid.uuid4().hex[:12]}",
        "to": [to] if isinstance(to, str) else to,
        "subject": subject,
        "created_at": now_iso(),
        "meta": meta or {},
    }

    if not settings.get("email_enabled"):
        log_entry.update({"sent": False, "reason": "emails_disabled"})
        await db.email_logs.insert_one(log_entry)
        return {"sent": False, "reason": "emails_disabled"}

    api_key = (settings.get("resend_api_key") or "").strip()
    if not api_key:
        log_entry.update({"sent": False, "reason": "no_api_key"})
        await db.email_logs.insert_one(log_entry)
        return {"sent": False, "reason": "no_api_key"}

    sender = settings.get("email_from") or "onboarding@resend.dev"
    to_list = [to] if isinstance(to, str) else list(to)
    to_list = [t for t in to_list if t]
    if not to_list:
        log_entry.update({"sent": False, "reason": "no_recipients"})
        await db.email_logs.insert_one(log_entry)
        return {"sent": False, "reason": "no_recipients"}

    params = {"from": sender, "to": to_list, "subject": subject, "html": html}
    if text:
        params["text"] = text

    try:
        resend.api_key = api_key
        result = await asyncio.to_thread(resend.Emails.send, params)
        log_entry.update({"sent": True, "email_id": (result or {}).get("id"), "from": sender})
        await db.email_logs.insert_one(log_entry)
        return {"sent": True, "email_id": (result or {}).get("id")}
    except Exception as e:
        logger.exception("Falha enviando email")
        log_entry.update({"sent": False, "reason": str(e)[:300], "from": sender})
        await db.email_logs.insert_one(log_entry)
        return {"sent": False, "reason": str(e)}


async def send_template(db, slug: str, to: List[str] | str, ctx: Dict, override_subject: Optional[str] = None, meta: Optional[Dict] = None, tenant: Optional[str] = None):
    """Renderiza um template salvo no BD, envelopa com header/footer da marca e envia.
    Se template nao existe, abort silencioso.
    Iter 43: aceita tenant — busca template especifico, com fallback p/ global.
    """
    tmpl = await get_template(db, slug, tenant=tenant)
    if not tmpl or not tmpl.get("active", True):
        logger.info(f"Template '{slug}' (tenant={tenant}) ausente/inativo; email nao enviado")
        return {"sent": False, "reason": "template_missing"}
    subject = override_subject or render_template(tmpl.get("subject", ""), ctx)
    # Injeta aviso de prazo de preparacao e despacho em e-mails de pedido criado/pago
    ctx_use = dict(ctx or {})
    prep_notice_html = ""
    if slug in ("order_created", "order_paid"):
        try:
            from server import _get_site_settings
            s = await _get_site_settings(db, tenant)
            order_obj = ctx_use.get("order") if isinstance(ctx_use.get("order"), dict) else {}
            prep_days = int(order_obj.get("preparation_days") if order_obj.get("preparation_days") is not None else (s.get("order_preparation_days") or 0))
            prep_biz = bool(order_obj.get("preparation_business_days") if order_obj.get("preparation_business_days") is not None else s.get("order_preparation_business_days", True))
            if prep_days > 0:
                unit_lbl = ("dia útil" if prep_days == 1 else "dias úteis") if prep_biz else ("dia" if prep_days == 1 else "dias")
                ctx_use["preparation_days"] = prep_days
                ctx_use["preparation_days_label"] = f"{prep_days} {unit_lbl}"
                prep_notice_html = (
                    f'<div style="background:#FFF7ED;border:1px solid #FDBA74;border-radius:8px;padding:12px 14px;margin:14px 0;font-size:13px;color:#9A3412;">'
                    f'<strong>📦 Prazo de preparação e despacho do pedido:</strong> {prep_days} {unit_lbl}.'
                    f'</div>'
                )
        except Exception as _pe:
            logger.warning(f"Nao foi possivel montar aviso de preparo no email {slug}: {_pe}")
    ctx_use.setdefault("preparation_notice_html", prep_notice_html)

    inner_html = render_template(tmpl.get("body_html", ""), ctx_use)
    if prep_notice_html and "Prazo de preparação" not in inner_html and "Prazo de preparacao" not in inner_html:
        if "</div>" in inner_html:
            idx = inner_html.rfind("</div>")
            inner_html = inner_html[:idx] + prep_notice_html + inner_html[idx:]
        else:
            inner_html += prep_notice_html
    # Envelope com logo no topo/rodape (baseado em site_settings)
    html = await wrap_email_html(db, inner_html)
    text = render_template(tmpl.get("body_text", ""), ctx_use) if tmpl.get("body_text") else None
    return await send_email(db, to, subject, html, text, meta={"slug": slug, "tenant": tenant, **(meta or {})})


async def trigger(db, slug: str, to: List[str] | str, ctx: Dict, meta: Optional[Dict] = None, tenant: Optional[str] = None):
    """Dispara um template gatilho se o trigger estiver ligado nas settings."""
    from server import get_settings
    settings = await get_settings(db)
    trigger_key = f"email_trigger_{slug}"
    if trigger_key in settings and not settings.get(trigger_key):
        return {"sent": False, "reason": "trigger_disabled"}
    return await send_template(db, slug, to, ctx, meta=meta, tenant=tenant)


# ==================== TEMPLATES DEFAULT ====================

DEFAULT_TEMPLATES = [
    {
        "slug": "welcome",
        "name": "Boas-vindas ao cliente",
        "subject": "Bem-vindo(a) a OxxPharma, {{user.name}}!",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h1 style="color:#E8731A;">Ola, {{user.name}}!</h1>
  <p>Que bom ter voce na <strong>OxxPharma</strong>. Voce ja pode navegar, comprar com entrega para todo o Brasil e ganhar <strong>8% de cashback</strong> em toda compra feita pelo seu link de indicacao.</p>
  <div style="background:#FEF3E8;border:1px solid #E8731A;border-radius:8px;padding:16px;margin:16px 0;">
    <div style="font-size:12px;color:#888;text-transform:uppercase;">Seu link de indicacao</div>
    <div style="font-family:monospace;word-break:break-all;color:#E8731A;font-weight:bold;">{{referral_link}}</div>
  </div>
  <p style="font-size:12px;color:#888;">Se voce nao criou esta conta, ignore este email.</p>
</div>""",
        "body_text": "Ola, {{user.name}}! Seu link de indicacao: {{referral_link}}",
        "active": True,
    },
    {
        "slug": "order_created",
        "name": "Pedido criado",
        "subject": "Recebemos seu pedido #{{order_short_id}}",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h1 style="color:#E8731A;">Pedido recebido!</h1>
  <p>Ola {{user.name}}, obrigado pela compra. Assim que confirmarmos o pagamento, seu pedido sera preparado para envio.</p>
  <p><strong>Numero do pedido:</strong> #{{order_short_id}}<br>
     <strong>Total:</strong> R$ {{order.total}}</p>
  <p><a href="{{order_link}}" style="background:#E8731A;color:#fff;padding:10px 20px;border-radius:6px;text-decoration:none;display:inline-block;">Acompanhar pedido</a></p>
</div>""",
        "active": True,
    },
    {
        "slug": "order_paid",
        "name": "Pagamento confirmado",
        "subject": "Pagamento confirmado - Pedido #{{order_short_id}}",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h1 style="color:#10B981;">Pagamento confirmado</h1>
  <p>Ola {{user.name}}! Seu pedido <strong>#{{order_short_id}}</strong> foi pago. Em breve sera enviado.</p>
  <p>Nota de faturamento: <strong>{{order.invoice_number}}</strong></p>
  <p><a href="{{order_link}}" style="background:#E8731A;color:#fff;padding:10px 20px;border-radius:6px;text-decoration:none;display:inline-block;">Ver detalhes</a></p>
</div>""",
        "active": True,
    },
    {
        "slug": "order_shipped",
        "name": "Pedido enviado",
        "subject": "🚚 Seu pedido #{{order_short_id}} foi enviado!",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:580px;margin:0 auto;padding:32px 24px;color:#1E293B;line-height:1.6;">
  <div style="text-align:center;margin-bottom:24px;">
    <span style="font-size:48px;">🚚</span>
    <h1 style="color:#008069;font-size:24px;font-weight:900;margin:12px 0 4px 0;">Seu pedido foi enviado!</h1>
    <p style="font-size:14px;color:#64748B;margin:0;">Olá <strong>{{user.name}}</strong>, seu pedido <strong>#{{order_short_id}}</strong> foi postado e já está a caminho.</p>
  </div>

  <div style="background:#F0FDF4;border:1px solid #BBF7D0;border-radius:14px;padding:20px;margin-bottom:24px;text-align:center;">
    <div style="font-size:11px;font-weight:bold;color:#047857;text-transform:uppercase;letter-spacing:1px;margin-bottom:4px;">Código de Rastreamento</div>
    <div style="font-family:monospace;font-size:20px;font-weight:900;color:#065F46;letter-spacing:1px;">{{tracking_code}}</div>
    <div style="font-size:12px;color:#059669;margin-top:4px;">Transportadora: <b>Correios</b></div>
  </div>

  <p style="font-size:13px;color:#475569;text-align:center;margin-bottom:24px;">
    Você pode acompanhar a linha do tempo detalhada e as movimentações em tempo real da entrega diretamente no nosso site.
  </p>

  <div style="text-align:center;">
    <a href="{{order_link}}" style="display:inline-block;background:#008069;color:#FFFFFF;text-decoration:none;font-weight:bold;font-size:14px;padding:14px 32px;border-radius:12px;box-shadow:0 4px 6px -1px rgba(0, 128, 105, 0.2);">
      Rastrear meu Pedido
    </a>
  </div>
</div>""",
        "active": True,
    },
    {
        "slug": "order_delivered",
        "name": "Pedido entregue",
        "subject": "Pedido #{{order_short_id}} entregue!",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h1 style="color:#10B981;">Chegou!</h1>
  <p>{{user.name}}, seu pedido <strong>#{{order_short_id}}</strong> foi entregue. Esperamos que aproveite!</p>
  <p>Que tal indicar a OxxPharma para um amigo e <strong>ganhar 8%</strong>? <br><a href="{{referral_link}}">{{referral_link}}</a></p>
</div>""",
        "active": True,
    },
    {
        "slug": "commission_earned",
        "name": "Cashback ganho",
        "subject": "Voce ganhou R$ {{commission.amount}} em cashback!",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h1 style="color:#10B981;">Voce ganhou R$ {{commission.amount}}!</h1>
  <p>Ola {{user.name}}, boas noticias: <strong>{{customer_name}}</strong> acabou de comprar pela sua indicacao (pedido #{{order_short_id}} - R$ {{order.subtotal}}).</p>
  <p>Seu cashback ({{commission.rate_pct}}%) entra como <em>pendente</em> e sera liberado apos aprovacao do administrador.</p>
  <p><a href="{{referral_link}}" style="background:#E8731A;color:#fff;padding:10px 20px;border-radius:6px;text-decoration:none;display:inline-block;">Ver meus cashbacks</a></p>
</div>""",
        "active": True,
    },
    {
        "slug": "admin_new_candidate",
        "name": "Admin: novo candidato a Propagandista",
        "subject": "[Admin] Novo candidato a Propagandista - {{candidate.name}}",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h2>Novo candidato detectado</h2>
  <p><strong>{{candidate.name}}</strong> ({{candidate.email}}) atingiu <strong>{{candidate.referrals_in_period}}</strong> indicacoes nos ultimos {{period_days}} dias.</p>
  <p><a href="{{admin_link}}" style="background:#E8731A;color:#fff;padding:10px 20px;border-radius:6px;text-decoration:none;display:inline-block;">Ver candidatos</a></p>
</div>""",
        "active": True,
    },
    {
        "slug": "admin_new_order",
        "name": "Admin: novo pedido",
        "subject": "[Admin] Novo pedido #{{order_short_id}} - R$ {{order.total}}",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h2>Novo pedido recebido</h2>
  <p>Cliente: <strong>{{user.name}}</strong> ({{user.email}})<br>
     Total: <strong>R$ {{order.total}}</strong><br>
     Itens: {{items_count}}</p>
  <p><a href="{{admin_link}}" style="background:#E8731A;color:#fff;padding:10px 20px;border-radius:6px;text-decoration:none;display:inline-block;">Abrir no painel</a></p>
</div>""",
        "active": True,
    },
    {
        "slug": "password_reset",
        "name": "Recuperacao de senha",
        "subject": "Recupere sua senha OxxPharma",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h2>Recuperacao de senha</h2>
  <p>Ola {{user.name}}, recebemos uma solicitacao para redefinir sua senha.</p>
  <p><a href="{{reset_link}}" style="background:#E8731A;color:#fff;padding:12px 24px;border-radius:6px;text-decoration:none;display:inline-block;">Definir nova senha</a></p>
  <p style="color:#666;font-size:12px;">O link expira em 60 minutos. Se voce nao pediu, ignore este email.</p>
</div>""",
        "active": True,
    },
    {
        "slug": "first_access",
        "name": "Primeiro acesso (importacao)",
        "subject": "Bem-vindo a OxxPharma - Crie sua senha",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;">
  <h2>Bem-vindo, {{user.name}}!</h2>
  <p>Sua conta foi criada na OxxPharma. Para o primeiro acesso, defina sua senha clicando no botao abaixo:</p>
  <p><a href="{{reset_link}}" style="background:#E8731A;color:#fff;padding:12px 24px;border-radius:6px;text-decoration:none;display:inline-block;">Criar minha senha</a></p>
  <p style="color:#666;font-size:12px;">O link expira em 7 dias.</p>
</div>""",
        "active": True,
    },
    {
        "slug": "invoice_admin_paid",
        "name": "Fatura detalhada - Admin (pedido pago)",
        "subject": "Fatura - Pedido #{{order_short_id}} confirmado",
        "body_html": """
<div style="font-family:Arial,sans-serif;max-width:680px;margin:0 auto;padding:24px;color:#222;">
  <h2 style="margin:0 0 4px 0;color:#10B981;">Pedido pago - Fatura detalhada</h2>
  <p style="color:#666;font-size:12px;margin:0 0 18px 0;">Pedido #{{order_short_id}} - confirmado em {{invoice.paid_at_fmt}}</p>

  <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;margin-bottom:18px;">
    <tr>
      <td style="padding:8px;background:#F7F7F7;font-weight:bold;" width="50%">Cliente</td>
      <td style="padding:8px;background:#F7F7F7;font-weight:bold;" width="50%">Pagamento</td>
    </tr>
    <tr>
      <td style="padding:8px;border-bottom:1px solid #EEE;vertical-align:top;">
        <strong>{{user.name}}</strong><br>
        {{user.email}}<br>
        {{user.phone}}<br>
        CPF: {{user.cpf}}
      </td>
      <td style="padding:8px;border-bottom:1px solid #EEE;vertical-align:top;">
        Metodo: <strong>{{invoice.payment_method}}</strong><br>
        Nota: {{invoice.invoice_number}}<br>
        Cupom: {{invoice.coupon_code}}
      </td>
    </tr>
  </table>

  <h3 style="margin:12px 0 8px 0;font-size:14px;">Itens do pedido</h3>
  {{invoice.items_table_html}}

  <table width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-size:13px;margin-top:18px;">
    <tr><td style="padding:4px 8px;text-align:right;color:#666;">Subtotal</td><td style="padding:4px 8px;text-align:right;width:140px;">{{invoice.subtotal_fmt}}</td></tr>
    <tr><td style="padding:4px 8px;text-align:right;color:#666;">Frete ({{invoice.shipping_carrier}} {{invoice.shipping_service}})</td><td style="padding:4px 8px;text-align:right;">{{invoice.shipping_fmt}}</td></tr>
    <tr><td style="padding:4px 8px;text-align:right;color:#666;">Desconto</td><td style="padding:4px 8px;text-align:right;">-{{invoice.discount_fmt}}</td></tr>
    <tr><td style="padding:8px;text-align:right;font-weight:bold;font-size:16px;border-top:2px solid #222;">Total</td><td style="padding:8px;text-align:right;font-weight:bold;font-size:16px;border-top:2px solid #222;color:#E8731A;">{{invoice.total_fmt}}</td></tr>
  </table>

  <h3 style="margin:18px 0 6px 0;font-size:14px;">Endereco de entrega</h3>
  <div style="background:#F7F7F7;padding:10px;border-radius:6px;font-size:13px;line-height:1.5;">
    {{invoice.address_html}}
  </div>

  <p style="margin-top:24px;"><a href="{{order_link}}" style="background:#E8731A;color:#fff;padding:10px 20px;border-radius:6px;text-decoration:none;display:inline-block;">Abrir pedido no painel</a></p>
</div>""",
        "active": True,
    },
]


async def seed_default_templates(db):
    from server import now_iso
    for t in DEFAULT_TEMPLATES:
        existing = await db.email_templates.find_one({"slug": t["slug"]})
        if not existing:
            await db.email_templates.insert_one({
                "template_id": f"tpl_{uuid.uuid4().hex[:12]}",
                **t,
                "created_at": now_iso(),
                "updated_at": now_iso(),
            })
        elif t["slug"] == "order_shipped":
            await db.email_templates.update_one(
                {"slug": "order_shipped"},
                {"$set": {"body_html": t["body_html"], "subject": t["subject"], "updated_at": now_iso()}}
            )
