"""
Opery Solutions Integration - Iter 67
Integracao com o sistema interno da OxxPharma (ERP loja fisica).

DUAS DIRECOES:
  1. INBOUND (Opery -> OxxPharma):
     Recebe pedidos/vendas presenciais registrados no ERP via webhook.
     Autenticado por header X-Opery-Api-Key (OPERY_WEBHOOK_SECRET).
     Armazena em `opery_sales` (idempotente via `opery_order_id`).
     Alimenta o Dashboard aba "Vendas Presenciais" e "Total Consolidado".

  2. OUTBOUND (OxxPharma -> Opery):
     Sempre que um pedido online e marcado como PAGO, dispara POST
     para o endpoint da Opery (OPERY_OUTBOUND_URL + OPERY_OUTBOUND_TOKEN).
     A Opery emite a nota fiscal e (opcionalmente) retorna dados dela.
     Toda tentativa e registrada em `opery_dispatch_log` para auditoria
     e reprocessamento.
"""

import os
import re
import uuid
import hmac
import logging
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

import httpx

logger = logging.getLogger(__name__)

# ==================== CONSTANTES ====================

STATUS_PAID = "paid"
STATUS_PENDING = "pending"
STATUS_CANCELLED = "cancelled"

DISPATCH_MAX_RETRIES = 5
DISPATCH_TIMEOUT_SEC = 20

# ==================== HELPERS ====================


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _gen_id(prefix: str = "opery_") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def verify_webhook_key(provided: Optional[str]) -> bool:
    """Compara chave enviada pela Opery no header com a config (DB > env)."""
    expected = _CONFIG_CACHE.get("webhook_secret") or os.environ.get("OPERY_WEBHOOK_SECRET") or ""
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided.strip(), expected.strip())


# ==================== CONFIG (DB) ====================

_CONFIG_CACHE: Dict[str, Any] = {}
_CONFIG_DOC_KEY = "opery_config"


def _config_from_env() -> Dict[str, Any]:
    # Retrocompat: se so tem OPERY_OUTBOUND_URL, usa como sandbox
    legacy_url = os.environ.get("OPERY_OUTBOUND_URL") or ""
    return {
        "webhook_secret": os.environ.get("OPERY_WEBHOOK_SECRET") or "",
        "outbound_url_sandbox": os.environ.get("OPERY_OUTBOUND_URL_SANDBOX") or legacy_url,
        "outbound_url_production": os.environ.get("OPERY_OUTBOUND_URL_PRODUCTION") or "",
        "outbound_token": os.environ.get("OPERY_OUTBOUND_TOKEN") or "",
        "active_env": os.environ.get("OPERY_ACTIVE_ENV") or "sandbox",
        "developer_token": os.environ.get("OPERY_DEVELOPER_TOKEN") or "",
        "docs_url": "/docs/opery",
        "source": "env",
    }


async def load_config(db) -> Dict[str, Any]:
    """Carrega config do DB (fallback env). Popula cache. Gera developer_token se ausente."""
    doc = await db.opery_settings.find_one({"key": _CONFIG_DOC_KEY}, {"_id": 0})
    if doc:
        # Retrocompat: campo antigo `outbound_url` = sandbox
        sandbox_url = doc.get("outbound_url_sandbox") or doc.get("outbound_url") or os.environ.get("OPERY_OUTBOUND_URL_SANDBOX") or os.environ.get("OPERY_OUTBOUND_URL") or ""
        prod_url = doc.get("outbound_url_production") or os.environ.get("OPERY_OUTBOUND_URL_PRODUCTION") or ""
        dev_tok = doc.get("developer_token") or os.environ.get("OPERY_DEVELOPER_TOKEN") or ""
        cfg = {
            "webhook_secret": doc.get("webhook_secret") or os.environ.get("OPERY_WEBHOOK_SECRET") or "",
            "outbound_url_sandbox": sandbox_url,
            "outbound_url_production": prod_url,
            "outbound_token": doc.get("outbound_token") or os.environ.get("OPERY_OUTBOUND_TOKEN") or "",
            "active_env": doc.get("active_env") or "sandbox",
            "developer_token": dev_tok,
            "docs_url": doc.get("docs_url") or "/docs/opery",
            "source": "db",
            "updated_at": doc.get("updated_at"),
            "updated_by": doc.get("updated_by"),
        }
    else:
        cfg = _config_from_env()

    # Se developer_token nao estiver definido, gera um automatico e salva
    if not cfg.get("developer_token"):
        new_dev_tok = _gen_id("opdev_")
        cfg["developer_token"] = new_dev_tok
        try:
            await db.opery_settings.update_one(
                {"key": _CONFIG_DOC_KEY},
                {"$set": {"developer_token": new_dev_tok, "updated_at": _now_iso()}, "$setOnInsert": {"key": _CONFIG_DOC_KEY, "created_at": _now_iso()}},
                upsert=True,
            )
        except Exception as e:
            logger.warning(f"opery.load_config: erro ao auto-gerar developer_token: {e}")

    # Deriva outbound_url atual conforme active_env
    cfg["outbound_url"] = cfg.get("outbound_url_production") if cfg.get("active_env") == "production" else cfg.get("outbound_url_sandbox")
    _CONFIG_CACHE.clear()
    _CONFIG_CACHE.update(cfg)
    return cfg


async def save_config(db, updates: Dict[str, Any], actor: Optional[str] = None) -> Dict[str, Any]:
    """Salva config no DB. Somente atualiza campos presentes em `updates`."""
    allowed = {"webhook_secret", "outbound_url_sandbox", "outbound_url_production",
               "outbound_token", "active_env", "developer_token", "docs_url"}
    payload = {k: v for k, v in updates.items() if k in allowed and v is not None}
    if "active_env" in payload and payload["active_env"] not in {"sandbox", "production"}:
        raise ValueError("active_env deve ser 'sandbox' ou 'production'")
    payload["updated_at"] = _now_iso()
    payload["updated_by"] = actor
    await db.opery_settings.update_one(
        {"key": _CONFIG_DOC_KEY},
        {"$set": payload, "$setOnInsert": {"key": _CONFIG_DOC_KEY, "created_at": _now_iso()}},
        upsert=True,
    )
    _CONFIG_CACHE.clear()
    return await load_config(db)


async def convert_legacy_snapshots(db, target_env: str = "sandbox") -> Dict[str, Any]:
    """Converte snapshots legados sem o campo 'environment' para o ambiente informado (default 'sandbox')."""
    if target_env not in {"sandbox", "production"}:
        raise ValueError("target_env deve ser 'sandbox' ou 'production'")
    result = await db.opery_revenue_snapshots.update_many(
        {"environment": {"$exists": False}},
        {"$set": {"environment": target_env, "updated_at": _now_iso()}}
    )
    return {"modified_count": result.modified_count, "target_env": target_env}


def get_cached_config() -> Dict[str, Any]:
    return dict(_CONFIG_CACHE) if _CONFIG_CACHE else _config_from_env()


# ==================== INDICES ====================


async def ensure_indexes(db):
    try:
        await db.opery_sales.create_index("opery_order_id", unique=True)
        await db.opery_sales.create_index("order_date")
        await db.opery_sales.create_index("status")
        try:
            await db.opery_revenue_snapshots.drop_index("date_1")
        except Exception:
            pass
        await db.opery_revenue_snapshots.create_index([("date", 1), ("environment", 1)], unique=True)
        await db.opery_dispatch_log.create_index("order_id")
        await db.opery_dispatch_log.create_index("created_at")
        await db.opery_dispatch_log.create_index([("status", 1), ("next_retry_at", 1)])
        await db.opery_settings.create_index("key", unique=True)
        await db.opery_inbound_log.create_index("created_at")
    except Exception as e:
        logger.warning(f"opery_service.ensure_indexes falhou: {e}")
    # popula cache de config na inicializacao
    try:
        await load_config(db)
    except Exception as e:
        logger.warning(f"opery_service.load_config falhou: {e}")


async def log_inbound(db, kind: str, ok: bool, headers_sample: Dict[str, Any], body: Any, response: Any, error: Optional[str] = None):
    """Grava log de requisicao inbound (auditoria). kind='sales'|'health'|'nf_callback'."""
    try:
        doc = {
            "log_id": _gen_id("opin_"),
            "kind": kind,
            "ok": ok,
            "headers": headers_sample,
            "body": body,
            "response": response,
            "error": error,
            "created_at": _now_iso(),
        }
        await db.opery_inbound_log.insert_one(doc)
    except Exception as e:
        logger.warning(f"opery.log_inbound falhou: {e}")


# ==================== INBOUND (Opery -> OxxPharma) ====================


def _normalize_status(raw: Optional[str]) -> str:
    if not raw:
        return STATUS_PENDING
    r = str(raw).strip().lower()
    if r in {"paid", "pago", "faturado", "quitado", "confirmado"}:
        return STATUS_PAID
    if r in {"cancelled", "canceled", "cancelado", "estornado"}:
        return STATUS_CANCELLED
    return STATUS_PENDING


def _to_float(v: Any, default: float = 0.0) -> float:
    if v is None:
        return default
    try:
        # aceita "R$ 1.234,56" ou "1234.56"
        if isinstance(v, str):
            s = v.replace("R$", "").replace(" ", "").strip()
            # se tem virgula e ponto, ponto e milhar
            if "," in s and "." in s:
                s = s.replace(".", "").replace(",", ".")
            elif "," in s:
                s = s.replace(",", ".")
            return float(s)
        return float(v)
    except Exception:
        return default


def _parse_date(raw: Any) -> str:
    """Aceita ISO-8601, 'YYYY-MM-DD' ou 'DD/MM/YYYY [HH:MM:SS]'. Retorna ISO UTC."""
    if not raw:
        return _now_iso()
    if isinstance(raw, datetime):
        d = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        return d.isoformat()
    s = str(raw).strip()
    # tenta ISO
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if not d.tzinfo:
            d = d.replace(tzinfo=timezone.utc)
        return d.isoformat()
    except Exception:
        pass
    # tenta DD/MM/YYYY
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            d = datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
            return d.isoformat()
        except Exception:
            continue
    logger.warning(f"opery: nao consegui parsear data '{raw}' — usando now()")
    return _now_iso()


async def upsert_sale(db, payload: Dict[str, Any], environment: str = "production") -> Dict[str, Any]:
    """(Deprecated) Grava/atualiza uma venda presencial (pedido individual).

    Mantido apenas para retrocompatibilidade. O modelo agora usa snapshots
    diarios agregados via `upsert_revenue_snapshot`.
    """
    opery_order_id = str(payload.get("opery_order_id") or payload.get("order_id") or "").strip()
    if not opery_order_id:
        raise ValueError("opery_order_id obrigatorio")

    doc = {
        "opery_order_id": opery_order_id,
        "order_date": _parse_date(payload.get("order_date") or payload.get("date")),
        "total": round(_to_float(payload.get("total") or payload.get("valor_total")), 2),
        "status": _normalize_status(payload.get("status") or payload.get("payment_status")),
        "customer_name": payload.get("customer_name") or payload.get("cliente"),
        "customer_cpf": (payload.get("customer_cpf") or payload.get("cpf") or "").strip() or None,
        "customer_email": (payload.get("customer_email") or payload.get("email") or "").strip().lower() or None,
        "items": payload.get("items") or [],
        "payment_method": payload.get("payment_method") or payload.get("forma_pagamento"),
        "branch": payload.get("branch") or payload.get("filial"),
        "operator": payload.get("operator") or payload.get("vendedor"),
        "metadata": payload.get("metadata") or {},
        "tenant": "oxxpharma",
        "source": "opery",
        "environment": environment,
        "updated_at": _now_iso(),
    }
    existing = await db.opery_sales.find_one({"opery_order_id": opery_order_id}, {"_id": 0})
    if existing:
        await db.opery_sales.update_one({"opery_order_id": opery_order_id}, {"$set": doc})
        return {"created": False, "opery_order_id": opery_order_id}
    doc["sale_id"] = _gen_id("opsale_")
    doc["created_at"] = _now_iso()
    await db.opery_sales.insert_one(doc)
    return {"created": True, "opery_order_id": opery_order_id, "sale_id": doc["sale_id"]}


# ==================== SNAPSHOTS DIARIOS (modelo novo) ====================


def _parse_iso_date(raw: Any) -> Optional[str]:
    """Aceita 'YYYY-MM-DD', ISO ou 'DD/MM/YYYY' e retorna sempre 'YYYY-MM-DD'."""
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    s = str(raw).strip()
    # ja ta no formato certo
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    # DD/MM/YYYY
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except Exception:
        return None


async def upsert_revenue_snapshot(db, payload: Dict[str, Any], environment: str = "production") -> Dict[str, Any]:
    """Grava/atualiza 1 snapshot diario de faturamento vindo da Opery.

    Payload aceito:
      - date (str, obrigatorio) — 'YYYY-MM-DD' (chave de idempotencia por data + ambiente)
      - total_revenue (num) — faturamento (somente pedidos PAGOS)
      - total_orders_value (num) — valor total dos pedidos (pagos + pendentes)
      - orders_count (int) — quantidade total de pedidos no dia
      - paid_orders_count (int, opcional) — quantos foram pagos (pra calcular ticket medio)
    """
    date = _parse_iso_date(payload.get("date") or payload.get("data"))
    if not date:
        raise ValueError("date obrigatorio no formato YYYY-MM-DD")

    total_revenue = round(_to_float(payload.get("total_revenue") or payload.get("faturamento")), 2)
    total_orders_value = round(_to_float(payload.get("total_orders_value") or payload.get("valor_total_pedidos")), 2)
    orders_count = int(_to_float(payload.get("orders_count") or payload.get("qtd_pedidos") or 0))
    paid_orders_count_raw = payload.get("paid_orders_count")
    paid_orders_count = int(_to_float(paid_orders_count_raw)) if paid_orders_count_raw is not None else None

    doc = {
        "date": date,
        "total_revenue": total_revenue,
        "total_orders_value": total_orders_value,
        "orders_count": orders_count,
        "paid_orders_count": paid_orders_count,
        "tenant": "oxxpharma",
        "source": "opery",
        "environment": environment,
        "updated_at": _now_iso(),
    }
    existing = await db.opery_revenue_snapshots.find_one({"date": date, "environment": environment}, {"_id": 0})
    if existing:
        await db.opery_revenue_snapshots.update_one({"date": date, "environment": environment}, {"$set": doc})
        return {"created": False, "date": date, "environment": environment}
    doc["snapshot_id"] = _gen_id("opsnap_")
    doc["created_at"] = _now_iso()
    await db.opery_revenue_snapshots.insert_one(doc)
    return {"created": True, "date": date, "environment": environment, "snapshot_id": doc["snapshot_id"]}


# ==================== DASHBOARD STATS ====================


async def aggregate_stats(db, start: Optional[str] = None, end: Optional[str] = None) -> Dict[str, Any]:
    """Calcula KPIs de vendas presenciais somando os snapshots diarios da Opery.

    Ignora snapshots do ambiente 'sandbox' para contabilizar apenas dados reais de Producao.
    """
    from datetime import timedelta

    start_date = _parse_iso_date(start) if start else None
    end_date = _parse_iso_date(end) if end else None
    match: Dict[str, Any] = {"environment": {"$ne": "sandbox"}}
    if start_date:
        match.setdefault("date", {})["$gte"] = start_date
    if end_date:
        match.setdefault("date", {})["$lte"] = end_date

    agg = await db.opery_revenue_snapshots.aggregate([
        {"$match": match},
        {"$group": {
            "_id": None,
            "total_revenue": {"$sum": "$total_revenue"},
            "total_orders_value": {"$sum": "$total_orders_value"},
            "orders_count": {"$sum": "$orders_count"},
            "paid_orders_count": {"$sum": {"$ifNull": ["$paid_orders_count", "$orders_count"]}},
        }},
    ]).to_list(1)

    if agg:
        row = agg[0]
        total_revenue = round(row.get("total_revenue") or 0, 2)
        total_orders_value = round(row.get("total_orders_value") or 0, 2)
        orders_count = int(row.get("orders_count") or 0)
        paid_orders_count = int(row.get("paid_orders_count") or 0)
    else:
        total_revenue = total_orders_value = 0.0
        orders_count = paid_orders_count = 0

    avg_ticket = round(total_revenue / paid_orders_count, 2) if paid_orders_count else 0.0

    # Serie diaria para o periodo selecionado (ou ultimos 30 dias se nao especificado)
    n = datetime.now(timezone.utc)
    today = n.replace(hour=0, minute=0, second=0, microsecond=0).date()

    try:
        s_parsed = _parse_iso_date(start) if start else None
        e_parsed = _parse_iso_date(end) if end else None
        if s_parsed and e_parsed:
            from_d = datetime.strptime(s_parsed, "%Y-%m-%d").date()
            to_d = datetime.strptime(e_parsed, "%Y-%m-%d").date()
        elif s_parsed:
            from_d = datetime.strptime(s_parsed, "%Y-%m-%d").date()
            to_d = today
        elif e_parsed:
            from_d = today - timedelta(days=29)
            to_d = datetime.strptime(e_parsed, "%Y-%m-%d").date()
        else:
            from_d = today - timedelta(days=29)
            to_d = today
    except Exception:
        from_d = today - timedelta(days=29)
        to_d = today

    if from_d > to_d:
        from_d, to_d = to_d, from_d

    num_days = (to_d - from_d).days + 1
    num_days = max(1, min(num_days, 366))

    daily = await db.opery_revenue_snapshots.find(
        {
            "date": {"$gte": from_d.isoformat(), "$lte": to_d.isoformat()},
            "environment": {"$ne": "sandbox"}
        },
        {"_id": 0, "date": 1, "total_revenue": 1, "orders_count": 1},
    ).sort("date", 1).to_list(400)

    daily_map = {d["date"]: {"revenue": round(d.get("total_revenue") or 0, 2), "orders": int(d.get("orders_count") or 0)} for d in daily}
    revenue_by_day = []
    for i in range(num_days):
        day = (from_d + timedelta(days=i)).isoformat()
        d = daily_map.get(day, {"revenue": 0, "orders": 0})
        revenue_by_day.append({"date": day, "revenue": d["revenue"], "orders": d["orders"]})

    return {
        "total_orders_value": total_orders_value,
        "total_revenue": total_revenue,
        "orders_count": orders_count,
        "paid_orders_count": paid_orders_count,
        "avg_ticket": avg_ticket,
        "revenue_by_day": revenue_by_day,
        "by_status": [],  # nao aplicavel no modelo de snapshot
    }


# ==================== OUTBOUND (OxxPharma -> Opery) ====================


def _extract_zip_code(order: Dict[str, Any], address: Dict[str, Any], user: Optional[Dict[str, Any]]) -> str:
    """Extrai obrigatoriamente o CEP (zip) do pedido, endereco ou cadastro do usuario.
    Retorna no formato 'XXXXX-XXX' ou limpo. NUNCA envia null ou vazio.
    """
    user = user or {}
    candidates = [
        # 1. Do objeto de endereco de entrega do pedido (shipping_address)
        address.get("zip_code"),
        address.get("zip"),
        address.get("cep"),
        address.get("postal_code"),

        # 2. Do proprio pedido (campos na raiz)
        order.get("zip_code"),
        order.get("cep"),
        order.get("zip"),

        # 3. Do snapshot de retirada no balcao/pickup (se for pedido de retirada)
        (order.get("pickup_snapshot") or {}).get("zip_code") if isinstance(order.get("pickup_snapshot"), dict) else None,
        (order.get("pickup_snapshot") or {}).get("cep") if isinstance(order.get("pickup_snapshot"), dict) else None,

        # 4. Do cadastro principal do usuario
        user.get("zip_code"),
        user.get("cep"),
        user.get("zip"),

        # 5. Do endereco aninhado no usuario (user.address)
        (user.get("address") or {}).get("zip_code") if isinstance(user.get("address"), dict) else None,
        (user.get("address") or {}).get("cep") if isinstance(user.get("address"), dict) else None,
    ]

    # 6. Da lista de enderecos salvos do usuario (user.addresses)
    user_addresses = user.get("addresses") or []
    if isinstance(user_addresses, list):
        for u_addr in user_addresses:
            if isinstance(u_addr, dict):
                candidates.extend([
                    u_addr.get("zip_code"),
                    u_addr.get("cep"),
                    u_addr.get("zip")
                ])

    for candidate in candidates:
        if candidate and str(candidate).strip():
            s = str(candidate).strip()
            digits = re.sub(r"\D", "", s)
            if len(digits) == 8:
                return f"{digits[:5]}-{digits[5:]}"
            elif len(digits) > 0:
                return s

    # Fallback padrao obrigatorio para evitar envio de null/vazio
    return "00000-000"


async def _load_opery_products_map(db, order: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Carrega produtos do pedido e eventuais componentes de kits para garantir
    expansão completa dos SKUs individuais no payload enviado para a Opery."""
    pids = set()
    for it in (order.get("items") or []):
        if it.get("product_id"):
            pids.add(str(it["product_id"]))
        for ki in (it.get("kit_items") or []):
            if isinstance(ki, dict) and ki.get("product_id"):
                pids.add(str(ki["product_id"]))
    if not pids:
        return {}
    pmap: Dict[str, Dict[str, Any]] = {}
    async for p in db.products.find(
        {"product_id": {"$in": list(pids)}},
        {"_id": 0, "product_id": 1, "name": 1, "sku": 1, "price": 1, "discount_price": 1, "ncm": 1, "cfop": 1, "is_kit": 1, "kit_items": 1},
    ):
        pmap[p["product_id"]] = p
    # Caso algum kit legado não tinha kit_items snapshotado no pedido, busca também os componentes dele
    extra_pids = set()
    for p in pmap.values():
        if p.get("is_kit"):
            for ki in (p.get("kit_items") or []):
                if isinstance(ki, dict) and ki.get("product_id") and str(ki["product_id"]) not in pmap:
                    extra_pids.add(str(ki["product_id"]))
    if extra_pids:
        async for p in db.products.find(
            {"product_id": {"$in": list(extra_pids)}},
            {"_id": 0, "product_id": 1, "name": 1, "sku": 1, "price": 1, "discount_price": 1, "ncm": 1, "cfop": 1},
        ):
            pmap[p["product_id"]] = p
    return pmap


def _build_outbound_payload(
    order: Dict[str, Any],
    user: Optional[Dict[str, Any]] = None,
    products_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Constroi o payload no formato que a Opery ira consumir para emissao de NF-e.

    Documentado em /app/memory/OPERY_INTEGRATION_SPEC.md (e backend/opery_docs.md).
    Inclui TODOS os descontos aplicados no pedido (cashback ate 30%, cupom, regras
    de desconto automaticas, voucher e bonus de garantia) tanto no bloco `totals`
    quanto rateados proporcionalmente em cada item (`discount` / `net_total`),
    mantendo a invariante fiscal SEFAZ: subtotal - discount + shipping == total.

    Produtos marcados como Kit (`is_kit=True` + `kit_items`) são automaticamente
    desmembrados em seus itens componentes individuais, enviando o SKU de cada
    item separado (e nunca o SKU do kit).
    """
    user = user or {}
    products_map = products_map or {}
    address = order.get("shipping_address") or {}

    raw_items = order.get("items") or []
    items = []
    items_gross_sum = 0.0
    for it in raw_items:
        qty = int(it.get("quantity") or it.get("qty") or 1)
        unit_price = round(float(it.get("price") or it.get("unit_price") or 0), 2)
        raw_line = it.get("subtotal") if it.get("subtotal") is not None else it.get("total")
        line_total = round(float(raw_line) if raw_line is not None else (unit_price * qty), 2)
        items_gross_sum = round(items_gross_sum + line_total, 2)

        prod_doc = products_map.get(it.get("product_id") or "") or {}
        is_kit = bool(it.get("is_kit") or prod_doc.get("is_kit"))
        kit_items = it.get("kit_items") if (isinstance(it.get("kit_items"), list) and len(it.get("kit_items")) > 0) else (prod_doc.get("kit_items") or [])

        if is_kit and kit_items:
            # Desmembra o kit nos seus SKUs componentes individuais, rateando o valor do kit
            components = []
            for ki in kit_items:
                if not isinstance(ki, dict):
                    continue
                comp_pid = ki.get("product_id")
                comp_prod = products_map.get(comp_pid or "") or {}
                comp_qty = max(1, int(ki.get("quantity") or 1)) * qty
                comp_sku = (ki.get("sku") or "").strip() or (comp_prod.get("sku") or "").strip() or comp_pid
                comp_name = (ki.get("name") or "").strip() or (comp_prod.get("name") or "").strip() or "Item do Kit"
                ref_unit = float(ki.get("price") or comp_prod.get("discount_price") or comp_prod.get("price") or 0)
                components.append({
                    "sku": comp_sku,
                    "product_id": comp_pid,
                    "name": comp_name,
                    "quantity": comp_qty,
                    "ref_line": max(0.0, ref_unit * comp_qty),
                    "ncm": ki.get("ncm") or comp_prod.get("ncm") or it.get("ncm"),
                    "cfop": ki.get("cfop") or comp_prod.get("cfop") or it.get("cfop"),
                })

            if components:
                total_ref = sum(c["ref_line"] for c in components)
                use_qty_weight = total_ref <= 0
                total_weight = sum(c["quantity"] for c in components) if use_qty_weight else total_ref
                allocated_kit = 0.0
                for c_idx, comp in enumerate(components):
                    if c_idx == len(components) - 1:
                        comp_total = round(max(0.0, line_total - allocated_kit), 2)
                    else:
                        w = comp["quantity"] if use_qty_weight else comp["ref_line"]
                        share = (w / total_weight) * line_total if total_weight > 0 else 0.0
                        comp_total = round(max(0.0, share), 2)
                        allocated_kit = round(allocated_kit + comp_total, 2)
                    comp_unit = round(comp_total / comp["quantity"], 2) if comp["quantity"] > 0 else comp_total
                    items.append({
                        "sku": comp["sku"],
                        "product_id": comp["product_id"],
                        "name": comp["name"],
                        "quantity": comp["quantity"],
                        "unit_price": comp_unit,
                        "total": comp_total,
                        "discount": 0.0,
                        "net_total": comp_total,
                        "ncm": comp["ncm"],
                        "cfop": comp["cfop"],
                        "from_kit_product_id": it.get("product_id"),
                        "from_kit_name": it.get("name") or it.get("product_name"),
                    })
                continue

        var_lbl = (it.get("variation_label") or "").strip()
        base_name = it.get("name") or it.get("product_name") or ""
        full_name = f"{base_name} ({var_lbl})" if var_lbl and var_lbl not in base_name else base_name
        items.append({
            "sku": it.get("variation_sku") or it.get("sku") or prod_doc.get("sku") or it.get("product_id"),
            "product_id": it.get("product_id"),
            "name": full_name,
            "variation_id": it.get("variation_id"),
            "variation_label": var_lbl or None,
            "quantity": qty,
            "unit_price": unit_price,
            "total": line_total,
            "discount": 0.0,
            "net_total": line_total,
            "ncm": it.get("ncm") or prod_doc.get("ncm"),
            "cfop": it.get("cfop") or prod_doc.get("cfop"),
        })

    subtotal = round(float(order.get("subtotal") if order.get("subtotal") is not None else items_gross_sum), 2)
    shipping = round(float(order.get("shipping_cost") or 0), 2)
    net_total = round(float(order.get("total") if order.get("total") is not None else max(0.0, subtotal + shipping)), 2)

    # Consolida TODOS os descontos do pedido (o campo antigo order.get("discount") nunca era preenchido)
    base_discount = round(
        float(order.get("discount_amount") if order.get("discount_amount") is not None else (order.get("discount") or 0)),
        2,
    )
    cashback_discount = round(float(order.get("cashback_discount") or 0), 2)
    voucher_discount = round(float(order.get("voucher_used") or 0), 2)
    warranty_bonus_discount = round(float(order.get("warranty_bonus_amount") or 0), 2)
    coupon_discount = round(
        float(order.get("coupon_discount") if order.get("coupon_discount") is not None else (base_discount if order.get("coupon_code") else 0)),
        2,
    )
    automatic_discount = round(float(order.get("automatic_discount") or 0), 2)

    summed_discount = round(base_discount + cashback_discount + voucher_discount + warranty_bonus_discount, 2)
    implied_discount = round(max(0.0, subtotal + shipping - net_total), 2)

    if summed_discount > 0:
        total_discount = summed_discount
        # Garante invariante fiscal exata (evita divergencia de centavos na NF-e)
        if abs((subtotal + shipping - total_discount) - net_total) > 0.02 and implied_discount > 0:
            total_discount = implied_discount
    elif implied_discount > 0:
        total_discount = implied_discount
    else:
        total_discount = 0.0

    # Rateia o desconto proporcionalmente nos itens (SEFAZ vDesc por item),
    # com ajuste de centavos no ultimo item para soma exata.
    if total_discount > 0 and items and items_gross_sum > 0:
        item_discount_pool = round(min(total_discount, items_gross_sum), 2)
        allocated = 0.0
        for idx, item in enumerate(items):
            if idx == len(items) - 1:
                item_disc = round(max(0.0, min(item["total"], item_discount_pool - allocated)), 2)
            else:
                share = (item["total"] / items_gross_sum) * item_discount_pool
                item_disc = round(max(0.0, min(item["total"], share)), 2)
                allocated = round(allocated + item_disc, 2)
            item["discount"] = item_disc
            item["net_total"] = round(max(0.0, item["total"] - item_disc), 2)

    raw_cpf = user.get("cpf") or user.get("cpf_digits") or order.get("customer_cpf") or order.get("customer_cpf_digits")
    raw_cnpj = user.get("cnpj") or user.get("cnpj_digits") or order.get("customer_cnpj") or order.get("cnpj")

    # Identifica se e Pessoa Juridica (PJ) ou Pessoa Fisica (PF)
    is_pj = False
    if raw_cnpj and str(raw_cnpj).strip():
        is_pj = True
    elif raw_cpf and len(re.sub(r"\D", "", str(raw_cpf))) == 14:
        is_pj = True
        raw_cnpj = raw_cpf
        raw_cpf = None

    person_type = "PJ" if is_pj else "PF"

    return {
        "source": "oxxpharma",
        "order_id": order.get("order_id"),
        "invoice_number": order.get("invoice_number"),
        "order_date": order.get("created_at"),
        "paid_at": order.get("paid_at"),
        "payment_method": order.get("payment_method"),
        "payment_id": order.get("payment_id"),
        "customer": {
            "user_id": order.get("user_id"),
            "person_type": person_type,
            "name": order.get("customer_name") or user.get("name"),
            "email": order.get("customer_email") or user.get("email"),
            "cpf": raw_cpf if not is_pj else None,
            "cnpj": raw_cnpj if is_pj else None,
            "phone": user.get("phone") or order.get("customer_phone") or address.get("phone"),
        },
        "shipping_address": {
            "street": address.get("street") or address.get("logradouro") or "",
            "number": address.get("number") or address.get("numero") or "S/N",
            "complement": address.get("complement") or address.get("complemento"),
            "neighborhood": address.get("neighborhood") or address.get("bairro") or address.get("district") or "",
            "city": address.get("city") or address.get("cidade") or "",
            "state": address.get("state") or address.get("uf") or "",
            "zip": _extract_zip_code(order, address, user),
            "country": address.get("country") or "BR",
        },
        "items": items,
        "totals": {
            "subtotal": subtotal,
            "discount": total_discount,
            "cashback_discount": cashback_discount,
            "coupon_discount": coupon_discount,
            "automatic_discount": automatic_discount,
            "voucher_discount": voucher_discount,
            "warranty_bonus_discount": warranty_bonus_discount,
            "shipping": shipping,
            "total": net_total,
        },
        "shipping_method": order.get("shipping_method"),
        "tracking_code": order.get("tracking_code"),
        "notes": order.get("notes"),
    }


async def _post_to_opery(url: str, token: str, body: Dict[str, Any]) -> Dict[str, Any]:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "X-OxxPharma-Source": "oxxpharma-app",
    }
    async with httpx.AsyncClient(timeout=DISPATCH_TIMEOUT_SEC) as client:
        resp = await client.post(url, json=body, headers=headers)
        raw_text = resp.text or ""
        rjson = None
        try:
            if "application/json" in (resp.headers.get("content-type") or ""):
                rjson = resp.json()
        except Exception:
            rjson = None
        return {
            "status_code": resp.status_code,
            "response_text": raw_text[:20000],  # aumentado p/ suportar XML da NF
            "response_headers": dict(resp.headers),
            "response_json": rjson,
        }


async def dispatch_paid_order(db, order: Dict[str, Any], force: bool = False) -> Optional[Dict[str, Any]]:
    """Dispara pedido pago para a Opery. Cria log de dispatch (idempotente por order_id).

    Se `force` for True, ignora a idempotência de envios com status 'success' (permite reenvio).
    Se OPERY_OUTBOUND_URL nao estiver configurado, apenas registra o log como 'pending_config'
    para que possa ser reprocessado depois.
    """
    if not order or not order.get("order_id"):
        return None
    order_id = order["order_id"]

    # idempotencia: se nao for forçado, nunca dispara o mesmo pedido 2x com sucesso
    if not force:
        existing = await db.opery_dispatch_log.find_one(
            {"order_id": order_id, "status": {"$in": ["success", "pending_config"]}},
            {"_id": 0},
        )
        if existing and existing.get("status") == "success":
            return existing

    user = await db.users.find_one({"user_id": order.get("user_id")}, {"_id": 0, "password_hash": 0}) if order.get("user_id") else None
    pmap = await _load_opery_products_map(db, order)
    payload = _build_outbound_payload(order, user, products_map=pmap)

    cfg = await load_config(db)
    outbound_url = cfg.get("outbound_url")
    outbound_token = cfg.get("outbound_token") or ""

    if not outbound_url:
        # armazena payload para reprocessamento futuro
        doc = {
            "log_id": _gen_id("opdisp_"),
            "order_id": order_id,
            "status": "pending_config",
            "attempts": 0,
            "payload": payload,
            "error": "OPERY_OUTBOUND_URL nao configurado",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        existing = await db.opery_dispatch_log.find_one({"order_id": order_id}, {"_id": 0})
        if existing:
            await db.opery_dispatch_log.update_one({"order_id": order_id}, {"$set": {**doc, "log_id": existing["log_id"]}})
            return doc
        await db.opery_dispatch_log.insert_one(doc)
        logger.info(f"opery.dispatch_paid_order: order {order_id} enfileirado (pending_config)")
        return doc

    return await _do_dispatch(db, order_id, outbound_url, outbound_token, payload)


async def _do_dispatch(db, order_id: str, url: str, token: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Executa o POST HTTP, grava o log de dispatch, trata o XML retornado e gera o DANFE (PDF)."""
    log_id = _gen_id("opdisp_")
    attempts = 1
    prev = await db.opery_dispatch_log.find_one({"order_id": order_id}, {"_id": 0})
    if prev:
        log_id = prev.get("log_id") or log_id
        attempts = int(prev.get("attempts") or 0) + 1

    try:
        result = await _post_to_opery(url, token, payload)
        ok = 200 <= result["status_code"] < 300
        error_msg = None
        if not ok:
            snippet = result["response_text"][:500] if result.get("response_text") else ""
            error_msg = f"HTTP {result['status_code']}{': ' + snippet if snippet else ''}"

        # Extrai possiveis campos de XML / NF no JSON retornado
        rjson = result.get("response_json") or {}
        nf = rjson.get("nf_number") or rjson.get("invoice_number") or rjson.get("numero_nf") or rjson.get("nfe_number") or rjson.get("nf")
        nf_pdf_url = rjson.get("nf_url") or rjson.get("pdf_url") or rjson.get("danfe_url") or rjson.get("url_pdf")
        nf_xml = (
            rjson.get("nf_xml")
            or rjson.get("xml")
            or rjson.get("nfe_xml")
            or rjson.get("xml_nfe")
            or rjson.get("xml_content")
            or rjson.get("danfe_xml")
            or rjson.get("response_xml")
            or rjson.get("conteudo_xml")
        )
        nf_chave = rjson.get("chave") or rjson.get("access_key") or rjson.get("nf_chave") or rjson.get("chave_nfe")

        # Se o response_text for XML puro ou contiver tag de XML/NFe
        resp_text = (result.get("response_text") or "").strip()
        if not nf_xml and resp_text:
            if resp_text.startswith("<?xml") or "<nfeProc" in resp_text or "<NFe" in resp_text or "<infNFe" in resp_text:
                nf_xml = resp_text

        # Tratamento do XML & DANFE PDF
        xml_treatment = {
            "status": "no_xml",
            "xml_received": False,
            "xml_size_bytes": 0,
            "pdf_size_bytes": 0,
            "details": "A Opery respondeu o HTTP, mas nenhum XML de NF-e foi retornado no corpo da resposta.",
            "processed_at": _now_iso(),
        }

        pdf_bytes = None
        render_err_msg = None
        if nf_xml and str(nf_xml).strip():
            xml_str = str(nf_xml).strip()
            xml_size = len(xml_str.encode("utf-8"))
            try:
                import opery_nf
                pdf_bytes, render_err_msg = opery_nf.render_danfe_pdf_with_error(xml_str)
            except Exception as e:
                logger.warning(f"opery._do_dispatch: erro ao renderizar DANFE: {e}")
                pdf_bytes = None
                render_err_msg = str(e)

            if pdf_bytes:
                pdf_size = len(pdf_bytes)
                xml_treatment = {
                    "status": "success",
                    "xml_received": True,
                    "xml_size_bytes": xml_size,
                    "pdf_size_bytes": pdf_size,
                    "details": f"XML recebido ({round(xml_size/1024, 1)} KB). DANFE PDF gerado com sucesso ({round(pdf_size/1024, 1)} KB).",
                    "processed_at": _now_iso(),
                }
            else:
                xml_treatment = {
                    "status": "render_failed",
                    "xml_received": True,
                    "xml_size_bytes": xml_size,
                    "pdf_size_bytes": 0,
                    "details": f"XML recebido ({round(xml_size/1024, 1)} KB), mas falhou ao gerar DANFE PDF: {render_err_msg or 'estrutura XML incompatível'}.",
                    "processed_at": _now_iso(),
                }
        elif nf_pdf_url:
            xml_treatment = {
                "status": "pdf_url_only",
                "xml_received": False,
                "xml_size_bytes": 0,
                "pdf_size_bytes": 0,
                "details": f"Opery retornou URL direta do PDF ao invés do XML: {nf_pdf_url}",
                "processed_at": _now_iso(),
            }

        doc = {
            "log_id": log_id,
            "order_id": order_id,
            "status": "success" if ok else "failed",
            "attempts": attempts,
            "payload": payload,
            "response_status": result["status_code"],
            "response_body": result["response_text"],
            "response_json": result.get("response_json"),
            "xml_treatment": xml_treatment,
            "error": error_msg,
            "created_at": prev.get("created_at") if prev else _now_iso(),
            "updated_at": _now_iso(),
        }

        if prev:
            await db.opery_dispatch_log.update_one({"log_id": log_id}, {"$set": doc})
        else:
            await db.opery_dispatch_log.insert_one(doc)

        # Se a Opery devolveu numero de NF, XML ou PDF URL, guardamos no pedido
        if ok and (nf or nf_xml or nf_pdf_url):
            update: Dict[str, Any] = {
                "opery_nf_issued_at": _now_iso(),
                "opery_danfe_status": "rendered" if pdf_bytes else ("received_xml" if nf_xml else "pdf_url"),
            }
            if nf: update["opery_nf_number"] = str(nf)
            if nf_pdf_url: update["opery_nf_pdf_url"] = nf_pdf_url
            if nf_xml: update["opery_nf_xml"] = str(nf_xml)
            if nf_chave: update["opery_nf_chave"] = str(nf_chave)

            if pdf_bytes:
                import base64
                b64_pdf = base64.b64encode(pdf_bytes).decode("utf-8")
                data_url = f"data:application/pdf;base64,{b64_pdf}"
                nf_name = f"DANFE_{nf or order_id[-8:].upper()}.pdf"
                now = _now_iso()
                meta = {
                    "name": nf_name,
                    "mime": "application/pdf",
                    "size": len(pdf_bytes),
                    "uploaded_by": "opery_integration",
                    "uploaded_by_name": "Integração Opery (Automático)",
                    "uploaded_at": now,
                    "source": "opery",
                }
                try:
                    await db.orders_nf.update_one(
                        {"order_id": order_id},
                        {"$set": {"order_id": order_id, "data_url": data_url, **meta}},
                        upsert=True,
                    )
                    update["nf_meta"] = meta
                except Exception as e:
                    logger.warning(f"opery: erro ao salvar orders_nf para {order_id}: {e}")

            try:
                await db.orders.update_one({"order_id": order_id}, {"$set": update})
            except Exception as e:
                logger.warning(f"opery: nao consegui gravar nf_* no order {order_id}: {e}")

        logger.info(f"opery.dispatch order={order_id} status={doc['status']} http={result['status_code']} xml={xml_treatment['status']}")
        return doc
    except Exception as e:
        doc = {
            "log_id": log_id,
            "order_id": order_id,
            "status": "failed",
            "attempts": attempts,
            "payload": payload,
            "response_status": None,
            "response_body": None,
            "xml_treatment": {
                "status": "error",
                "xml_received": False,
                "details": f"Erro de comunicação: {e}",
                "processed_at": _now_iso(),
            },
            "error": f"Erro de conexão/execução: {str(e)}",
            "created_at": prev.get("created_at") if prev else _now_iso(),
            "updated_at": _now_iso(),
        }
        if prev:
            await db.opery_dispatch_log.update_one({"log_id": log_id}, {"$set": doc})
        else:
            await db.opery_dispatch_log.insert_one(doc)
        logger.error(f"opery.dispatch order={order_id} EXCEPTION: {e}")
        return doc


async def sync_or_fetch_order_xml(db, order_id: str, force_redispatch: bool = True) -> Dict[str, Any]:
    """Busca/sincroniza o XML e DANFE PDF de um pedido especifico.

    Se `force_redispatch` for True, re-executa a requisicao HTTP para a Opery (usando force=True).
    Re-tenta renderizar o DANFE PDF se o XML estiver salvo no banco.
    """
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise ValueError("Pedido não encontrado")

    dispatch_result = None
    if force_redispatch:
        dispatch_result = await dispatch_paid_order(db, order, force=True)
        # Recarrega o pedido atualizado
        order = await db.orders.find_one({"order_id": order_id}, {"_id": 0}) or order

    nf_xml = order.get("opery_nf_xml")
    import opery_nf
    pdf_bytes = opery_nf.render_danfe_pdf(nf_xml) if nf_xml else None

    if pdf_bytes and nf_xml:
        import base64
        b64_pdf = base64.b64encode(pdf_bytes).decode("utf-8")
        data_url = f"data:application/pdf;base64,{b64_pdf}"
        nf_num = order.get("opery_nf_number") or order_id[-8:].upper()
        nf_name = f"DANFE_{nf_num}.pdf"
        now = _now_iso()
        meta = {
            "name": nf_name,
            "mime": "application/pdf",
            "size": len(pdf_bytes),
            "uploaded_by": "opery_integration",
            "uploaded_by_name": "Integração Opery (Automático)",
            "uploaded_at": now,
            "source": "opery",
        }
        try:
            await db.orders_nf.update_one(
                {"order_id": order_id},
                {"$set": {"order_id": order_id, "data_url": data_url, **meta}},
                upsert=True,
            )
            await db.orders.update_one(
                {"order_id": order_id},
                {"$set": {"opery_danfe_status": "rendered", "opery_danfe_updated_at": now, "nf_meta": meta}}
            )
        except Exception as e:
            logger.warning(f"sync_or_fetch_order_xml: erro ao atualizar nf_meta para {order_id}: {e}")

    log = await db.opery_dispatch_log.find_one({"order_id": order_id}, {"_id": 0})

    return {
        "ok": True,
        "order_id": order_id,
        "has_xml": bool(nf_xml),
        "pdf_available": bool(pdf_bytes),
        "nf_number": order.get("opery_nf_number"),
        "nf_chave": order.get("opery_nf_chave"),
        "xml_treatment": (log or {}).get("xml_treatment") or {
            "status": "success" if pdf_bytes else ("render_failed" if nf_xml else "no_xml"),
            "xml_received": bool(nf_xml),
            "details": "DANFE PDF gerado com sucesso" if pdf_bytes else ("XML inválido" if nf_xml else "Sem XML"),
        },
        "dispatch": log,
    }


async def retry_failed_dispatches(db, limit: int = 20) -> Dict[str, Any]:
    """Reprocessa logs 'failed' ou 'pending_config'. Retorna contadores."""
    cfg = await load_config(db)
    outbound_url = cfg.get("outbound_url")
    outbound_token = cfg.get("outbound_token") or ""
    if not outbound_url:
        return {"success": 0, "failed": 0, "skipped": 0, "reason": "outbound_url nao configurado"}

    cursor = db.opery_dispatch_log.find(
        {"status": {"$in": ["failed", "pending_config"]}, "attempts": {"$lt": DISPATCH_MAX_RETRIES}},
        {"_id": 0},
    ).sort("created_at", 1).limit(limit)

    success = 0
    failed = 0
    async for log in cursor:
        payload = log["payload"]
        try:
            fresh_order = await db.orders.find_one({"order_id": log["order_id"]}, {"_id": 0})
            if fresh_order:
                u = await db.users.find_one({"user_id": fresh_order.get("user_id")}, {"_id": 0, "password_hash": 0}) if fresh_order.get("user_id") else None
                pmap = await _load_opery_products_map(db, fresh_order)
                payload = _build_outbound_payload(fresh_order, u, products_map=pmap)
        except Exception as e:
            logger.warning(f"opery.retry_failed_dispatches: fallback payload antigo para {log['order_id']}: {e}")
        result = await _do_dispatch(db, log["order_id"], outbound_url, outbound_token, payload)
        if result.get("status") == "success":
            success += 1
        else:
            failed += 1
    return {"success": success, "failed": failed, "skipped": 0}


def schedule_outbound(db, order: Dict[str, Any]):
    """Dispara em background (nao bloqueia o fluxo de pagamento)."""
    try:
        asyncio.create_task(dispatch_paid_order(db, order))
    except Exception as e:
        logger.error(f"opery.schedule_outbound falhou: {e}")
