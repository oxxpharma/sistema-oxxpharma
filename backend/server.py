"""
OxxPharma - E-commerce MVP (Fase 1)
Backend API: Auth, Products, Categories, Cart, Checkout, Orders, Addresses, Admin
"""

import os
import re
import uuid
import asyncio
import traceback
import bcrypt
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Union, Tuple, Set
from contextlib import asynccontextmanager

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, HTTPException, Depends, Request, Response, Query, BackgroundTasks, Header, UploadFile, File, Form, Body
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, field_validator
from motor.motor_asyncio import AsyncIOMotorClient
import jwt

import email_service
import card_service
import role_profiles
import payments_service
import ipag_service
import correios_service
import maxx_service
import tenant_service
import igvd_service
import multiplier_campaign
import melhorenvio_service
import store_extras
import network_suppression_service
import convenio_routes
import warranty_bonus_routes
import twofa_routes
import opery_service
import opery_routes
import audit_service
import pg_catalog_sync
import image_optimizer
import smart_search
import discount_rules_service
import abandoned_cart_routes
import chat_routes
import blog_routes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MONGO_URL = os.environ.get("MONGO_URL") or "mongodb://localhost:27017"
DB_NAME = os.environ.get("DB_NAME") or "oxxpharma_db"
JWT_SECRET = os.environ.get("JWT_SECRET") or "oxxpharma_secret_jwt_key_2026"
JWT_ALGORITHM = "HS256"

# ==================== HELPERS ====================

def gen_id(prefix=""):
    return f"{prefix}{uuid.uuid4().hex[:12]}"

def gen_referral_code() -> str:
    return uuid.uuid4().hex[:8].upper()

# Comissao por afiliado sobre vendas via link de indicacao (default - pode ser sobrescrito via settings)
AFFILIATE_COMMISSION_RATE = 0.08

# Tipos de rede MMN
NETWORK_CUSTOMER = "customer"      # Cliente comum - so 8% afiliado, sem MMN
NETWORK_1 = "network_1"            # Rede 1: importada do sistema externo
NETWORK_2 = "network_2"            # Rede 2: Propagandista promovido organicamente
_VALID_NETWORKS = {NETWORK_CUSTOMER, NETWORK_1, NETWORK_2}


def _normalize_networks(value, fallback=None) -> list:
    """Aceita string, lista ou None e retorna lista de redes validas (deduplicada)."""
    if isinstance(value, list):
        seen = []
        for v in value:
            s = str(v or "").strip()
            if s in _VALID_NETWORKS and s not in seen:
                seen.append(s)
        return seen or ([fallback] if fallback in _VALID_NETWORKS else [NETWORK_CUSTOMER])
    if isinstance(value, str) and value.strip() in _VALID_NETWORKS:
        return [value.strip()]
    return [fallback] if fallback in _VALID_NETWORKS else [NETWORK_CUSTOMER]


def _user_networks(user: dict) -> list:
    """Retorna as redes do usuario. Prioriza `networks`, cai para `network_type`."""
    nets = user.get("networks")
    if isinstance(nets, list) and nets:
        return [n for n in nets if n in _VALID_NETWORKS]
    nt = user.get("network_type") or NETWORK_CUSTOMER
    return [nt] if nt in _VALID_NETWORKS else [NETWORK_CUSTOMER]


def _user_in_network(user: dict, network: str) -> bool:
    return network in _user_networks(user)

DEFAULT_SETTINGS = {
    "affiliate_commission_rate": 0.08,
    # Percentuais por geracao em % (ex: 5.0 = 5%)
    "network1_generations": [5.0, 3.0, 2.0, 1.0, 1.0, 0.5],
    "network2_generations": [5.0, 3.0, 2.0, 1.0, 1.0, 0.5],
    "propaganda_threshold_referrals": 5,       # minimo de indicacoes/mes para virar "em alta"
    "propaganda_threshold_period_days": 30,     # janela de analise
    "withdrawal_enabled": False,                # saques ativos/desativados
    "withdrawal_min_amount": 50.0,              # valor minimo de saque
    "withdrawal_release_days": 15,              # dias apos pagamento do pedido para liberar para saque
    # Dados da empresa (para notas de faturamento)
    "company_name": "OxxPharma Farmacia Ltda",
    "company_cnpj": "",
    "company_address": "",
    "company_city": "",
    "company_state": "",
    "company_zip": "",
    "company_phone": "",
    "company_email": "contato@oxxpharma.com",
    "invoice_prefix": "OXX",
    "invoice_counter": 0,                       # incrementado a cada emissao
    # Email (Resend)
    "email_enabled": False,
    "resend_api_key": "",
    "email_from": "OxxPharma <onboarding@resend.dev>",
    "email_admin_recipients": "",               # lista de emails (virgula) que recebem alertas admin
    # Gatilhos on/off (admin controla granularmente)
    "email_trigger_order_created": True,
    "email_trigger_order_paid": True,
    "email_trigger_order_shipped": True,
    "email_trigger_order_delivered": True,
    "email_trigger_commission_earned": True,
    "email_trigger_admin_new_candidate": True,
    "email_trigger_admin_new_order": True,
    # Email que recebe a fatura detalhada de cada pedido PAGO (vazio = desabilitado)
    "order_invoice_email_to": "",
    "email_trigger_welcome": True,
    # Webhook inbound Rede 1
    "external_webhook_token": "",               # gerado no seed
    # Iter 61: WhatsApp de vendas (botao "Comprar pelo WhatsApp" na PDP)
    "whatsapp_enabled": False,
    "whatsapp_number": "",                       # formato E.164 sem sinal, ex: 5511999998888
    "whatsapp_message_template": (
        "Olá! Tenho interesse no produto *{product_name}* — R$ {product_price}.\n"
        "Link: {product_url}"
    ),
    # D4Sign Integração de Contratos de Convênio
    "d4sign_enabled": False,
    "d4sign_token_api": "",
    "d4sign_crypt_key": "",
    "d4sign_safe_uuid": "",
    "d4sign_folder_uuid": "",
    "d4sign_environment": "production",
    "d4sign_oxx_signer_name": "OxxPharma Magistral",
    "d4sign_oxx_signer_email": "convenio@oxxpharma.com",
    # iPag Gateway
    "active_payment_provider": "mercadopago",
    "ipag_environment": "sandbox",
    "ipag_sandbox_api_id": "",
    "ipag_sandbox_api_key": "",
    "ipag_prod_api_id": "",
    "ipag_prod_api_key": "",
    # Baixa automatica de pedidos com pagamento pendente expirado
    "pending_order_auto_writeoff_enabled": False,
    "pending_order_auto_writeoff_value": 72,
    "pending_order_auto_writeoff_unit": "hours",  # "hours" | "days"
    "pending_order_auto_writeoff_hours": 72.0,
    "pending_order_auto_writeoff_last_run": None,
    "pending_order_auto_writeoff_last_count": 0,
}

async def get_settings(db):
    s = await db.settings.find_one({"_id": "global"})
    if not s:
        s = {"_id": "global", **DEFAULT_SETTINGS, "updated_at": now_iso()}
        await db.settings.insert_one(s)
    # Garantir campos novos (merge com defaults)
    merged = {**DEFAULT_SETTINGS, **{k: v for k, v in s.items() if k != "_id"}}
    if "header_nav_items" in merged and isinstance(merged["header_nav_items"], list):
        merged["header_nav_items"] = [
            {
                **it,
                "url": re.sub(r"^/produtos\?(?:categoria|category)=", "/categoria/", it.get("url", ""))
            } if isinstance(it, dict) and ("/produtos?categoria=" in it.get("url", "") or "/produtos?category=" in it.get("url", "")) else it
            for it in merged["header_nav_items"]
        ]
    return merged


_search_vocab_cache = {"vocab": set(), "timestamp": 0}

async def get_cached_search_vocabulary(db) -> Set[str]:
    import time
    now = time.time()
    if _search_vocab_cache["vocab"] and (now - _search_vocab_cache["timestamp"] < 300):
        return _search_vocab_cache["vocab"]

    try:
        prods = await db.products.find({"active": True}, {"_id": 0, "name": 1, "description": 1, "brand": 1, "category": 1, "seo_keywords": 1}).to_list(500)
        cats = await db.categories.find({"active": True}, {"_id": 0, "name": 1}).to_list(100)
        subs = await db.subcategories.find({"active": True}, {"_id": 0, "name": 1}).to_list(100)
        stg = await _get_site_settings(db)
        custom_syns = stg.get("search_synonyms") or {}
        vocab = smart_search.build_vocabulary_from_db_items(prods, cats, subs, custom_synonyms=custom_syns)
        _search_vocab_cache["vocab"] = vocab
        _search_vocab_cache["timestamp"] = now
        return vocab
    except Exception as e:
        logger.warning(f"Erro ao construir vocabulário de busca: {e}")
        return set()


def get_app_url():
    """URL pública do app (usado em emails, links, redirects)."""
    url = os.environ.get("APP_URL") or os.environ.get("BACKEND_URL") or os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:3000"
    return url.rstrip("/")


def order_ctx(order: dict, user: dict):
    oid = order.get("order_id", "")
    app_url = get_app_url()
    return {
        "order": order,
        "user": user,
        "order_short_id": (oid[-8:].upper() if oid else ""),
        "order_link": f"{app_url}/pedido/{oid}",
        "referral_link": f"{app_url}/?ref={user.get('referral_code', '')}" if user.get('referral_code') else app_url,
    }


async def admin_recipients(db) -> List[str]:
    settings = await get_settings(db)
    raw = (settings.get("email_admin_recipients") or "").strip()
    if not raw:
        # Fallback: todos os usuarios com role=admin
        admins = await db.users.find({"role": "admin"}, {"_id": 0, "email": 1}).to_list(20)
        return [a.get("email") for a in admins if a.get("email")]
    return [x.strip() for x in raw.split(",") if x.strip()]

def hash_pw(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_pw(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))

def create_token(user_id: str, email: str, role: str = "customer") -> str:
    return jwt.encode({
        "sub": user_id, "email": email, "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(days=7), "type": "access"
    }, JWT_SECRET, algorithm=JWT_ALGORITHM)

def now_iso():
    return datetime.now(timezone.utc).isoformat()

async def get_current_user(request: Request):
    # Prioridade: header Authorization > cookie. Isso eh critico para impersonation,
    # onde o frontend troca o token no localStorage mas o cookie do admin permanece.
    auth = request.headers.get("Authorization", "")
    token = None
    if auth.startswith("Bearer "):
        token = auth[7:]
    if not token:
        token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=401, detail="Nao autenticado")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user = await request.app.db.users.find_one({"user_id": payload["sub"]}, {"_id": 0})
        if not user:
            raise HTTPException(status_code=401, detail="Usuario nao encontrado")
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expirado")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Token invalido")

async def get_optional_user(request: Request):
    try:
        return await get_current_user(request)
    except Exception:
        return None

def require_admin():
    """Admin-level: qualquer role com acesso ao /backoffice (super_admin, admin, financeiro, comercial)."""
    async def dep(user: dict = Depends(get_current_user)):
        if not _is_admin_level(user):
            raise HTTPException(status_code=403, detail="Acesso negado")
        return user
    return dep


ADMIN_ROLES = {"admin", "super_admin", "financeiro", "comercial", "estoque"}


def _is_admin_level(user: dict) -> bool:
    """Retorna True se o user tem acesso ao backoffice (qualquer role admin)."""
    r = user.get("role")
    return r in ADMIN_ROLES or user.get("access_level", 99) <= 1


def _role_of(user: dict) -> str:
    """Normaliza a role do usuario. Legacy 'admin' continua como super_admin a menos
    que tenha role explicito diferente."""
    return user.get("role") or "customer"


def require_role(*allowed_roles):
    """Restringe a um conjunto especifico de roles. Super_admin sempre passa."""
    async def dep(user: dict = Depends(get_current_user)):
        r = _role_of(user)
        if r == "super_admin" or r == "admin" or r in allowed_roles:
            # 'admin' legado = super_admin
            if r in ("super_admin", "admin") or r in allowed_roles:
                return user
        raise HTTPException(status_code=403, detail="Acesso negado para este papel")
    return dep


def require_super_admin():
    """Strict: apenas role='super_admin'. Admin novo NAO entra."""
    async def dep(user: dict = Depends(get_current_user)):
        r = _role_of(user)
        if r != "super_admin":
            raise HTTPException(status_code=403, detail="Apenas Super Admin")
        return user
    return dep

def set_cookie(response: Response, token: str):
    response.set_cookie(key="access_token", value=token, httponly=True, secure=False, samesite="lax", max_age=7*24*60*60, path="/")

# ==================== MODELS ====================

class AuthRegister(BaseModel):
    email: EmailStr
    password: str
    name: str
    phone: Optional[str] = None
    cpf: Optional[str] = None
    sponsor_code: Optional[str] = None  # Codigo de indicacao (referral do afiliado)

class AuthLogin(BaseModel):
    email: EmailStr
    password: str

class AddressCreate(BaseModel):
    label: Optional[str] = "Casa"
    street: str
    number: str
    complement: Optional[str] = None
    neighborhood: str
    city: str
    state: str
    zip_code: str
    is_default: bool = False

    @field_validator("zip_code")
    @classmethod
    def _validate_zip(cls, v: str) -> str:
        digits = re.sub(r"\D", "", v or "")
        if len(digits) != 8:
            raise ValueError("CEP invalido: precisa ter 8 digitos (ex: 01310-100)")
        # Normaliza para 12345-678 (mantem formato comum no Brasil)
        return f"{digits[:5]}-{digits[5:]}"

    @field_validator("street", "number", "neighborhood", "city", "state")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("Campo obrigatorio nao preenchido")
        return v.strip()

class ProductCreate(BaseModel):
    name: str
    description: str
    description_html: Optional[str] = None  # Iter 61: HTML rico do editor TipTap (fallback: description em texto puro)
    price: float
    discount_price: Optional[float] = None
    category: Optional[str] = None  # legado - mantido para compat; usar `categories` daqui pra frente
    categories: List[str] = []  # Iter 61: multi-categoria
    subcategory: Optional[str] = None  # legado
    subcategories: List[str] = []  # Iter 61: multi-subcategoria
    images: List[str] = []
    stock: int = 0
    manage_stock: Optional[bool] = True  # True: controla estoque (bloqueia quando zerar); False: vende ilimitado sem controle
    active: bool = True
    featured: bool = False
    brand: Optional[str] = None
    weight: Optional[float] = None
    length_cm: Optional[float] = None
    width_cm: Optional[float] = None
    height_cm: Optional[float] = None
    points_value: float = 0  # Pontos atribuidos por unidade comprada (manual pelo admin)
    pricing_tiers: List[Dict] = []  # [{type:'guest'|'logged'|'category', user_category_id?, price, label?}]
    # Iter 43: identificacao fiscal/logistica
    sku: Optional[str] = None
    ean: Optional[str] = None
    # Iter 43: override de preco por tenant {tenant_id: price}. Vazio = usa preco padrao.
    price_by_tenant: Optional[Dict[str, float]] = None
    # Iter 61: novos campos
    consumption_days: Optional[int] = None  # tempo de consumo estimado (dias)
    features: List[str] = []  # bullet points de caracteristicas (mostrado abaixo do nome)
    custom_fields: List[Dict] = []  # [{id?, title, text}] - quadros abaixo do botao comprar
    # SEO (Search Engine Optimization)
    slug: Optional[str] = None
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    seo_keywords: Optional[str] = None
    canonical_url: Optional[str] = None
    # Iter 68: Kits de Produtos (compostos por múltiplos SKUs e produtos da loja)
    is_kit: Optional[bool] = False
    kit_items: Optional[List[Dict[str, Any]]] = []
    # Variações de produto (cor, tamanho, tipo, personalizado — cada uma com foto própria)
    variation_type: Optional[str] = None          # 'cor' | 'tamanho' | 'tipo' | 'personalizado' | None
    variation_type_label: Optional[str] = None    # Nome customizado (ex: 'Sabor', 'Volume')
    variations: Optional[List[Dict[str, Any]]] = []


ProductCreate.model_rebuild()

class CategoryCreate(BaseModel):
    name: str
    description: Optional[str] = None
    image_url: Optional[str] = None
    icon: Optional[str] = None
    icon_svg: Optional[str] = None
    parent: Optional[str] = None
    order: int = 0
    active: bool = True
    # SEO (Search Engine Optimization)
    slug: Optional[str] = None
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    seo_keywords: Optional[str] = None
    canonical_url: Optional[str] = None

class CartItemAdd(BaseModel):
    product_id: str
    quantity: int = 1
    variation_id: Optional[str] = None

class CheckoutData(BaseModel):
    address_id: str
    payment_method: str = "pix"  # pix | credit_card | boleto | payroll (Iter 66: desconto em folha)
    notes: Optional[str] = None
    ref_code: Optional[str] = None  # Codigo de indicacao do afiliado (URL ?ref=XXX)
    coupon_code: Optional[str] = None  # Cupom aplicado no checkout
    shipping_price: Optional[float] = None   # valor escolhido na cotacao
    shipping_service_name: Optional[str] = None
    shipping_carrier: Optional[str] = None
    shipping_service_id: Optional[str] = None
    shipping_delivery_days: Optional[int] = None
    voucher_amount: Optional[float] = None  # Iter 36: usa saldo de voucher pre-pago (parcial ou total)
    pickup: Optional[bool] = False  # Iter 47: cliente quer retirar no local (zera frete, usa endereco da loja)
    customer_cep: Optional[str] = None  # CEP do cliente para validar proximidade na retirada no local
    # Iter 66 (Convenio): aceite digital exigido por lei para desconto em folha
    payroll_accepted: Optional[bool] = False
    payroll_terms_version: Optional[str] = "v1"
    payroll_installments: Optional[int] = 1
    payroll_terms_text: Optional[str] = None
    # Iter 66.3: usar bonus de garantia (Ozoxx) — quantidade de unidades a consumir
    warranty_bonus_units: Optional[int] = 0
    # Iter 67: Uso de saldo de Cashback por geração (até 30% de desconto)
    use_cashback: Optional[bool] = False
    cashback_amount: Optional[float] = None
    cashback_accepted: Optional[bool] = False
    cashback_terms_text: Optional[str] = None
    cashback_client_info: Optional[Dict[str, Any]] = None


CheckoutData.model_rebuild()

class WithdrawalCreate(BaseModel):
    amount: float
    pix_key: str
    pix_key_type: str  # cpf | email | phone | random
    pix_name: str
    pix_cpf: str
    notes: Optional[str] = None


# ==================== ADMIN ROLE PROFILES - GESTÃO PERSONALIZADA DE PERFIS ====================

class RoleProfileCreate(BaseModel):
    """Modelo para criar um novo perfil personalizado."""
    name: str
    description: Optional[str] = None
    pages: List[str]  # Lista de páginas que o perfil pode acessar
    admin_access: bool = False  # Se True, usuário com este perfil acessa o backoffice


class RoleProfileUpdate(BaseModel):
    """Modelo para atualizar um perfil."""
    name: Optional[str] = None
    description: Optional[str] = None
    pages: Optional[List[str]] = None
    admin_access: Optional[bool] = None

# ==================== LIFESPAN ====================

async def seed_admin(db):
    email = os.environ.get("ADMIN_EMAIL", "admin@oxxpharma.com")
    pw = os.environ.get("ADMIN_PASSWORD", "admin123")
    existing = await db.users.find_one({"email": email})
    if not existing:
        await db.users.insert_one({
            "user_id": gen_id("user_"), "email": email, "password_hash": hash_pw(pw),
            "name": "Administrador OxxPharma", "phone": None, "role": "super_admin",
            "access_level": 0, "status": "active", "addresses": [],
            "referral_code": gen_referral_code(),
            "sponsor_id": None, "sponsor_code": None,
            "network_type": NETWORK_CUSTOMER,
            "network_sponsor_id": None,
            "external_id": None,
            "created_at": now_iso(),
        })
        logger.info(f"Admin criado: {email}")
    else:
        update = {}
        if not verify_pw(pw, existing.get("password_hash", "")):
            update["password_hash"] = hash_pw(pw)
        if not existing.get("referral_code"):
            update["referral_code"] = gen_referral_code()
        # Iter 38: admin seed sempre garante role=super_admin.
        # Usuarios com role legado 'admin' sao promovidos para super_admin.
        if existing.get("role") not in ("super_admin",):
            update["role"] = "super_admin"
            update["access_level"] = 0
        if update:
            await db.users.update_one({"email": email}, {"$set": update})

async def seed_categories(db):
    count = await db.categories.count_documents({})
    if count == 0:
        cats = [
            {"category_id": gen_id("cat_"), "name": "Medicamentos", "description": "Medicamentos em geral", "image_url": "", "parent": None, "order": 1, "active": True, "created_at": now_iso()},
            {"category_id": gen_id("cat_"), "name": "Dermocosmeticos", "description": "Cuidados com a pele", "image_url": "", "parent": None, "order": 2, "active": True, "created_at": now_iso()},
            {"category_id": gen_id("cat_"), "name": "Vitaminas e Suplementos", "description": "Vitaminas e suplementos alimentares", "image_url": "", "parent": None, "order": 3, "active": True, "created_at": now_iso()},
            {"category_id": gen_id("cat_"), "name": "Higiene Pessoal", "description": "Produtos de higiene", "image_url": "", "parent": None, "order": 4, "active": True, "created_at": now_iso()},
            {"category_id": gen_id("cat_"), "name": "Infantil", "description": "Produtos infantis", "image_url": "", "parent": None, "order": 5, "active": True, "created_at": now_iso()},
            {"category_id": gen_id("cat_"), "name": "Bem-estar", "description": "Produtos para bem-estar", "image_url": "", "parent": None, "order": 6, "active": True, "created_at": now_iso()},
        ]
        await db.categories.insert_many(cats)
        logger.info("Categorias padrao criadas")

async def seed_products(db):
    count = await db.products.count_documents({})
    if count == 0:
        prods = [
            {"product_id": gen_id("prod_"), "name": "Vitamina C 1000mg", "description": "Vitamina C efervescente com 10 comprimidos. Reforco para imunidade.", "price": 29.90, "discount_price": 22.90, "category": "Vitaminas e Suplementos", "images": ["https://images.unsplash.com/photo-1584308666744-24d5c474f2ae?w=400"], "stock": 150, "active": True, "featured": True, "brand": "OxxVita", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Protetor Solar FPS 50", "description": "Protetor solar facial e corporal com alta protecao. Textura leve.", "price": 89.90, "discount_price": 69.90, "category": "Dermocosmeticos", "images": ["https://images.unsplash.com/photo-1556228578-0d85b1a4d571?w=400"], "stock": 80, "active": True, "featured": True, "brand": "OxxDerm", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Omega 3 EPA DHA", "description": "Oleo de peixe concentrado com 60 capsulas. Saude cardiovascular.", "price": 59.90, "discount_price": 44.90, "category": "Vitaminas e Suplementos", "images": ["https://images.unsplash.com/photo-1550572017-edd951aa8f72?w=400"], "stock": 200, "active": True, "featured": True, "brand": "OxxVita", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Shampoo Anticaspa 200ml", "description": "Shampoo anticaspa de uso diario. Controle eficaz.", "price": 34.90, "discount_price": None, "category": "Higiene Pessoal", "images": ["https://images.unsplash.com/photo-1631729371254-42c2892f0e6e?w=400"], "stock": 120, "active": True, "featured": False, "brand": "OxxCare", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Creme Hidratante Corporal", "description": "Hidratante corporal com vitamina E. Pele macia e sedosa.", "price": 45.90, "discount_price": 35.90, "category": "Dermocosmeticos", "images": ["https://images.unsplash.com/photo-1608248543803-ba4f8c70ae0b?w=400"], "stock": 90, "active": True, "featured": True, "brand": "OxxDerm", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Multivitaminico A-Z", "description": "Complexo multivitaminico completo com 30 comprimidos.", "price": 39.90, "discount_price": 29.90, "category": "Vitaminas e Suplementos", "images": ["https://images.unsplash.com/photo-1559757175-7cb057fba93c?w=400"], "stock": 250, "active": True, "featured": False, "brand": "OxxVita", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Fralda Infantil P c/40", "description": "Fraldas descartaveis tamanho P com 40 unidades.", "price": 49.90, "discount_price": 39.90, "category": "Infantil", "images": ["https://images.unsplash.com/photo-1515488042361-ee00e0ddd4e4?w=400"], "stock": 60, "active": True, "featured": False, "brand": "OxxBaby", "created_at": now_iso()},
            {"product_id": gen_id("prod_"), "name": "Colageno Hidrolisado", "description": "Colageno em po com 300g. Pele, cabelos e unhas.", "price": 79.90, "discount_price": 59.90, "category": "Bem-estar", "images": ["https://images.unsplash.com/photo-1556228724-4e756cee32a3?w=400"], "stock": 100, "active": True, "featured": True, "brand": "OxxVita", "created_at": now_iso()},
        ]
        await db.products.insert_many(prods)
        logger.info("Produtos demo criados")

@asynccontextmanager
async def lifespan(app: FastAPI):
    app.mongodb_client = AsyncIOMotorClient(MONGO_URL)
    app.db = app.mongodb_client[DB_NAME]
    logger.info("Conectado ao MongoDB")
    try:
        await app.db.users.create_index("email", unique=True)
        await app.db.users.create_index("user_id", unique=True)
        await app.db.users.create_index("referral_code", unique=True, partialFilterExpression={"referral_code": {"$type": "string"}})
        await app.db.products.create_index("product_id", unique=True)
        await app.db.products.create_index("category")
        await app.db.orders.create_index("order_id", unique=True)
        await app.db.orders.create_index("user_id")
        await app.db.orders.create_index("written_off")
        await app.db.orders.create_index("invoice_number", unique=True, sparse=True)
        await app.db.categories.create_index("category_id", unique=True)
        await app.db.carts.create_index("user_id", unique=True)
        await app.db.commissions.create_index("commission_id", unique=True)
        await app.db.commissions.create_index("user_id")
        await app.db.commissions.create_index([("user_id", 1), ("status", 1)])
        await app.db.commissions.create_index("withdrawal_id")
        await app.db.cashback_usages.create_index("usage_id", unique=True)
        await app.db.cashback_usages.create_index("order_id")
        await app.db.cashback_usages.create_index([("user_id", 1), ("status", 1)])
    except Exception as e:
        logger.warning(f"Aviso ao criar índices no startup: {e}")
    # Iter 42: indice unico para impedir duplicacao por (order, beneficiario, tipo, geracao)
    try:
        await app.db.commissions.create_index(
            [("order_id", 1), ("user_id", 1), ("type", 1), ("generation", 1)],
            unique=True,
            name="uq_commission_per_beneficiary",
        )
    except Exception as e:
        logger.warning(f"could not create uq_commission_per_beneficiary index: {e}")
    await app.db.users.create_index("network_type")
    await app.db.users.create_index("networks")
    await app.db.users.create_index("network_sponsor_id")
    await app.db.users.create_index("external_id", sparse=True)
    await app.db.users.create_index("leader_external_id", sparse=True)
    await app.db.users.create_index("cpf_digits", sparse=True)
    await igvd_service.ensure_indexes(app.db)
    await network_suppression_service.ensure_indexes(app.db)
    await opery_service.ensure_indexes(app.db)
    await abandoned_cart_routes.ensure_indexes(app.db)
    await chat_routes.ensure_indexes(app.db)
    await blog_routes.ensure_indexes(app.db)
    # Iter 62 (SEO): backfill de slugs em categorias/subcategorias que ainda nao tem
    try:
        async for c in app.db.categories.find({"$or": [{"slug": None}, {"slug": {"$exists": False}}, {"slug": ""}]}, {"_id": 0, "category_id": 1, "name": 1}):
            base = _slugify(c.get("name") or "categoria")
            unique = await _ensure_unique_slug(app.db, "categories", base, exclude_id_field="category_id", exclude_id=c.get("category_id"))
            await app.db.categories.update_one({"category_id": c["category_id"]}, {"$set": {"slug": unique}})
        async for sc in app.db.subcategories.find({"$or": [{"slug": None}, {"slug": {"$exists": False}}, {"slug": ""}]}, {"_id": 0, "subcategory_id": 1, "name": 1}):
            base = _slugify(sc.get("name") or "subcategoria")
            unique = await _ensure_unique_slug(app.db, "subcategories", base, exclude_id_field="subcategory_id", exclude_id=sc.get("subcategory_id"))
            await app.db.subcategories.update_one({"subcategory_id": sc["subcategory_id"]}, {"$set": {"slug": unique}})
    except Exception as e:
        logger.warning(f"Slug backfill falhou (nao critico): {e}")
    # Iter 67 (Navegação & SEO): normaliza links legados em header_nav_items (/produtos?categoria=... -> /categoria/...)
    try:
        async for doc in app.db.settings.find({"_id": {"$in": ["site", "site:oxxpharma", "global"]}}):
            nav = doc.get("header_nav_items") or []
            if isinstance(nav, list) and any(("/produtos?categoria=" in (it.get("url") or "") or "/produtos?category=" in (it.get("url") or "")) for it in nav):
                fixed_nav = [
                    {
                        **it,
                        "url": re.sub(r"^/produtos\?(?:categoria|category)=", "/categoria/", it.get("url", ""))
                    } if isinstance(it, dict) and ("/produtos?categoria=" in (it.get("url") or "") or "/produtos?category=" in (it.get("url") or "")) else it
                    for it in nav
                ]
                await app.db.settings.update_one({"_id": doc["_id"]}, {"$set": {"header_nav_items": fixed_nav}})
                logger.info(f"Normalizado header_nav_items no startup para {doc['_id']}")
    except Exception as e:
        logger.warning(f"Aviso ao normalizar header_nav_items no startup: {e}")
    await app.db.withdrawals.create_index("withdrawal_id", unique=True)
    await app.db.withdrawals.create_index("user_id")
    await app.db.withdrawals.create_index([("status", 1), ("created_at", -1)])
    # Iter 43: slug e' unico por tenant (None = global). Remove indice antigo se necessario.
    try:
        await app.db.email_templates.drop_index("slug_1")
    except Exception:
        pass
    await app.db.email_templates.create_index(
        [("slug", 1), ("tenant", 1)], unique=True, name="uq_slug_per_tenant"
    )
    await app.db.email_templates.create_index("template_id", unique=True)
    await app.db.email_logs.create_index("log_id", unique=True)
    await app.db.email_logs.create_index("created_at")
    await app.db.webhook_logs.create_index("log_id", unique=True)
    await app.db.webhook_logs.create_index("created_at")
    await email_service.seed_default_templates(app.db)
    await app.db.card_batches.create_index("batch_id", unique=True)
    await app.db.card_batches.create_index("created_at")
    await app.db.card_api_logs.create_index("log_id", unique=True)
    await app.db.card_api_logs.create_index("created_at")
    # Iter 39: cliques no link de indicacao
    await app.db.referral_clicks.create_index("owner_user_id")
    await app.db.referral_clicks.create_index("created_at")
    # Migracao: se ainda nao rodou, reseta referral_codes -> None e marca referral_program_active=False
    migration = await app.db.migrations.find_one({"_id": "reset_referrals_for_card_program"})
    if not migration:
        await app.db.users.update_many(
            {"role": {"$ne": "admin"}},
            {
                "$unset": {"referral_code": ""},
                "$set": {
                    "referral_program_active": False,
                    "referral_enrollment": None,
                    "referral_enrolled_at": None,
                },
            },
        )
        # Admin continua com codigo (pode indicar normal)
        await app.db.users.update_many(
            {"role": "admin", "referral_program_active": {"$exists": False}},
            {"$set": {"referral_program_active": True}},
        )
        await app.db.migrations.insert_one({"_id": "reset_referrals_for_card_program", "ran_at": now_iso()})
        logger.info("Migracao reset_referrals_for_card_program aplicada")
    # Inicia scheduler do cartao
    card_service.start_scheduler(lambda: app.db)
    # Iter 54: adiciona cron da campanha do multiplicador (dia 1 as 00:05 BR)
    try:
        from apscheduler.triggers.cron import CronTrigger as _CT
        _sch = card_service._scheduler
        if _sch:
            async def _multiplier_cron():
                try:
                    mk = multiplier_campaign.month_key()
                    res = await multiplier_campaign.evaluate_month(app.db, mk)
                    logger.info(f"[multiplier-cron] mes {mk}: {res}")
                except Exception as e:
                    logger.exception(f"[multiplier-cron] falhou: {e}")
            _sch.add_job(_multiplier_cron, _CT(day=1, hour=0, minute=5, timezone=multiplier_campaign.TZ_BR), id="multiplier_monthly_eval", replace_existing=True)
            logger.info("Scheduler campanha do multiplicador registrado (dia 1 00:05 BR)")
            # Iter 66 (Convenio): fechamento mensal + envio de emails para RH (dia 1 00:15 BR)
            async def _convenio_closing_cron():
                try:
                    from datetime import timedelta as _td
                    now_br = datetime.now(tz=multiplier_campaign.TZ_BR)
                    prev_month = (now_br.replace(day=1) - _td(days=1)).strftime("%Y-%m")
                    res = await convenio_routes.process_monthly_closing(app.db, prev_month)
                    logger.info(f"[convenio-closing-cron] {prev_month}: {res['closed_companies']} empresas, R$ {res['total_amount']:.2f}")
                    # Envia emails para cada empresa fechada
                    for b_info in res.get("billings", []):
                        billing = await app.db.company_billings.find_one({"billing_id": b_info["billing_id"]}, {"_id": 0})
                        if not billing or not billing.get("company_email"):
                            continue
                        subject = f"Fechamento mensal Convenio · {billing['period_month']} · R$ {billing['total_amount']:.2f}"
                        rows = "".join(
                            f"<tr><td>{e['employee_name']}</td><td>{len(e.get('orders', []))}</td><td style='text-align:right'>R$ {e['total']:.2f}</td></tr>"
                            for e in billing.get("employees", [])
                        )
                        html = f"""<h2>Fechamento mensal — {billing['period_month']}</h2>
<p>Empresa: <b>{billing['company_name']}</b></p>
<p>Total: <b>R$ {billing['total_amount']:.2f}</b> em {billing['charges_count']} cobranças.</p>
<table border='1' cellpadding='8' style='border-collapse:collapse'>
<thead><tr><th>Funcionário</th><th>Nº pedidos</th><th>Total</th></tr></thead>
<tbody>{rows}</tbody></table>
<p style='margin-top:16px'>Consulte o painel <a href='{get_app_url()}/empresa/fechamento'>/empresa/fechamento</a> para o detalhamento completo.</p>"""
                        try:
                            await email_service.send_email(app.db, billing["company_email"], subject, html)
                        except Exception as e:
                            logger.error(f"[convenio-closing-cron] email {billing['company_email']} falhou: {e}")
                except Exception as e:
                    logger.exception(f"[convenio-closing-cron] falhou: {e}")
            _sch.add_job(_convenio_closing_cron, _CT(day=1, hour=0, minute=15, timezone=multiplier_campaign.TZ_BR), id="convenio_monthly_closing", replace_existing=True)
            logger.info("Scheduler fechamento mensal do Convenio registrado (dia 1 00:15 BR)")
            # Baixa automatica de pedidos pendentes expirados (verifica a cada 15 minutos)
            async def _pending_orders_auto_writeoff_cron():
                try:
                    res = await process_auto_writeoff_pending_orders(app.db, force_run=False, actor="auto")
                    if res.get("written_off_count", 0) > 0:
                        logger.info(f"[auto-writeoff-cron] Baixa automatica executada: {res['written_off_count']} pedido(s)")
                except Exception as e:
                    logger.exception(f"[auto-writeoff-cron] falhou: {e}")
            _sch.add_job(_pending_orders_auto_writeoff_cron, _CT(minute="*/15", timezone=multiplier_campaign.TZ_BR), id="pending_orders_auto_writeoff", replace_existing=True)
            logger.info("Scheduler baixa automatica de pedidos pendentes registrado (a cada 15 min)")
    except Exception as e:
        logger.warning(f"Falha ao registrar cron da campanha do multiplicador: {e}")
    # indice unico para multiplier_status
    try:
        await app.db.multiplier_status.create_index([("user_id", 1), ("month", 1)], unique=True)
        await app.db.multiplier_status.create_index("month")
        await app.db.multiplier_status.create_index([("month", 1), ("active", 1)])
    except Exception as _e:
        logger.warning(f"multiplier_status index: {_e}")
    # Garantir token de webhook
    settings_doc = await app.db.settings.find_one({"_id": "global"}) or {}
    if not settings_doc.get("external_webhook_token"):
        await app.db.settings.update_one(
            {"_id": "global"},
            {"$set": {"external_webhook_token": gen_referral_code() + gen_referral_code()}},
            upsert=True,
        )
    await seed_admin(app.db)
    await seed_categories(app.db)
    await seed_products(app.db)
    # Iter 43: bootstrap multi-tenant
    await tenant_service.bootstrap_tenants(app.db)
    # Backfill: marca todos pedidos/carrinhos/comissoes existentes sem tenant -> oxxpharma
    backfill_done = await app.db.migrations.find_one({"_id": "tenant_backfill_v1"})
    if not backfill_done:
        for coll in ("orders", "carts", "commissions", "points_log",
                     "payment_webhook_logs", "coupons", "vouchers"):
            try:
                await app.db[coll].update_many(
                    {"tenant": {"$exists": False}},
                    {"$set": {"tenant": tenant_service.DEFAULT_TENANT}},
                )
            except Exception as e:
                logger.warning(f"backfill tenant em {coll} falhou: {e}")
        await app.db.migrations.insert_one({"_id": "tenant_backfill_v1", "ran_at": now_iso()})
        logger.info("Iter 43: tenant backfill v1 aplicado (oxxpharma)")

    # Iter 68: backfill do array `networks` a partir do campo `network_type` (multi-rede)
    networks_migration = await app.db.migrations.find_one({"_id": "networks_array_backfill_v1"})
    if not networks_migration:
        try:
            # Copia network_type -> networks: [network_type] para todos que ainda nao tem
            cursor = app.db.users.find({"networks": {"$exists": False}}, {"_id": 0, "user_id": 1, "network_type": 1})
            updated = 0
            async for u in cursor:
                nt = u.get("network_type") or NETWORK_CUSTOMER
                await app.db.users.update_one({"user_id": u["user_id"]}, {"$set": {"networks": [nt]}})
                updated += 1
            await app.db.migrations.insert_one({"_id": "networks_array_backfill_v1", "ran_at": now_iso(), "updated": updated})
            logger.info(f"Iter 68: networks array backfill aplicado ({updated} usuarios)")
        except Exception as e:
            logger.warning(f"networks array backfill falhou: {e}")
    # PageSpeed / LCP: Converte imagens base64 pesadas existentes no banco (layouts e settings) para WebP leve
    img_migration = await app.db.migrations.find_one({"_id": "optimize_stored_images_webp_v1"})
    if not img_migration:
        try:
            total_before = 0
            total_after = 0
            converted = 0

            def _opt(val, max_w=1920, max_h=1200, q=82):
                nonlocal total_before, total_after, converted
                if isinstance(val, str) and val.startswith("data:image/") and "image/svg" not in val:
                    b_len = len(val)
                    try:
                        opt_val, _ = image_optimizer.optimize_image_data_url(val, max_width=max_w, max_height=max_h, quality=q)
                        if len(opt_val) < b_len:
                            total_before += b_len
                            total_after += len(opt_val)
                            converted += 1
                            return opt_val
                    except Exception as err:
                        logger.warning(f"Falha ao otimizar imagem no startup: {err}")
                return val

            # 1. Otimizar layouts (carrossel, banners da home)
            async for lay in app.db.page_layouts.find({"blocks": {"$exists": True}}):
                blocks = lay.get("blocks") or []
                changed = False
                for b in blocks:
                    props = b.get("props") or {}
                    if "slides" in props and isinstance(props["slides"], list):
                        for s in props["slides"]:
                            if s.get("image_url"):
                                n = _opt(s["image_url"], 1920, 1200, 82)
                                if n != s["image_url"]:
                                    s["image_url"] = n
                                    changed = True
                            if s.get("image_url_mobile"):
                                n = _opt(s["image_url_mobile"], 1080, 1080, 82)
                                if n != s["image_url_mobile"]:
                                    s["image_url_mobile"] = n
                                    changed = True
                    for k in ("image_url", "image_url_mobile", "bg_image", "image", "src", "banner_url"):
                        if props.get(k):
                            n = _opt(props[k], 1920, 1200, 82)
                            if n != props[k]:
                                props[k] = n
                                changed = True
                    if "columns" in props and isinstance(props["columns"], list):
                        for col in props["columns"]:
                            if col.get("image_url"):
                                n = _opt(col["image_url"], 800, 800, 82)
                                if n != col["image_url"]:
                                    col["image_url"] = n
                                    changed = True
                if changed:
                    await app.db.page_layouts.update_one({"_id": lay["_id"]}, {"$set": {"blocks": blocks, "updated_at": now_iso()}})

            # 2. Otimizar settings (hero_slides, hero_image_url, referral_box_image_url, etc.)
            async for st in app.db.settings.find({}):
                st_changed = False
                st_update = {}
                for k in ("hero_image_url", "referral_box_image_url", "footer_logo_url"):
                    if st.get(k):
                        n = _opt(st[k], 1920, 1200, 82)
                        if n != st[k]:
                            st_update[k] = n
                            st_changed = True
                if "hero_slides" in st and isinstance(st["hero_slides"], list):
                    new_slides = []
                    slides_changed = False
                    for s in st["hero_slides"]:
                        if isinstance(s, dict):
                            s_copy = dict(s)
                            if s_copy.get("image_url"):
                                n = _opt(s_copy["image_url"], 1920, 1200, 82)
                                if n != s_copy["image_url"]:
                                    s_copy["image_url"] = n
                                    slides_changed = True
                            new_slides.append(s_copy)
                        else:
                            new_slides.append(s)
                    if slides_changed:
                        st_update["hero_slides"] = new_slides
                        st_changed = True
                if st_changed:
                    await app.db.settings.update_one({"_id": st["_id"]}, {"$set": st_update})

            await app.db.migrations.insert_one({
                "_id": "optimize_stored_images_webp_v1",
                "ran_at": now_iso(),
                "converted": converted,
                "saved_kb": round((total_before - total_after) / 1024, 1)
            })
            logger.info(f"[migration] optimize_stored_images_webp_v1: {converted} imagens otimizadas p/ WebP, economia de {round((total_before - total_after) / 1024, 1)} KB")
        except Exception as e:
            logger.warning(f"Migracao optimize_stored_images_webp_v1 falhou (nao critico): {e}")

    # Iter 70: Sincroniza category e subcategory legados com os nomes reais a partir de categories e subcategories
    cat_sync_migration = await app.db.migrations.find_one({"_id": "sync_product_category_names_v1"})
    if not cat_sync_migration:
        try:
            all_cats = await app.db.categories.find({}, {"_id": 0, "category_id": 1, "name": 1}).to_list(500)
            all_subs = await db.subcategories.find({}, {"_id": 0, "subcategory_id": 1, "name": 1}).to_list(500) if hasattr(db, 'subcategories') else await app.db.subcategories.find({}, {"_id": 0, "subcategory_id": 1, "name": 1}).to_list(500)
            cat_map = {c["category_id"]: c["name"] for c in all_cats if c.get("category_id") and c.get("name")}
            sub_map = {s["subcategory_id"]: s["name"] for s in all_subs if s.get("subcategory_id") and s.get("name")}

            sync_count = 0
            async for prod in app.db.products.find({}):
                upd = {}
                p_cats = prod.get("categories") or []
                p_subs = prod.get("subcategories") or []
                if p_cats and isinstance(p_cats, list) and len(p_cats) > 0:
                    primary_cat = cat_map.get(p_cats[0]) or p_cats[0]
                    if primary_cat and prod.get("category") != primary_cat and not primary_cat.startswith("cat_"):
                        upd["category"] = primary_cat
                if p_subs and isinstance(p_subs, list) and len(p_subs) > 0:
                    primary_sub = sub_map.get(p_subs[0]) or p_subs[0]
                    if primary_sub and prod.get("subcategory") != primary_sub and not primary_sub.startswith("subcat_"):
                        upd["subcategory"] = primary_sub
                if upd:
                    await app.db.products.update_one({"_id": prod["_id"]}, {"$set": upd})
                    sync_count += 1

            await app.db.migrations.insert_one({"_id": "sync_product_category_names_v1", "ran_at": now_iso(), "synced_products": sync_count})
            logger.info(f"[migration] sync_product_category_names_v1 aplicado em {sync_count} produtos")
        except Exception as e:
            logger.warning(f"sync_product_category_names_v1 falhou (nao critico): {e}")

    yield
    app.mongodb_client.close()

app = FastAPI(title="OxxPharma E-commerce API", lifespan=lifespan)
# CORS: allow_origins=["*"] eh incompativel com allow_credentials=True (regra do navegador).
# Solucao: allow_origin_regex=".*" -> o middleware reflete o Origin do request na resposta.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=".*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Iter 43: middleware de deteccao de tenant (lê Host header e expõe em request.state.tenant)
@app.middleware("http")
async def detect_tenant_middleware(request: Request, call_next):
    try:
        request.state.tenant = tenant_service.get_tenant_from_request(request)
    except Exception:
        request.state.tenant = tenant_service.DEFAULT_TENANT
    response = await call_next(request)
    # Expoe o tenant resolvido na resposta (debug / frontend)
    try:
        response.headers["X-Tenant-Resolved"] = request.state.tenant
    except Exception:
        pass
    return response


# ==================== TRATAMENTO GLOBAL DE EXCEÇÕES & LOGS ====================

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    err_tb = traceback.format_exc()
    logger.error(f"UNHANDLED EXCEPTION on {request.method} {request.url.path}: {exc}\n{err_tb}")
    try:
        db = getattr(request.app, "db", None)
        if db is not None:
            await db.system_errors.insert_one({
                "error_id": gen_id("err_"),
                "method": request.method,
                "path": str(request.url.path),
                "error": str(exc),
                "error_type": type(exc).__name__,
                "traceback": err_tb,
                "created_at": now_iso(),
            })
    except Exception as db_err:
        logger.error(f"Falha ao registrar erro no db.system_errors: {db_err}")
    
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"Erro interno ({type(exc).__name__}): {str(exc) or 'Consulte os logs do sistema'}",
            "error_type": type(exc).__name__,
        }
    )


# ==================== CONVENIO (Iter 66) ====================
# Registra o router de Convenio (Empresa Credenciada) com deps injetadas
convenio_routes.register_convenio_routes(app, {
    "require_admin": require_admin,
    "get_current_user": get_current_user,
})

# ==================== BONUS DE GARANTIA (Iter 66.3) ====================
warranty_bonus_routes.register_warranty_bonus_routes(app, {
    "get_current_user": get_current_user,
})

# ==================== 2FA por email (Iter 66.4) ====================
twofa_routes.register_2fa_routes(app, {
    "create_token": create_token,
})

# ==================== OPERY (Iter 67 - ERP Loja Fisica) ====================
opery_routes.register_opery_routes(app, {
    "require_admin": require_admin,
    "get_current_user": get_current_user,
    "is_admin_level": _is_admin_level,
})


# ==================== TENANTS - PUBLIC + ADMIN ====================

@app.get("/api/tenant/current")
async def get_current_tenant(request: Request):
    """Frontend usa pra saber qual tenant esta ativo (e renderizar tema)."""
    tid = tenant_service.get_tenant(request)
    doc = tenant_service.get_tenant_doc(tid)
    return {
        "tenant_id": tid,
        "name": doc.get("name") or "OxxPharma",
        "short_name": doc.get("short_name"),
        "theme": doc.get("theme") or {},
        "benefits_program_label": doc.get("benefits_program_label") or "Programa de Benefícios",
        "brands_unified": tenant_service.is_brands_unified(),
    }


@app.get("/api/admin/tenants")
async def admin_list_tenants(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    docs = await db.tenants.find({}, {"_id": 0}).sort("is_primary", -1).to_list(20)
    cfg = await db.settings.find_one({"_id": "brands_unified"})
    return {"items": docs, "brands_unified": bool(cfg and cfg.get("enabled"))}


@app.put("/api/admin/tenants/{tenant_id}")
async def admin_update_tenant(request: Request, tenant_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json() or {}
    allowed = ("name", "short_name", "hostnames", "active", "theme", "email", "benefits_program_label")
    payload = {k: v for k, v in body.items() if k in allowed}
    payload["updated_at"] = now_iso()
    await db.tenants.update_one({"tenant_id": tenant_id}, {"$set": payload})
    await tenant_service.reload_cache(db)
    doc = await db.tenants.find_one({"tenant_id": tenant_id}, {"_id": 0})
    return doc


@app.put("/api/admin/brands-unified")
async def admin_set_brands_unified(request: Request, user: dict = Depends(require_admin())):
    """Liga/desliga a fusao das marcas. Quando true, todo trafego eh forcado para
    o tenant primario (oxxpharma) — pharmakon.com.br vira oxxpharma."""
    db = request.app.db
    body = await request.json() or {}
    enabled = bool(body.get("enabled"))
    await db.settings.update_one(
        {"_id": "brands_unified"},
        {"$set": {"enabled": enabled, "updated_at": now_iso()}},
        upsert=True,
    )
    await tenant_service.reload_cache(db)
    return {"enabled": enabled}


# ==================== PAGE BUILDER (Iter 43.5) ====================
# Layouts publicaveis por tenant. Coleção `page_layouts`:
# { layout_id, tenant_id, slug, blocks: [{id, type, props}], published, updated_at }
# Tipos de bloco suportados: hero, hero_carousel, section_title, product_grid,
# category_grid, text, image, cta_banner, divider, html.

VALID_BLOCK_TYPES = {"hero", "hero_carousel", "section_title", "product_grid",
                     "category_grid", "text", "image", "cta_banner", "divider", "html",
                     "spacer", "trust_bar", "benefits", "rich_text", "custom_text", "subcategory_grid", "subcategories",
                     "column_cards", "columns"}


def _default_home_blocks() -> list:
    return [
        {"id": gen_id("blk_"), "type": "hero", "props": {
            "title": "Saúde e bem-estar na sua porta.",
            "subtitle": "Os melhores suplementos e dermocosméticos com entrega rápida.",
            "cta_label": "Ver produtos", "cta_link": "/loja",
            "image_url": "", "tagline": "Frete grátis acima de R$ 199",
        }},
        {"id": gen_id("blk_"), "type": "section_title", "props": {
            "title": "Em destaque",
            "subtitle": "Selecionados pelos nossos especialistas",
        }},
        {"id": gen_id("blk_"), "type": "product_grid", "props": {
            "source": "featured", "limit": 8, "columns": 4,
        }},
        {"id": gen_id("blk_"), "type": "section_title", "props": {
            "title": "Categorias", "subtitle": "Encontre o que você precisa",
        }},
        {"id": gen_id("blk_"), "type": "category_grid", "props": {"limit": 6}},
    ]


@app.get("/api/pages/{slug}")
async def public_get_page(request: Request, slug: str):
    """Retorna o layout publicado da pagina para o tenant resolvido por Host/X-Tenant.
    Se nao houver layout salvo, cria default minimo (apenas para slug='home').
    Se nao for home e nao tiver blocos em page_layouts, busca nas paginas institucionais (cms_pages)."""
    db = request.app.db
    tid = tenant_service.get_tenant(request)
    user = await get_optional_user(request)
    is_admin = bool(user and user.get("role") == "admin")

    # 1. Se for slug 'home', prioridade para page_layouts
    if slug == "home":
        doc = await db.page_layouts.find_one({"tenant_id": tid, "slug": slug, "published": True}, {"_id": 0})
        if not doc:
            return {"tenant_id": tid, "slug": slug, "blocks": _default_home_blocks(), "is_default": True}
        return doc

    # 2. Se for layout com blocos customizados
    doc = await db.page_layouts.find_one({"tenant_id": tid, "slug": slug, "published": True}, {"_id": 0})
    if doc and doc.get("blocks"):
        return doc

    # 3. Busca nas páginas CMS informativas (Sobre, Termos, Políticas, etc.)
    # Admins podem visualizar mesmo se ainda estiver em rascunho para pré-visualização
    cms_query = {"slug": slug} if is_admin else {"slug": slug, "published": True}
    cms = await db.cms_pages.find_one(cms_query, {"_id": 0, "components_json": 0})
    if cms:
        return cms

    if doc:
        return doc
    raise HTTPException(status_code=404, detail="Pagina nao encontrada")


@app.get("/api/admin/pages/{slug}")
async def admin_get_page(request: Request, slug: str, tenant: Optional[str] = None, user: dict = Depends(require_admin())):
    db = request.app.db
    # 1. Se for identificador de CMS (começa com 'page_') ou existir em cms_pages:
    if slug.startswith("page_"):
        cms = await db.cms_pages.find_one({"page_id": slug}, {"_id": 0})
        if cms:
            return cms
        raise HTTPException(status_code=404, detail="Pagina nao encontrada")

    if slug != "home":
        cms = await db.cms_pages.find_one({"slug": slug}, {"_id": 0})
        if cms:
            return cms

    # 2. Caso contrário, busca em page_layouts (PageBuilder)
    tid = (tenant or request.headers.get("x-tenant") or tenant_service.DEFAULT_TENANT).strip().lower()
    doc = await db.page_layouts.find_one({"tenant_id": tid, "slug": slug}, {"_id": 0})
    if not doc:
        doc = {
            "layout_id": gen_id("lay_"),
            "tenant_id": tid,
            "slug": slug,
            "blocks": _default_home_blocks() if slug == "home" else [],
            "published": False,
            "updated_at": now_iso(),
        }
    return doc


@app.put("/api/admin/pages/{slug}")
async def admin_save_page(request: Request, slug: str, tenant: Optional[str] = None, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json() or {}

    # 1. Se for CMS (começa com 'page_' ou tem campos típicos de CMS: html, components_json, title)
    if slug.startswith("page_") or "html" in body or "components_json" in body:
        target = await db.cms_pages.find_one({"page_id": slug})
        if not target and not slug.startswith("page_"):
            target = await db.cms_pages.find_one({"slug": slug})
        if target:
            page_id = target["page_id"]
            update = {k: v for k, v in body.items() if k in {"title", "html", "css", "components_json", "published", "meta_description"}}
            if body.get("slug"):
                new_slug = body["slug"].strip().lower().replace(" ", "-")
                if new_slug != target.get("slug"):
                    if await db.cms_pages.find_one({"slug": new_slug, "page_id": {"$ne": page_id}}):
                        raise HTTPException(status_code=400, detail="slug ja existe")
                    update["slug"] = new_slug
            update["updated_at"] = now_iso()
            await db.cms_pages.update_one({"page_id": page_id}, {"$set": update})
            return await db.cms_pages.find_one({"page_id": page_id}, {"_id": 0})
        elif slug.startswith("page_"):
            raise HTTPException(status_code=404, detail="Pagina nao encontrada")

    # 2. PageBuilder (page_layouts)
    tid = (tenant or request.headers.get("x-tenant") or tenant_service.DEFAULT_TENANT).strip().lower()
    blocks = body.get("blocks") or []
    # Sanitiza blocos
    clean_blocks = []
    for b in blocks:
        btype = b.get("type")
        if btype not in VALID_BLOCK_TYPES:
            continue
        clean_blocks.append({
            "id": b.get("id") or gen_id("blk_"),
            "type": btype,
            "props": b.get("props") or {},
        })
    payload = {
        "tenant_id": tid,
        "slug": slug,
        "blocks": clean_blocks,
        "published": bool(body.get("published")),
        "updated_at": now_iso(),
    }
    existing = await db.page_layouts.find_one({"tenant_id": tid, "slug": slug})
    if existing:
        await db.page_layouts.update_one({"tenant_id": tid, "slug": slug}, {"$set": payload})
    else:
        payload["layout_id"] = gen_id("lay_")
        payload["created_at"] = now_iso()
        await db.page_layouts.insert_one(payload)
    return await db.page_layouts.find_one({"tenant_id": tid, "slug": slug}, {"_id": 0})


@app.get("/api/pages/_resolve/product-list")
async def public_resolve_product_list(request: Request, source: str = "featured",
                                      category: Optional[str] = None, limit: int = 8,
                                      product_ids: Optional[str] = None):
    """Resolve uma lista de produtos para o block product_grid baseado em filtros.
    source: featured | discount | newest | category | manual."""
    db = request.app.db
    _tenant = tenant_service.get_tenant(request)
    user = await get_optional_user(request)
    limit = max(1, min(int(limit or 8), 24))
    q = {"active": True}
    if source == "category" and category:
        q["category"] = category
    elif source == "featured":
        q["featured"] = True
    elif source == "discount":
        q["discount_price"] = {"$ne": None, "$gt": 0}
    elif source == "manual" and product_ids:
        ids = [p.strip() for p in product_ids.split(",") if p.strip()]
        q["product_id"] = {"$in": ids}
    sort_field = "created_at" if source == "newest" else None
    cursor = db.products.find(q, {"_id": 0})
    if sort_field:
        cursor = cursor.sort(sort_field, -1)
    prods = await cursor.limit(limit).to_list(limit)
    prods = [store_extras.apply_pricing_to_product(p, user, tenant=_tenant) for p in prods]
    return {"products": prods}

# ==================== AUTH ====================

@app.post("/api/auth/register")
async def register(request: Request, response: Response, data: AuthRegister):
    db = request.app.db
    if await db.users.find_one({"email": data.email.lower()}):
        raise HTTPException(status_code=400, detail="Email ja cadastrado")

    # Processar sponsor_code (indicacao) se fornecido
    sponsor_id = None
    sponsor_code_norm = None
    if data.sponsor_code:
        code = data.sponsor_code.strip().upper()
        sponsor = await db.users.find_one({"referral_code": code}, {"_id": 0})
        if sponsor:
            sponsor_id = sponsor["user_id"]
            sponsor_code_norm = code

    # referral_code so eh gerado quando usuario adere ao programa (nao mais no cadastro)
    user = {
        "user_id": gen_id("user_"), "email": data.email.lower(),
        "password_hash": hash_pw(data.password), "name": data.name,
        "phone": data.phone, "cpf": data.cpf, "cpf_digits": _clean_cpf(data.cpf),
        "role": "customer", "access_level": 99,
        "status": "active", "addresses": [],
        "referral_code": None,
        "referral_program_active": False,
        "referral_enrollment": None,
        "referral_enrolled_at": None,
        "sponsor_id": sponsor_id, "sponsor_code": sponsor_code_norm,
        "network_type": NETWORK_CUSTOMER,
        "network_sponsor_id": None,
        "external_id": None,
        # Iter 43: home_tenant = marca onde o user se cadastrou (para futura
        # logica de redirect cross-domain apos login).
        "home_tenant": tenant_service.get_tenant(request),
        "created_at": now_iso(),
    }
    await db.users.insert_one(user)
    # Iter 48: aplica automaticamente vouchers IGVD pendentes para este e-mail/CPF
    try:
        order_ids = await igvd_service.apply_pending_for_user(db, user["user_id"], user["email"], user.get("cpf_digits"))
        for oid in order_ids:
            await _post_igvd_order_created(db, oid)
    except Exception as e:
        logger.warning(f"Falha aplicando voucher IGVD pendente no register: {e}")
    # Iter 66.3: claim bonus de garantia pelo CPF
    try:
        await warranty_bonus_routes.claim_bonuses_for_user(db, user)
    except Exception as e:
        logger.warning(f"warranty_bonus claim no register falhou: {e}")
    token = create_token(user["user_id"], user["email"], "customer")
    set_cookie(response, token)
    u = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "password_hash": 0})
    # Email de boas-vindas (async, nao bloqueia)
    app_url = get_app_url()
    asyncio.create_task(email_service.trigger(db, "welcome", u["email"], {
        "user": u,
        "referral_link": f"{app_url}/?ref={u.get('referral_code','')}",
    }))
    # Se tem sponsor customer, checa se virou candidato a Propagandista
    if sponsor_id:
        sponsor = await db.users.find_one({"user_id": sponsor_id}, {"_id": 0, "password_hash": 0})
        if sponsor and sponsor.get("network_type") == NETWORK_CUSTOMER:
            settings = await get_settings(db)
            threshold = int(settings.get("propaganda_threshold_referrals") or 5)
            period_days = int(settings.get("propaganda_threshold_period_days") or 30)
            since = (datetime.now(timezone.utc) - timedelta(days=period_days)).isoformat()
            count = await db.users.count_documents({"sponsor_id": sponsor_id, "created_at": {"$gte": since}})
            # Notificar apenas no momento em que CRUZA o threshold (evita spam)
            if count == threshold:
                admins = await admin_recipients(db)
                if admins:
                    url = f"{app_url}/backoffice/candidatos"
                    asyncio.create_task(email_service.trigger(db, "admin_new_candidate", admins, {
                        "candidate": {**sponsor, "referrals_in_period": count},
                        "period_days": period_days,
                        "admin_link": url,
                    }))
    return {"token": token, "user": u}

@app.post("/api/auth/login")
async def login(request: Request, response: Response, data: AuthLogin):
    db = request.app.db
    user = await db.users.find_one({"email": data.email.lower()}, {"_id": 0})
    if not user or not verify_pw(data.password, user.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Credenciais invalidas")
    if user.get("status") in ("cancelled", "inactive", "deleted"):
        raise HTTPException(status_code=401, detail="Conta desativada")
    role = user.get("role", "customer")
    if user.get("access_level", 99) <= 1 and role not in ADMIN_ROLES:
        role = "super_admin"
    # Iter 66.4: 2FA obrigatorio para roles sensiveis (company_admin, propagandista) - TEMPORARIAMENTE DESABILITADO
    # if role in twofa_routes.TWO_FA_ROLES:
    #     trusted = request.headers.get("x-trusted-device") or request.cookies.get("trusted_device")
    #     if not twofa_routes.verify_trusted_token(trusted, user["user_id"]):
    #         user.pop("password_hash", None)
    #         challenge = await twofa_routes.start_challenge(db, user)
    #         return {"requires_2fa": True, **challenge, "role": role}
    token = create_token(user["user_id"], user["email"], role)
    set_cookie(response, token)
    user.pop("password_hash", None)
    return {"token": token, "user": user}

@app.get("/api/auth/me")
async def get_me(user: dict = Depends(get_current_user)):
    u = dict(user)
    u.pop("password_hash", None)
    return u

@app.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token", path="/")
    return {"message": "Deslogado"}

# ==================== USER PROFILE & ADDRESSES ====================

def is_valid_cpf(cpf: str) -> bool:
    if not cpf:
        return False
    digits = [int(ch) for ch in str(cpf) if ch.isdigit()]
    if len(digits) != 11:
        return False
    if len(set(digits)) == 1:
        return False
    
    s1 = sum(d * w for d, w in zip(digits[:9], range(10, 1, -1)))
    r1 = (s1 * 10) % 11
    if r1 in (10, 11):
        r1 = 0
    if r1 != digits[9]:
        return False

    s2 = sum(d * w for d, w in zip(digits[:10], range(11, 1, -1)))
    r2 = (s2 * 10) % 11
    if r2 in (10, 11):
        r2 = 0
    if r2 != digits[10]:
        return False

    return True


@app.put("/api/users/me")
async def update_profile(request: Request, user: dict = Depends(get_current_user)):
    db = request.app.db
    body = await request.json()
    update = {}
    for field in ["name", "phone", "cpf", "pix_key", "pix_key_type"]:
        if field in body:
            update[field] = body[field]
    if "cpf" in update:
        cpf_raw = update["cpf"] or ""
        cpf_digits = re.sub(r"\D", "", cpf_raw)
        if cpf_digits:
            if not is_valid_cpf(cpf_digits):
                raise HTTPException(status_code=400, detail="CPF inválido. Por favor, verifique os dígitos informados.")
            update["cpf_digits"] = cpf_digits
        else:
            update["cpf_digits"] = ""

    # Alteração opcional de senha
    current_password = body.get("current_password")
    new_password = body.get("new_password") or body.get("password")

    if new_password:
        if len(new_password) < 6:
            raise HTTPException(status_code=400, detail="A nova senha deve ter no mínimo 6 caracteres")

        u_doc = await db.users.find_one({"user_id": user["user_id"]})
        stored_hash = u_doc.get("password_hash") if u_doc else None

        # Se o usuário já possui senha salva, valida a senha atual informada
        if stored_hash:
            if not current_password:
                raise HTTPException(status_code=400, detail="Informe a senha atual para alterar a senha")
            if not verify_pw(current_password, stored_hash):
                raise HTTPException(status_code=400, detail="Senha atual incorreta")

        update["password_hash"] = hash_pw(new_password)
        update["must_set_password"] = False
        update["password_changed_at"] = now_iso()

    if update:
        await db.users.update_one({"user_id": user["user_id"]}, {"$set": update})
    u = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "password_hash": 0})
    # Iter 66.3: se CPF foi atualizado, tenta claimar bonus de garantia pendentes
    if "cpf" in update and update.get("cpf_digits"):
        try:
            await warranty_bonus_routes.claim_bonuses_for_user(db, u)
        except Exception as e:
            logger.warning(f"warranty_bonus claim falhou: {e}")
    return u


@app.post("/api/users/me/change-password")
async def change_my_password(request: Request, user: dict = Depends(get_current_user)):
    db = request.app.db
    body = await request.json() or {}
    current_password = body.get("current_password")
    new_password = body.get("new_password") or body.get("password")

    if not new_password or len(new_password) < 6:
        raise HTTPException(status_code=400, detail="A nova senha deve ter no mínimo 6 caracteres")

    u_doc = await db.users.find_one({"user_id": user["user_id"]})
    stored_hash = u_doc.get("password_hash") if u_doc else None

    if stored_hash:
        if not current_password:
            raise HTTPException(status_code=400, detail="Informe sua senha atual")
        if not verify_pw(current_password, stored_hash):
            raise HTTPException(status_code=400, detail="Senha atual incorreta")

    await db.users.update_one(
        {"user_id": user["user_id"]},
        {"$set": {
            "password_hash": hash_pw(new_password),
            "must_set_password": False,
            "password_changed_at": now_iso()
        }}
    )
    return {"ok": True, "message": "Senha alterada com sucesso"}

@app.get("/api/users/me/addresses")
async def list_addresses(user: dict = Depends(get_current_user)):
    return {"addresses": user.get("addresses", [])}

@app.post("/api/users/me/addresses")
async def add_address(request: Request, data: AddressCreate, user: dict = Depends(get_current_user)):
    db = request.app.db
    addr = data.model_dump()
    addr["address_id"] = gen_id("addr_")
    addrs = user.get("addresses", [])
    if data.is_default:
        for a in addrs:
            a["is_default"] = False
    addrs.append(addr)
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"addresses": addrs}})
    return {"addresses": addrs}

@app.put("/api/users/me/addresses/{address_id}")
async def update_address(request: Request, address_id: str, data: AddressCreate, user: dict = Depends(get_current_user)):
    db = request.app.db
    addrs = user.get("addresses", [])
    found = False
    for i, a in enumerate(addrs):
        if a.get("address_id") == address_id:
            new_addr = data.model_dump()
            new_addr["address_id"] = address_id
            if data.is_default:
                for x in addrs:
                    x["is_default"] = False
            addrs[i] = new_addr
            found = True
            break
    if not found:
        raise HTTPException(status_code=404, detail="Endereco nao encontrado")
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"addresses": addrs}})
    return {"addresses": addrs}

@app.delete("/api/users/me/addresses/{address_id}")
async def delete_address(request: Request, address_id: str, user: dict = Depends(get_current_user)):
    db = request.app.db
    addrs = [a for a in user.get("addresses", []) if a.get("address_id") != address_id]
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"addresses": addrs}})
    return {"addresses": addrs}

# ==================== CATEGORIES ====================

def _slugify(text: str) -> str:
    """Iter 62: normaliza string para slug url-friendly."""
    import unicodedata as _u
    s = (text or "").strip().lower()
    s = _u.normalize("NFD", s)
    s = "".join(c for c in s if _u.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "categoria"


async def _ensure_unique_slug(db, collection: str, base_slug: str, exclude_id_field: Optional[str] = None, exclude_id: Optional[str] = None) -> str:
    """Retorna slug unico na colecao (categorias/subcategorias)."""
    coll = getattr(db, collection)
    candidate = base_slug
    i = 1
    while True:
        q = {"slug": candidate}
        if exclude_id_field and exclude_id:
            q[exclude_id_field] = {"$ne": exclude_id}
        exists = await coll.find_one(q)
        if not exists:
            return candidate
        i += 1
        candidate = f"{base_slug}-{i}"


@app.get("/api/categories")
async def list_categories(request: Request):
    db = request.app.db
    cats = await db.categories.find({"active": True}, {"_id": 0}).sort("order", 1).to_list(100)
    return {"categories": cats}


@app.get("/api/categories/by-slug/{slug}")
async def get_category_by_slug(request: Request, slug: str):
    """Iter 62 (SEO): pagina publica de categoria — retorna categoria + produtos
    (compat com produtos legado sem `categories[]`) + subcategorias vinculadas."""
    db = request.app.db
    cat = await db.categories.find_one({"slug": slug, "active": True}, {"_id": 0})
    if not cat:
        raise HTTPException(status_code=404, detail="Categoria nao encontrada")
    subs = await db.subcategories.find({"active": True, "category_ids": cat["category_id"]}, {"_id": 0}).sort("order", 1).to_list(200)
    products = await db.products.find(
        {"active": True, "$or": [{"categories": cat["category_id"]}, {"category": {"$regex": f"^{re.escape(cat['name'])}$", "$options": "i"}}]},
        {"_id": 0},
    ).sort("created_at", -1).limit(200).to_list(200)
    user = await get_optional_user(request)
    _tenant = tenant_service.get_tenant(request)
    products = [store_extras.apply_pricing_to_product(p, user, tenant=_tenant) for p in products]
    return {"category": cat, "subcategories": subs, "products": products}


@app.get("/api/subcategories/by-slug/{slug}")
async def get_subcategory_by_slug(request: Request, slug: str):
    """Iter 62 (SEO): pagina publica de subcategoria."""
    db = request.app.db
    sc = await db.subcategories.find_one({"slug": slug, "active": True}, {"_id": 0})
    if not sc:
        raise HTTPException(status_code=404, detail="Subcategoria nao encontrada")
    parents = []
    if sc.get("category_ids"):
        parents = await db.categories.find({"category_id": {"$in": sc["category_ids"]}, "active": True}, {"_id": 0}).to_list(50)
    products = await db.products.find(
        {"active": True, "$or": [{"subcategories": sc["subcategory_id"]}, {"subcategory": sc["subcategory_id"]}]},
        {"_id": 0},
    ).sort("created_at", -1).limit(200).to_list(200)
    user = await get_optional_user(request)
    _tenant = tenant_service.get_tenant(request)
    products = [store_extras.apply_pricing_to_product(p, user, tenant=_tenant) for p in products]
    return {"subcategory": sc, "parents": parents, "products": products}


@app.get("/api/sitemap.xml", include_in_schema=False)
async def public_sitemap_xml(request: Request):
    """Iter 62 (SEO): sitemap.xml publico com categorias, subcategorias e produtos.
    Google/Bing usam esse arquivo para descobrir todas as URLs indexaveis."""
    db = request.app.db
    origin = str(request.base_url).rstrip("/")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/0.9">']

    def _url(loc, lastmod=None, changefreq=None, priority=None):
        parts = [f"<loc>{loc}</loc>"]
        if lastmod: parts.append(f"<lastmod>{lastmod}</lastmod>")
        if changefreq: parts.append(f"<changefreq>{changefreq}</changefreq>")
        if priority: parts.append(f"<priority>{priority}</priority>")
        return f"<url>{''.join(parts)}</url>"

    lines.append(_url(f"{origin}/", changefreq="daily", priority="1.0"))
    lines.append(_url(f"{origin}/produtos", changefreq="daily", priority="0.9"))
    async for c in db.categories.find({"active": True, "slug": {"$ne": None}}, {"_id": 0, "slug": 1, "updated_at": 1}):
        if c.get("slug"):
            lines.append(_url(f"{origin}/categoria/{c['slug']}", lastmod=c.get("updated_at"), changefreq="weekly", priority="0.8"))
    async for sc in db.subcategories.find({"active": True, "slug": {"$ne": None}}, {"_id": 0, "slug": 1, "updated_at": 1}):
        if sc.get("slug"):
            lines.append(_url(f"{origin}/subcategoria/{sc['slug']}", lastmod=sc.get("updated_at"), changefreq="weekly", priority="0.7"))
    async for p in db.products.find({"active": True}, {"_id": 0, "product_id": 1, "slug": 1, "updated_at": 1}).limit(5000):
        prod_path = p.get("slug") or p["product_id"]
        lines.append(_url(f"{origin}/produto/{prod_path}", lastmod=p.get("updated_at"), changefreq="weekly", priority="0.6"))
    # Blog & Artigos publicados (SEO Google)
    lines.append(_url(f"{origin}/blog", changefreq="daily", priority="0.9"))
    async for bc in db.blog_categories.find({"slug": {"$ne": None}}, {"_id": 0, "slug": 1, "updated_at": 1}):
        if bc.get("slug"):
            lines.append(_url(f"{origin}/blog/categoria/{bc['slug']}", lastmod=bc.get("updated_at"), changefreq="weekly", priority="0.7"))
    async for bp in db.blog_posts.find({"status": "published", "noindex": {"$ne": True}, "slug": {"$ne": None}}, {"_id": 0, "slug": 1, "updated_at": 1, "published_at": 1}).limit(5000):
        if bp.get("slug"):
            lines.append(_url(f"{origin}/blog/{bp['slug']}", lastmod=bp.get("updated_at") or bp.get("published_at"), changefreq="weekly", priority="0.8"))
    lines.append("</urlset>")
    return Response(content="\n".join(lines), media_type="application/xml")


@app.get("/api/robots.txt", include_in_schema=False)
async def public_robots_txt(request: Request):
    """Iter 62 (SEO): robots.txt aponta pro sitemap e libera indexacao."""
    origin = str(request.base_url).rstrip("/")
    txt = f"""User-agent: *
Allow: /
Disallow: /backoffice
Disallow: /login
Disallow: /checkout
Disallow: /minha-conta

Sitemap: {origin}/sitemap.xml
"""
    return Response(content=txt, media_type="text/plain")


@app.get("/api/admin/categories")
async def admin_list_categories(request: Request, user: dict = Depends(require_admin())):
    """Lista admin: retorna TODAS as categorias (ativas + inativas)."""
    db = request.app.db
    cats = await db.categories.find({}, {"_id": 0}).sort("order", 1).to_list(500)
    return {"categories": cats}


@app.post("/api/admin/categories")
async def create_category(request: Request, data: CategoryCreate, user: dict = Depends(require_admin())):
    db = request.app.db
    payload = data.model_dump()
    base = _slugify(payload.get("slug") or payload["name"])
    payload["slug"] = await _ensure_unique_slug(db, "categories", base)
    cat = {"category_id": gen_id("cat_"), **payload, "created_at": now_iso()}
    await db.categories.insert_one(cat)
    return await db.categories.find_one({"category_id": cat["category_id"]}, {"_id": 0})


@app.put("/api/admin/categories/{category_id}")
async def update_category(request: Request, category_id: str, data: CategoryCreate, user: dict = Depends(require_admin())):
    db = request.app.db
    update = data.model_dump()
    base = _slugify(update.get("slug") or update["name"])
    update["slug"] = await _ensure_unique_slug(db, "categories", base, exclude_id_field="category_id", exclude_id=category_id)
    update["updated_at"] = now_iso()
    r = await db.categories.update_one({"category_id": category_id}, {"$set": update})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Categoria nao encontrada")
    return await db.categories.find_one({"category_id": category_id}, {"_id": 0})

@app.delete("/api/admin/categories/{category_id}")
async def delete_category(request: Request, category_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    r = await db.categories.delete_one({"category_id": category_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Categoria nao encontrada")
    return {"message": "Categoria removida"}


# ==================== SUBCATEGORIES (Iter 61) ====================

class SubcategoryCreate(BaseModel):
    name: str
    description: Optional[str] = None
    category_ids: List[str] = []  # muitos-para-muitos com categorias
    icon: Optional[str] = None
    icon_svg: Optional[str] = None
    order: int = 0
    active: bool = True
    # SEO (Search Engine Optimization)
    slug: Optional[str] = None
    seo_title: Optional[str] = None
    seo_description: Optional[str] = None
    seo_keywords: Optional[str] = None
    canonical_url: Optional[str] = None


@app.get("/api/subcategories")
async def list_subcategories(request: Request, category_id: Optional[str] = None):
    """Lista publica: opcional filtra por category_id vinculado."""
    db = request.app.db
    q = {"active": True}
    if category_id:
        q["category_ids"] = category_id
    subs = await db.subcategories.find(q, {"_id": 0}).sort("order", 1).to_list(500)
    return {"subcategories": subs}


@app.get("/api/admin/subcategories")
async def admin_list_subcategories(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    subs = await db.subcategories.find({}, {"_id": 0}).sort("order", 1).to_list(500)
    return {"subcategories": subs}


@app.post("/api/admin/subcategories")
async def admin_create_subcategory(request: Request, data: SubcategoryCreate, user: dict = Depends(require_admin())):
    db = request.app.db
    payload = data.model_dump()
    base = _slugify(payload.get("slug") or payload["name"])
    payload["slug"] = await _ensure_unique_slug(db, "subcategories", base)
    doc = {"subcategory_id": gen_id("subcat_"), **payload, "created_at": now_iso()}
    await db.subcategories.insert_one(doc)
    return await db.subcategories.find_one({"subcategory_id": doc["subcategory_id"]}, {"_id": 0})


@app.put("/api/admin/subcategories/{subcategory_id}")
async def admin_update_subcategory(request: Request, subcategory_id: str, data: SubcategoryCreate, user: dict = Depends(require_admin())):
    db = request.app.db
    upd = data.model_dump()
    base = _slugify(upd.get("slug") or upd["name"])
    upd["slug"] = await _ensure_unique_slug(db, "subcategories", base, exclude_id_field="subcategory_id", exclude_id=subcategory_id)
    upd["updated_at"] = now_iso()
    r = await db.subcategories.update_one({"subcategory_id": subcategory_id}, {"$set": upd})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Subcategoria nao encontrada")
    return await db.subcategories.find_one({"subcategory_id": subcategory_id}, {"_id": 0})


@app.delete("/api/admin/subcategories/{subcategory_id}")
async def admin_delete_subcategory(request: Request, subcategory_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    r = await db.subcategories.delete_one({"subcategory_id": subcategory_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Subcategoria nao encontrada")
    return {"message": "Subcategoria removida"}


# ==================== PRODUCT FIELD TEMPLATES (Iter 61) ====================

class ProductFieldTemplate(BaseModel):
    name: str
    fields: List[Dict] = []  # [{title, text}]


@app.get("/api/admin/product-field-templates")
async def admin_list_field_templates(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    items = await db.product_field_templates.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return {"templates": items}


@app.post("/api/admin/product-field-templates")
async def admin_create_field_template(request: Request, data: ProductFieldTemplate, user: dict = Depends(require_admin())):
    db = request.app.db
    doc = {"template_id": gen_id("tpl_"), "name": data.name, "fields": data.fields or [], "created_at": now_iso()}
    await db.product_field_templates.insert_one(doc)
    return await db.product_field_templates.find_one({"template_id": doc["template_id"]}, {"_id": 0})


@app.delete("/api/admin/product-field-templates/{template_id}")
async def admin_delete_field_template(request: Request, template_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    r = await db.product_field_templates.delete_one({"template_id": template_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Template nao encontrado")
    return {"message": "Template removido"}


# ==================== PRODUCTS (PUBLIC) ====================

@app.get("/api/products")
async def list_products(request: Request, category: Optional[str] = None, subcategory: Optional[str] = None, search: Optional[str] = None, featured: Optional[bool] = None, page: int = 1, limit: int = 20):
    db = request.app.db
    q = {"active": True}
    if category:
        cat_clean = category.strip()
        cat_doc = await db.categories.find_one(
            {"$or": [
                {"slug": cat_clean},
                {"category_id": cat_clean},
                {"name": {"$regex": f"^{re.escape(cat_clean)}$", "$options": "i"}},
                {"name": {"$regex": f"^{re.escape(cat_clean)}\\s*$", "$options": "i"}},
            ]},
            {"_id": 0, "category_id": 1, "name": 1}
        )
        if cat_doc:
            cat_name = cat_doc["name"].strip()
            cat_id = cat_doc["category_id"]
            cat_filter = [
                {"categories": cat_id},
                {"category": {"$regex": f"^{re.escape(cat_name)}", "$options": "i"}},
                {"category": {"$regex": f"^{re.escape(cat_clean)}", "$options": "i"}},
                {"categories": cat_clean}
            ]
        else:
            cat_filter = [
                {"category": {"$regex": f"^{re.escape(cat_clean)}$", "$options": "i"}},
                {"categories": cat_clean}
            ]
        if q.get("$or"):
            q = {"$and": [q, {"$or": cat_filter}]}
        else:
            q["$or"] = cat_filter
    if subcategory:
        sub_filter = [{"subcategory": subcategory}, {"subcategories": subcategory}]
        if q.get("$or") or q.get("$and"):
            q = {"$and": [q, {"$or": sub_filter}]}
        else:
            q["$or"] = sub_filter
    if featured:
        q["featured"] = True

    did_you_mean = None
    if search:
        search_str = search.strip()
        stg = await _get_site_settings(db)
        custom_syns = stg.get("search_synonyms") or {}
        query_pats, syn_pats = smart_search.generate_search_regex_list(search_str, custom_synonyms=custom_syns)

        search_or = []
        for pat in query_pats:
            search_or.extend([
                {"name": {"$regex": pat, "$options": "i"}},
                {"description": {"$regex": pat, "$options": "i"}},
                {"brand": {"$regex": pat, "$options": "i"}},
                {"category": {"$regex": pat, "$options": "i"}},
                {"seo_keywords": {"$regex": pat, "$options": "i"}},
            ])
        for pat in syn_pats:
            search_or.extend([
                {"name": {"$regex": pat, "$options": "i"}},
                {"description": {"$regex": pat, "$options": "i"}},
                {"brand": {"$regex": pat, "$options": "i"}},
                {"category": {"$regex": pat, "$options": "i"}},
                {"seo_keywords": {"$regex": pat, "$options": "i"}},
            ])

        if q.get("$or") or q.get("$and"):
            main_q = {"$and": [dict(q), {"$or": search_or}]}
        else:
            main_q = dict(q)
            main_q["$or"] = search_or

        total = await db.products.count_documents(main_q)
        if total == 0:
            # Fallback para correção de digitação (typo tolerance)
            vocab = await get_cached_search_vocabulary(db)
            correction = smart_search.suggest_correction(search_str, vocab)
            if correction and correction.lower() != search_str.lower():
                did_you_mean = correction
                s_query_pats, s_syn_pats = smart_search.generate_search_regex_list(correction, custom_synonyms=custom_syns)
                corr_search_or = []
                for pat in (s_query_pats + s_syn_pats):
                    corr_search_or.extend([
                        {"name": {"$regex": pat, "$options": "i"}},
                        {"description": {"$regex": pat, "$options": "i"}},
                        {"brand": {"$regex": pat, "$options": "i"}},
                        {"category": {"$regex": pat, "$options": "i"}},
                        {"seo_keywords": {"$regex": pat, "$options": "i"}},
                    ])
                if q.get("$or") or q.get("$and"):
                    fallback_q = {"$and": [dict(q), {"$or": corr_search_or}]}
                else:
                    fallback_q = dict(q)
                    fallback_q["$or"] = corr_search_or

                corr_total = await db.products.count_documents(fallback_q)
                if corr_total > 0:
                    q = fallback_q
                    total = corr_total
                else:
                    q = main_q
            else:
                q = main_q
        else:
            q = main_q
    else:
        total = await db.products.count_documents(q)

    products = await db.products.find(q, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    user = await get_optional_user(request)
    _tenant = tenant_service.get_tenant(request)
    products = [store_extras.apply_pricing_to_product(p, user, tenant=_tenant) for p in products]
    # Iter 66 (Convenio): aplica desconto configurado pela empresa credenciada
    emp_ctx = await convenio_routes.get_employee_context(db, user) if user else None
    if emp_ctx and emp_ctx.get("discount_percent", 0) > 0:
        products = [_apply_convenio_discount(p, emp_ctx) for p in products]
    return {
        "products": products,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
        "did_you_mean": did_you_mean,
        "query": search
    }


@app.get("/api/search/live")
async def live_search(request: Request, q: str = Query("", min_length=1)):
    """Busca avançada instantânea inteligente entre produtos, categorias e subcategorias."""
    db = request.app.db
    query_str = q.strip()
    if not query_str:
        return {"products": [], "categories": [], "subcategories": [], "query": "", "did_you_mean": None}

    stg = await _get_site_settings(db)
    custom_syns = stg.get("search_synonyms") or {}
    query_pats, syn_pats = smart_search.generate_search_regex_list(query_str, custom_synonyms=custom_syns)

    # 1. Categorias ativas correspondentes
    cat_clauses = [{"name": {"$regex": p, "$options": "i"}} for p in query_pats]
    if syn_pats:
        cat_clauses.extend([{"name": {"$regex": p, "$options": "i"}} for p in syn_pats[:4]])
    cats = await db.categories.find(
        {"active": True, "$or": cat_clauses},
        {"_id": 0, "category_id": 1, "name": 1, "slug": 1}
    ).limit(6).to_list(6)

    # 2. Subcategorias ativas correspondentes
    sub_clauses = [{"name": {"$regex": p, "$options": "i"}} for p in query_pats]
    if syn_pats:
        sub_clauses.extend([{"name": {"$regex": p, "$options": "i"}} for p in syn_pats[:4]])
    subs = await db.subcategories.find(
        {"active": True, "$or": sub_clauses},
        {"_id": 0, "subcategory_id": 1, "name": 1, "slug": 1, "category_ids": 1}
    ).limit(8).to_list(8)

    # 3. Produtos ativos correspondentes (diretos)
    direct_prod_clauses = []
    for pat in query_pats:
        direct_prod_clauses.extend([
            {"name": {"$regex": pat, "$options": "i"}},
            {"description": {"$regex": pat, "$options": "i"}},
            {"brand": {"$regex": pat, "$options": "i"}},
            {"seo_keywords": {"$regex": pat, "$options": "i"}},
            {"category": {"$regex": pat, "$options": "i"}},
        ])

    direct_products = await db.products.find(
        {"active": True, "$or": direct_prod_clauses},
        {"_id": 0, "product_id": 1, "name": 1, "price": 1, "sale_price": 1, "effective_price": 1, "images": 1, "category": 1, "brand": 1}
    ).limit(6).to_list(6)

    products = list(direct_products)
    did_you_mean = None
    smart_applied = False

    # Se faltar espaço para 6 produtos, preenche com sinônimos
    if len(products) < 6 and syn_pats:
        existing_ids = [p["product_id"] for p in products]
        syn_prod_clauses = []
        for pat in syn_pats:
            syn_prod_clauses.extend([
                {"name": {"$regex": pat, "$options": "i"}},
                {"description": {"$regex": pat, "$options": "i"}},
                {"brand": {"$regex": pat, "$options": "i"}},
                {"seo_keywords": {"$regex": pat, "$options": "i"}},
                {"category": {"$regex": pat, "$options": "i"}},
            ])
        if syn_prod_clauses:
            syn_q = {"active": True, "$or": syn_prod_clauses}
            if existing_ids:
                syn_q["product_id"] = {"$nin": existing_ids}
            more_prods = await db.products.find(
                syn_q,
                {"_id": 0, "product_id": 1, "name": 1, "price": 1, "sale_price": 1, "effective_price": 1, "images": 1, "category": 1, "brand": 1}
            ).limit(6 - len(products)).to_list(6 - len(products))
            if more_prods:
                products.extend(more_prods)
                smart_applied = True

    # Se ainda estiver com 0 produtos e 0 categorias, testa erro de digitação (typo tolerance)
    if len(products) == 0 and len(cats) == 0 and len(subs) == 0:
        vocab = await get_cached_search_vocabulary(db)
        correction = smart_search.suggest_correction(query_str, vocab)
        if correction and correction.lower() != query_str.lower():
            did_you_mean = correction
            s_query_pats, s_syn_pats = smart_search.generate_search_regex_list(correction, custom_synonyms=custom_syns)
            
            # Categorias com a correção
            c_clauses = [{"name": {"$regex": p, "$options": "i"}} for p in s_query_pats]
            cats = await db.categories.find({"active": True, "$or": c_clauses}, {"_id": 0, "category_id": 1, "name": 1, "slug": 1}).limit(6).to_list(6)
            
            # Produtos com a correção
            corr_prod_clauses = []
            for pat in (s_query_pats + s_syn_pats[:4]):
                corr_prod_clauses.extend([
                    {"name": {"$regex": pat, "$options": "i"}},
                    {"description": {"$regex": pat, "$options": "i"}},
                    {"brand": {"$regex": pat, "$options": "i"}},
                    {"seo_keywords": {"$regex": pat, "$options": "i"}},
                    {"category": {"$regex": pat, "$options": "i"}},
                ])
            products = await db.products.find(
                {"active": True, "$or": corr_prod_clauses},
                {"_id": 0, "product_id": 1, "name": 1, "price": 1, "sale_price": 1, "effective_price": 1, "images": 1, "category": 1, "brand": 1}
            ).limit(6).to_list(6)
            smart_applied = True

    user = await get_optional_user(request)
    _tenant = tenant_service.get_tenant(request)
    products = [store_extras.apply_pricing_to_product(p, user, tenant=_tenant) for p in products]

    return {
        "query": query_str,
        "did_you_mean": did_you_mean,
        "smart_applied": smart_applied,
        "products": products,
        "categories": cats,
        "subcategories": subs
    }



def _apply_convenio_discount(product: Dict, emp_ctx: Dict) -> Dict:
    """Aplica desconto % da empresa credenciada sobre o effective_price ja calculado.
    Nao stacka com combo (que sobrepoe qualquer preco). Adiciona metadata `convenio_discount`."""
    pct = float(emp_ctx.get("discount_percent") or 0)
    if pct <= 0:
        return product
    base = float(product.get("effective_price") or product.get("price") or 0)
    if base <= 0:
        return product
    disc = round(base * pct / 100, 2)
    product["convenio_original_price"] = base
    product["convenio_discount_percent"] = pct
    product["convenio_discount_amount"] = disc
    product["convenio_company"] = emp_ctx.get("company_name")
    product["effective_price"] = round(base - disc, 2)
    if not product.get("original_price") or product["original_price"] < base:
        product["original_price"] = base
    return product


@app.get("/api/products/featured")
async def featured_products(request: Request, limit: int = 8):
    db = request.app.db
    prods = await db.products.find({"active": True, "featured": True}, {"_id": 0}).limit(limit).to_list(limit)
    if len(prods) < limit:
        more = await db.products.find({"active": True, "featured": {"$ne": True}}, {"_id": 0}).limit(limit - len(prods)).to_list(limit - len(prods))
        prods.extend(more)
    user = await get_optional_user(request)
    _tenant = tenant_service.get_tenant(request)
    prods = [store_extras.apply_pricing_to_product(p, user, tenant=_tenant) for p in prods]
    emp_ctx = await convenio_routes.get_employee_context(db, user) if user else None
    if emp_ctx and emp_ctx.get("discount_percent", 0) > 0:
        prods = [_apply_convenio_discount(p, emp_ctx) for p in prods]
    return {"products": prods}

@app.get("/api/products/{product_id}")
async def get_product(request: Request, product_id: str):
    db = request.app.db
    p = await db.products.find_one({"$or": [{"product_id": product_id}, {"slug": product_id}]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Produto nao encontrado")

    user = await get_optional_user(request)
    is_admin = bool(user and _is_admin_level(user))

    # Se o produto estiver inativo, apenas administradores autenticados podem visualizar (preview)
    if not p.get("active", True) and not is_admin:
        raise HTTPException(status_code=404, detail="Produto indisponível ou inativo")

    real_pid = p.get("product_id")
    related = await db.products.find({"category": p.get("category"), "product_id": {"$ne": real_pid}, "active": True}, {"_id": 0}).limit(4).to_list(4)
    _tenant = tenant_service.get_tenant(request)
    p = store_extras.apply_pricing_to_product(p, user, tenant=_tenant)
    related = [store_extras.apply_pricing_to_product(r, user, tenant=_tenant) for r in related]
    emp_ctx = await convenio_routes.get_employee_context(db, user) if user else None
    if emp_ctx and emp_ctx.get("discount_percent", 0) > 0:
        p = _apply_convenio_discount(p, emp_ctx)
        related = [_apply_convenio_discount(r, emp_ctx) for r in related]
    return {"product": p, "related": related, "is_preview": not p.get("active", True) or bool(request.query_params.get("preview"))}

# ==================== PRODUCTS (ADMIN) ====================

@app.get("/api/admin/products/{product_id}")
async def admin_get_product(request: Request, product_id: str, user: dict = Depends(require_admin())):
    """Iter 62: retorna produto por ID ou Slug para edicao no admin (inclui inativos)."""
    db = request.app.db
    p = await db.products.find_one({"$or": [{"product_id": product_id}, {"slug": product_id}]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Produto nao encontrado")
    return p


@app.get("/api/admin/products")
async def admin_list_products(
    request: Request,
    category: Optional[str] = None,
    subcategory: Optional[str] = None,
    brand: Optional[str] = None,
    status: Optional[str] = None,
    stock_status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    sort_by: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    limit: int = 20,
    user: dict = Depends(require_admin())
):
    db = request.app.db
    conditions = []

    if category and category != "all":
        cat_doc = await db.categories.find_one({
            "$or": [
                {"name": {"$regex": f"^{re.escape(category)}$", "$options": "i"}},
                {"slug": category},
                {"category_id": category}
            ]
        })
        cat_id = cat_doc.get("category_id") if cat_doc else None
        cat_conditions = [
            {"category": category},
            {"category": {"$regex": f"^{re.escape(category)}$", "$options": "i"}},
            {"categories": category},
            {"category_id": category},
            {"category_slug": category}
        ]
        if cat_id:
            cat_conditions.append({"categories": cat_id})
            cat_conditions.append({"category": cat_id})
        conditions.append({"$or": cat_conditions})

    if subcategory and subcategory != "all":
        sub_doc = await db.subcategories.find_one({
            "$or": [
                {"name": {"$regex": f"^{re.escape(subcategory)}$", "$options": "i"}},
                {"slug": subcategory},
                {"subcategory_id": subcategory}
            ]
        })
        sub_id = sub_doc.get("subcategory_id") if sub_doc else None
        sub_conditions = [
            {"subcategory": subcategory},
            {"subcategory": {"$regex": f"^{re.escape(subcategory)}$", "$options": "i"}},
            {"subcategories": subcategory},
            {"subcategory_id": subcategory},
            {"subcategory_slug": subcategory}
        ]
        if sub_id:
            sub_conditions.append({"subcategories": sub_id})
            sub_conditions.append({"subcategory": sub_id})
        conditions.append({"$or": sub_conditions})

    if brand and brand != "all":
        conditions.append({"brand": brand})

    if status == "active":
        conditions.append({"active": True})
    elif status == "inactive":
        conditions.append({"active": False})

    if stock_status == "in_stock":
        conditions.append({"$or": [{"manage_stock": False}, {"stock": {"$gt": 0}}]})
    elif stock_status == "out_of_stock":
        conditions.append({"$and": [{"manage_stock": {"$ne": False}}, {"$or": [{"stock": {"$lte": 0}}, {"stock": None}]}]})
    elif stock_status == "no_control":
        conditions.append({"manage_stock": False})

    if date_from:
        from_str = f"{date_from}T00:00:00"
        conditions.append({"$or": [
            {"created_at": {"$gte": from_str}},
            {"created_at": {"$gte": date_from}}
        ]})

    if date_to:
        to_str = f"{date_to}T23:59:59.999999"
        conditions.append({"$or": [
            {"created_at": {"$lte": to_str}},
            {"created_at": {"$lte": f"{date_to}T23:59:59"}}
        ]})

    if search:
        s_clean = search.strip()
        conditions.append({
            "$or": [
                {"name": {"$regex": s_clean, "$options": "i"}},
                {"description": {"$regex": s_clean, "$options": "i"}},
                {"brand": {"$regex": s_clean, "$options": "i"}},
                {"sku": {"$regex": s_clean, "$options": "i"}},
            ]
        })

    q = {"$and": conditions} if conditions else {}

    # Ordenação: padrão é a ordem personalizada manual (order ASC, created_at DESC)
    sort_fields = [("order", 1), ("created_at", -1)]
    if sort_by == "created_at_desc":
        sort_fields = [("created_at", -1)]
    elif sort_by == "created_at_asc":
        sort_fields = [("created_at", 1)]
    elif sort_by == "name_asc":
        sort_fields = [("name", 1)]
    elif sort_by == "name_desc":
        sort_fields = [("name", -1)]
    elif sort_by == "price_asc":
        sort_fields = [("price", 1)]
    elif sort_by == "price_desc":
        sort_fields = [("price", -1)]
    elif sort_by == "stock_asc":
        sort_fields = [("stock", 1)]
    elif sort_by == "stock_desc":
        sort_fields = [("stock", -1)]
    elif sort_by == "order":
        sort_fields = [("order", 1), ("created_at", -1)]

    limit = min(max(1, limit), 200)

    # Garante que qualquer produto sem 'order' receba uma ordenação sequencial automática
    has_unordered = await db.products.count_documents({"$or": [{"order": {"$exists": False}}, {"order": None}]})
    if has_unordered > 0:
        unordered = await db.products.find(
            {"$or": [{"order": {"$exists": False}}, {"order": None}]}
        ).sort("created_at", -1).to_list(2000)
        max_doc = await db.products.find_one({"order": {"$type": "number"}}, sort=[("order", -1)])
        cur_order = (max_doc.get("order", 0) + 1) if max_doc and max_doc.get("order") is not None else 0
        for p in unordered:
            pid = p.get("product_id")
            if pid:
                await db.products.update_one({"product_id": pid}, {"$set": {"order": cur_order}})
            else:
                await db.products.update_one({"_id": p["_id"]}, {"$set": {"order": cur_order}})
            cur_order += 1

    total = await db.products.count_documents(q)
    products = await db.products.find(q, {"_id": 0}).sort(sort_fields).skip((page-1)*limit).limit(limit).to_list(limit)

    # Enriquece cada produto com os nomes legíveis de categorias e subcategorias
    if products:
        all_cats = await db.categories.find({}, {"_id": 0, "category_id": 1, "name": 1}).to_list(500)
        all_subs = await db.subcategories.find({}, {"_id": 0, "subcategory_id": 1, "name": 1}).to_list(500)
        cat_map = {c["category_id"]: c["name"] for c in all_cats if c.get("category_id") and c.get("name")}
        sub_map = {s["subcategory_id"]: s["name"] for s in all_subs if s.get("subcategory_id") and s.get("name")}

        for p in products:
            p_cat_names = []
            if p.get("categories") and isinstance(p["categories"], list):
                for cid in p["categories"]:
                    name = cat_map.get(cid) or cid
                    if name and not name.startswith("cat_") and name not in p_cat_names:
                        p_cat_names.append(name)
            if not p_cat_names and p.get("category"):
                resolved = cat_map.get(p["category"]) or p["category"]
                if resolved and not resolved.startswith("cat_"):
                    p_cat_names.append(resolved)
            p["category_names"] = p_cat_names

            p_sub_names = []
            if p.get("subcategories") and isinstance(p["subcategories"], list):
                for sid in p["subcategories"]:
                    name = sub_map.get(sid) or sid
                    if name and not name.startswith("subcat_") and name not in p_sub_names:
                        p_sub_names.append(name)
            if not p_sub_names and p.get("subcategory"):
                resolved = sub_map.get(p["subcategory"]) or p["subcategory"]
                if resolved and not resolved.startswith("subcat_"):
                    p_sub_names.append(resolved)
            # Fallback: se subcategorias vazias mas p.category for nome de subcategoria
            if not p_sub_names and p.get("category"):
                match_sub = next((s["name"] for s in all_subs if s["name"].lower() == str(p["category"]).lower() or s["subcategory_id"] == p["category"]), None)
                if match_sub:
                    p_sub_names.append(match_sub)
                    if p_cat_names == [match_sub]:
                        p_cat_names = []

            p["subcategory_names"] = p_sub_names

    distinct_brands = await db.products.distinct("brand")
    available_brands = sorted([b for b in distinct_brands if b and isinstance(b, str) and b.strip()])

    return {
        "products": products,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
        "available_brands": available_brands
    }

@app.post("/api/admin/products/reorder")
async def admin_reorder_products(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    try:
        body = await request.json()
    except Exception:
        body = {}

    product_ids = body.get("product_ids")
    if product_ids and isinstance(product_ids, list):
        start_order = int(body.get("start_order", 0))
        for index, pid in enumerate(product_ids):
            await db.products.update_one(
                {"$or": [{"product_id": str(pid)}, {"slug": str(pid)}]},
                {"$set": {"order": start_order + index}}
            )
        return {"ok": True, "count": len(product_ids)}

    orders = body.get("orders")
    if orders and isinstance(orders, list):
        for item in orders:
            pid = item.get("product_id")
            ord_val = item.get("order")
            if pid is not None and ord_val is not None:
                await db.products.update_one(
                    {"$or": [{"product_id": str(pid)}, {"slug": str(pid)}]},
                    {"$set": {"order": int(ord_val)}}
                )
        return {"ok": True, "count": len(orders)}

    raise HTTPException(status_code=400, detail="Lista de produtos para reordenar inválida")

_VARIATION_TYPE_LABELS = {
    "cor": "Cor",
    "tamanho": "Tamanho",
    "tipo": "Tipo",
    "personalizado": "Personalizado",
}


def _normalize_product_variations(payload: dict) -> None:
    vtype = (payload.get("variation_type") or "").strip().lower() or None
    if vtype not in _VARIATION_TYPE_LABELS:
        vtype = None
    vtype_label = (payload.get("variation_type_label") or "").strip() or None
    raw_vars = payload.get("variations") or []
    clean_vars = []
    if isinstance(raw_vars, list):
        for v in raw_vars:
            if not isinstance(v, dict):
                continue
            label = str(v.get("label") or "").strip()
            if not label:
                continue
            vid = str(v.get("variation_id") or "").strip() or gen_id("var_")
            price_val = None
            if v.get("price") not in (None, ""):
                try:
                    pv = float(v["price"])
                    if pv > 0:
                        price_val = round(pv, 2)
                except Exception:
                    price_val = None
            stock_val = None
            if v.get("stock") not in (None, ""):
                try:
                    stock_val = max(0, int(v["stock"]))
                except Exception:
                    stock_val = None
            clean_vars.append({
                "variation_id": vid,
                "label": label[:120],
                "color_hex": str(v.get("color_hex") or "").strip() or None,
                "image": str(v.get("image") or "").strip() or None,
                "sku": str(v.get("sku") or "").strip() or None,
                "price": price_val,
                "stock": stock_val,
                "active": bool(v.get("active", True)),
            })
    payload["variation_type"] = vtype if clean_vars else None
    payload["variation_type_label"] = vtype_label if clean_vars else None
    payload["variations"] = clean_vars


def _resolve_product_variation(prod: dict, variation_id: Optional[str]) -> dict:
    """Resolve detalhes da variação selecionada para um produto (compatível com produtos sem variação)."""
    default_img = (prod.get("images") or [None])[0]
    base = {
        "variation": None,
        "variation_id": None,
        "variation_type": prod.get("variation_type"),
        "variation_option": None,
        "variation_label": None,
        "image": default_img,
        "sku": prod.get("sku"),
        "price_override": None,
        "stock_override": None,
    }
    if not variation_id:
        return base
    vars_list = prod.get("variations") or []
    matched = next((v for v in vars_list if isinstance(v, dict) and v.get("variation_id") == variation_id), None)
    if not matched:
        return base
    vtype = (prod.get("variation_type") or "").strip().lower()
    type_title = (prod.get("variation_type_label") or "").strip() or _VARIATION_TYPE_LABELS.get(vtype, "Variação")
    opt_label = matched.get("label") or ""
    full_label = f"{type_title}: {opt_label}" if opt_label else None
    price_override = None
    if matched.get("price") not in (None, ""):
        try:
            pv = float(matched["price"])
            if pv > 0:
                price_override = round(pv, 2)
        except Exception:
            pass
    stock_override = None
    if matched.get("stock") not in (None, ""):
        try:
            stock_override = int(matched["stock"])
        except Exception:
            pass
    return {
        "variation": matched,
        "variation_id": matched.get("variation_id"),
        "variation_type": vtype or None,
        "variation_option": opt_label or None,
        "variation_label": full_label,
        "image": matched.get("image") or default_img,
        "sku": matched.get("sku") or prod.get("sku"),
        "price_override": price_override,
        "stock_override": stock_override,
    }


@app.post("/api/admin/products")
async def create_product(request: Request, data: ProductCreate, user: dict = Depends(require_admin())):
    db = request.app.db
    payload = data.model_dump()
    _normalize_product_variations(payload)
    payload["manage_stock"] = payload.get("manage_stock") if payload.get("manage_stock") is not None else True
    if payload.get("categories") and isinstance(payload["categories"], list) and len(payload["categories"]) > 0:
        first_cat = await db.categories.find_one({"category_id": payload["categories"][0]}, {"_id": 0, "name": 1})
        if first_cat and first_cat.get("name"):
            payload["category"] = first_cat["name"]
    if payload.get("subcategories") and isinstance(payload["subcategories"], list) and len(payload["subcategories"]) > 0:
        first_sub = await db.subcategories.find_one({"subcategory_id": payload["subcategories"][0]}, {"_id": 0, "name": 1})
        if first_sub and first_sub.get("name"):
            payload["subcategory"] = first_sub["name"]
    base = _slugify(payload.get("slug") or payload["name"])
    payload["slug"] = await _ensure_unique_slug(db, "products", base)
    min_order_doc = await db.products.find_one({}, sort=[("order", 1)])
    min_ord = min_order_doc.get("order", 0) if min_order_doc and min_order_doc.get("order") is not None else 0
    prod = {"product_id": gen_id("prod_"), **payload, "order": min_ord - 1, "created_at": now_iso()}
    await db.products.insert_one(prod)
    created_prod = await db.products.find_one({"product_id": prod["product_id"]}, {"_id": 0})
    if created_prod:
        asyncio.create_task(pg_catalog_sync.sync_product_to_pg(created_prod))
    return created_prod

@app.put("/api/admin/products/{product_id}")
async def update_product(request: Request, product_id: str, data: ProductCreate, user: dict = Depends(require_admin())):
    db = request.app.db
    update = data.model_dump()
    _normalize_product_variations(update)
    update["manage_stock"] = update.get("manage_stock") if update.get("manage_stock") is not None else True
    if update.get("categories") and isinstance(update["categories"], list) and len(update["categories"]) > 0:
        first_cat = await db.categories.find_one({"category_id": update["categories"][0]}, {"_id": 0, "name": 1})
        if first_cat and first_cat.get("name"):
            update["category"] = first_cat["name"]
    if update.get("subcategories") and isinstance(update["subcategories"], list) and len(update["subcategories"]) > 0:
        first_sub = await db.subcategories.find_one({"subcategory_id": update["subcategories"][0]}, {"_id": 0, "name": 1})
        if first_sub and first_sub.get("name"):
            update["subcategory"] = first_sub["name"]
    base = _slugify(update.get("slug") or update["name"])
    update["slug"] = await _ensure_unique_slug(db, "products", base, exclude_id_field="product_id", exclude_id=product_id)
    update["updated_at"] = now_iso()
    r = await db.products.update_one({"product_id": product_id}, {"$set": update})
    if r.matched_count == 0:
        raise HTTPException(status_code=404, detail="Produto nao encontrado")
    updated_prod = await db.products.find_one({"product_id": product_id}, {"_id": 0})
    if updated_prod:
        asyncio.create_task(pg_catalog_sync.sync_product_to_pg(updated_prod))
    return updated_prod

@app.delete("/api/admin/products/{product_id}")
async def delete_product(request: Request, product_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    r = await db.products.delete_one({"product_id": product_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Produto nao encontrado")
    asyncio.create_task(pg_catalog_sync.delete_product_from_pg(product_id))
    return {"message": "Produto removido"}

@app.post("/api/admin/products/sync-postgres")
@app.post("/api/admin/postgres/sync")
async def admin_sync_products_postgres(request: Request, user: dict = Depends(require_admin())):
    """Sincroniza todos os produtos do MongoDB com o banco PostgreSQL de catálogo para anúncios."""
    db = request.app.db
    return await pg_catalog_sync.bulk_sync_all_products(db)

@app.get("/api/admin/products/sync-postgres/status")
@app.get("/api/admin/postgres/status")
async def admin_get_sync_postgres_status(request: Request, user: dict = Depends(require_admin())):
    """Retorna status da conexão e contagem de produtos no PostgreSQL."""
    db = request.app.db
    return await pg_catalog_sync.get_sync_status(db)

@app.get("/api/admin/postgres/config")
async def admin_get_postgres_config(request: Request, user: dict = Depends(require_admin())):
    """Retorna dados de configuração do PostgreSQL para catálogo."""
    db = request.app.db
    return await pg_catalog_sync.get_pg_config(db)

@app.put("/api/admin/postgres/config")
async def admin_update_postgres_config(request: Request, user: dict = Depends(require_admin())):
    """Atualiza as credenciais de conexão do PostgreSQL e testa conexão."""
    db = request.app.db
    body = await request.json() or {}
    return await pg_catalog_sync.update_pg_config(db, body)

@app.post("/api/admin/postgres/test-connection")
async def admin_test_postgres_connection(request: Request, user: dict = Depends(require_admin())):
    """Testa credenciais do PostgreSQL antes de salvar."""
    body = await request.json() or {}
    return await pg_catalog_sync.test_pg_connection(body)

@app.get("/api/admin/postgres/products")
async def admin_list_postgres_products(
    request: Request,
    page: int = 1,
    limit: int = 20,
    search: str = "",
    user: dict = Depends(require_admin()),
):
    """Consulta produtos diretamente da tabela products_catalog no PostgreSQL."""
    db = request.app.db
    return await pg_catalog_sync.list_pg_products(db, page=page, limit=limit, search=search)

# ==================== CART ====================

@app.get("/api/cart")
async def get_cart(request: Request, user: dict = Depends(get_current_user)):
    db = request.app.db
    cart = await db.carts.find_one({"user_id": user["user_id"]}, {"_id": 0})
    if not cart:
        return {"items": [], "subtotal": 0, "count": 0}
    items = cart.get("items", [])
    subtotal = 0
    enriched = []
    _tenant = tenant_service.get_tenant(request)
    for item in items:
        prod = await db.products.find_one({"product_id": item["product_id"]}, {"_id": 0})
        if prod:
            vinfo = _resolve_product_variation(prod, item.get("variation_id"))
            price_info = store_extras.effective_price(prod, user, tenant=_tenant)
            price = float(vinfo["price_override"]) if vinfo["price_override"] is not None else float(price_info["price"])
            original = float(price_info["original_price"])
            # Iter 61: combo pricing (só no cart display; no checkout com cupom/voucher, combo é revalidado)
            combo = store_extras.combo_line_total(prod, item["quantity"], price, allowed=True)
            total = combo["line_total"] if combo["applied"] else round(price * item["quantity"], 2)
            subtotal += total
            eff_stock = vinfo["stock_override"] if vinfo["stock_override"] is not None else prod.get("stock", 0)
            vid = vinfo["variation_id"]
            enriched.append({
                **item,
                "variation_id": vid,
                "variation_type": vinfo["variation_type"],
                "variation_option": vinfo["variation_option"],
                "variation_label": vinfo["variation_label"],
                "variation_sku": vinfo["sku"] if vid else None,
                "item_key": f"{prod['product_id']}::{vid}" if vid else prod["product_id"],
                "slug": prod.get("slug"),
                "name": prod["name"],
                "price": combo["unit_from_combo"] if combo["applied"] else price,
                "original_price": original,
                "unit_regular_price": price,
                "tier_applied": price_info.get("applied_tier"),
                "combo_applied": combo["applied"],
                "combo_price": combo.get("combo_price"),
                "image": vinfo["image"],
                "total": total,
                "stock": eff_stock,
                "manage_stock": prod.get("manage_stock", True),
                "points_value": float(prod.get("points_value") or 0),
                "sku": vinfo["sku"],
                "ean": prod.get("ean"),
                "is_kit": bool(prod.get("is_kit", False)),
                "kit_items": prod.get("kit_items") or [],
            })
    return {"items": enriched, "subtotal": round(subtotal, 2), "count": len(enriched)}

@app.post("/api/cart/items")
async def add_to_cart(request: Request, data: CartItemAdd, user: dict = Depends(get_current_user)):
    db = request.app.db
    prod = await db.products.find_one({"product_id": data.product_id, "active": True}, {"_id": 0})
    if not prod:
        raise HTTPException(status_code=404, detail="Produto nao encontrado")
    active_vars = [v for v in (prod.get("variations") or []) if isinstance(v, dict) and v.get("active", True)]
    vid = (data.variation_id or "").strip() or None
    if active_vars and not vid:
        raise HTTPException(status_code=400, detail="Selecione uma variação do produto antes de adicionar ao carrinho")
    vinfo = _resolve_product_variation(prod, vid)
    if vid and not vinfo["variation"]:
        raise HTTPException(status_code=400, detail="Variação selecionada não encontrada")
    manage_stock = prod.get("manage_stock", True)
    eff_stock = vinfo["stock_override"] if vinfo["stock_override"] is not None else prod.get("stock", 0)
    if manage_stock and eff_stock < data.quantity:
        raise HTTPException(status_code=400, detail="Estoque insuficiente")
    cart = await db.carts.find_one({"user_id": user["user_id"]})
    new_entry = {"product_id": data.product_id, "quantity": data.quantity}
    if vid:
        new_entry["variation_id"] = vid
    if not cart:
        await db.carts.insert_one({"user_id": user["user_id"], "items": [new_entry], "updated_at": now_iso()})
    else:
        items = cart.get("items", [])
        found = False
        for i in items:
            if i["product_id"] == data.product_id and (i.get("variation_id") or None) == vid:
                i["quantity"] += data.quantity
                found = True
                break
        if not found:
            items.append(new_entry)
        await db.carts.update_one({"user_id": user["user_id"]}, {"$set": {"items": items, "updated_at": now_iso()}})
    return await get_cart(request, user)

@app.put("/api/cart/items/{product_id}")
async def update_cart_item(
    request: Request,
    product_id: str,
    variation_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    db = request.app.db
    body = await request.json()
    qty = body.get("quantity", 1)
    vid = (body.get("variation_id") or variation_id or "").strip() or None
    if qty <= 0:
        return await remove_from_cart(request, product_id, variation_id=vid, user=user)
    prod = await db.products.find_one({"product_id": product_id}, {"_id": 0})
    manage_stock = prod.get("manage_stock", True) if prod else True
    vinfo = _resolve_product_variation(prod, vid) if prod else {"stock_override": None}
    eff_stock = vinfo["stock_override"] if vinfo["stock_override"] is not None else (prod.get("stock", 0) if prod else 0)
    if prod and manage_stock and qty > eff_stock:
        raise HTTPException(status_code=400, detail="Estoque insuficiente")
    cart = await db.carts.find_one({"user_id": user["user_id"]})
    if cart:
        items = cart.get("items", [])
        for i in items:
            if i["product_id"] == product_id and (vid is None or (i.get("variation_id") or None) == vid):
                if vid is None and i.get("variation_id"):
                    continue
                i["quantity"] = qty
                break
        await db.carts.update_one({"user_id": user["user_id"]}, {"$set": {"items": items, "updated_at": now_iso()}})
    return await get_cart(request, user)

@app.delete("/api/cart/items/{product_id}")
async def remove_from_cart(
    request: Request,
    product_id: str,
    variation_id: Optional[str] = Query(None),
    user: dict = Depends(get_current_user),
):
    db = request.app.db
    vid = (variation_id or "").strip() or None
    cart = await db.carts.find_one({"user_id": user["user_id"]})
    if cart:
        if vid:
            items = [i for i in cart.get("items", []) if not (i["product_id"] == product_id and (i.get("variation_id") or None) == vid)]
        else:
            items = [i for i in cart.get("items", []) if not (i["product_id"] == product_id and not i.get("variation_id"))]
            if len(items) == len(cart.get("items", [])):
                # Fallback compatibilidade: se nao especificou variation_id, remove o produto inteiro
                items = [i for i in cart.get("items", []) if i["product_id"] != product_id]
        await db.carts.update_one({"user_id": user["user_id"]}, {"$set": {"items": items, "updated_at": now_iso()}})
    return await get_cart(request, user)


# ==================== CASHBACK POR GERAÇÃO (DESCONTO NO CHECKOUT) ====================

async def get_user_available_cashback(db, user_id: str) -> dict:
    """Calcula o saldo de cashback por geração/indicação disponível para o usuário.
    
    Comissões elegíveis:
      - user_id = user_id
      - status in ["paid", "pending", "approved"] (exclui "cancelled", "reverted", "pending_enrollment")
      - sent_to_card != True (pois bônus já transmitidos ao cartão estão no cartão de benefícios)
      
    Subtrai:
      - Total de cashback já consumido em compras (db.cashback_usages com status != "cancelled")
    """
    comm_agg = await db.commissions.aggregate([
        {
            "$match": {
                "user_id": user_id,
                "status": {"$in": ["paid", "pending", "approved"]},
                "sent_to_card": {"$ne": True},
            }
        },
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    total_accumulated = round(comm_agg[0]["total"] if comm_agg else 0.0, 2)

    used_agg = await db.cashback_usages.aggregate([
        {"$match": {"user_id": user_id, "status": {"$ne": "cancelled"}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    total_used = round(used_agg[0]["total"] if used_agg else 0.0, 2)

    available = max(0.0, round(total_accumulated - total_used, 2))

    return {
        "available_balance": available,
        "total_accumulated": total_accumulated,
        "total_used": total_used,
        "max_discount_rate": 0.30,
        "max_discount_pct": 30,
    }


@app.get("/api/users/me/cashback-balance")
async def get_my_cashback_balance(request: Request, user: dict = Depends(get_current_user)):
    """Retorna saldo de cashback por geração disponível para uso em desconto no checkout."""
    db = request.app.db
    info = await get_user_available_cashback(db, user["user_id"])
    return {
        "ok": True,
        **info,
    }


# ==================== CHECKOUT & ORDERS ====================

@app.post("/api/checkout")
async def checkout(request: Request, data: CheckoutData, user: dict = Depends(get_current_user)):
    db = request.app.db
    try:
        # Get cart
        cart = await db.carts.find_one({"user_id": user["user_id"]})
        if not cart or not cart.get("items"):
            raise HTTPException(status_code=400, detail="Carrinho vazio")

        # Iter 47: pickup (retirada no local). Pula validacao de endereco do usuario e
        # usa o endereco/contato da loja configurado em settings.
        is_pickup = bool(getattr(data, "pickup", False))
        pickup_snapshot: Dict = {}
        addr: Dict = {}
        if is_pickup:
            cfg = await correios_service.get_config(db)
            if not (cfg.get("pickup_enabled") and cfg.get("shipping_enable_pickup", True)):
                raise HTTPException(status_code=400, detail="A opção de retirada no local está desativada.")

            # Valida proximidade pelo CEP real do cliente quando restricao estiver ativa
            client_cep_for_pickup = ""
            if getattr(data, "customer_cep", None):
                client_cep_for_pickup = re.sub(r"\D", "", str(data.customer_cep or ""))
            if len(client_cep_for_pickup) != 8 and data.address_id and data.address_id != "pickup":
                sel_a = next((a for a in (user.get("addresses") or []) if a.get("address_id") == data.address_id), None)
                if sel_a:
                    client_cep_for_pickup = re.sub(r"\D", "", str(sel_a.get("zip_code") or ""))
            if len(client_cep_for_pickup) != 8:
                u_addrs = user.get("addresses") or []
                def_a = next((a for a in u_addrs if a.get("is_default") and len(re.sub(r"\D", "", str(a.get("zip_code") or ""))) == 8), None)
                if not def_a:
                    def_a = next((a for a in u_addrs if len(re.sub(r"\D", "", str(a.get("zip_code") or ""))) == 8), None)
                if def_a:
                    client_cep_for_pickup = re.sub(r"\D", "", str(def_a.get("zip_code") or ""))
            if len(client_cep_for_pickup) != 8:
                client_cep_for_pickup = re.sub(r"\D", "", str(user.get("zip_code") or user.get("cep") or ""))

            if cfg.get("pickup_restrict_by_cep", True):
                p_ok, p_reason = correios_service.is_cep_eligible_for_pickup(client_cep_for_pickup, cfg)
                if not p_ok:
                    raise HTTPException(status_code=400, detail=p_reason)

            pickup_addr = (cfg.get("pickup_address") or "Rua Neo Alves Martins, 3177. Zona 01. Maringá/Pr. CEP 87013-060").strip()
            pickup_snapshot = {
                "address": pickup_addr,
                "phone": cfg.get("pickup_phone") or "(44) 99766-2565",
                "hours": cfg.get("pickup_hours") or "Seg-Sex 08h-18h / Sáb 08h-12h",
                "instructions": cfg.get("pickup_instructions") or "",
                "customer_cep": f"{client_cep_for_pickup[:5]}-{client_cep_for_pickup[5:]}" if len(client_cep_for_pickup) == 8 else None,
            }
            # Endereco do pedido vira o da loja (mantem mesma estrutura para compat)
            addr = {
                "address_id": "pickup",
                "label": "Retirada no local",
                "name": user.get("name") or "Cliente",
                "street": pickup_addr,
                "number": "—",
                "complement": pickup_snapshot.get("hours") or "",
                "neighborhood": "Centro",
                "city": cfg.get("pickup_city") or "Maringá",
                "state": cfg.get("pickup_state") or "PR",
                "zip_code": cfg.get("pickup_zip") or "87013-060",
                "is_pickup": True,
            }
        else:
            # Get address normal
            addrs = user.get("addresses", [])
            addr = next((a for a in addrs if a.get("address_id") == data.address_id), None)
            if not addr:
                raise HTTPException(status_code=400, detail="Endereco nao encontrado")

        # Iter 45: GARANTIA HARD de CPF no pedido (faturas vinham incompletas).
        user_cpf_digits = re.sub(r"\D", "", str(user.get("cpf") or user.get("cpf_digits") or ""))
        if len(user_cpf_digits) < 11:
            raise HTTPException(
                status_code=400,
                detail="CPF obrigatorio para finalizar o pedido. Cadastre seu CPF em Minha conta antes de continuar.",
            )

        if not is_pickup:
            # CEP: valida o endereco selecionado (legacy: enderecos antigos podem ter zip vazio).
            addr_zip_digits = re.sub(r"\D", "", str(addr.get("zip_code") or ""))
            if len(addr_zip_digits) != 8:
                raise HTTPException(
                    status_code=400,
                    detail="CEP obrigatorio no endereco de entrega. Edite seu endereco e informe o CEP completo (8 digitos).",
                )
            # Normaliza zip_code dentro do addr antes de virar shipping_address no order
            addr = {**addr, "zip_code": f"{addr_zip_digits[:5]}-{addr_zip_digits[5:]}"}

        # Build order items
        items = []
        subtotal = 0.0
        _tenant = tenant_service.get_tenant(request)
        # Iter 61: combo pricing so eh aplicado se cliente NAO usar cupom e NAO usar voucher/pontos.
        combo_allowed = not bool(getattr(data, "coupon_code", None)) and float(getattr(data, "voucher_amount", 0) or 0) <= 0
        # Iter 66 (Convenio): pre-carrega contexto de funcionario para desconto automatico
        try:
            _employee_ctx_pricing = await convenio_routes.get_employee_context(db, user)
        except Exception:
            _employee_ctx_pricing = None
        _company_disc_pct = float((_employee_ctx_pricing or {}).get("discount_percent") or 0)
        # Iter 66.3: desconto de convenio NAO acumula com cupom — se ha cupom aplicado, ignora convenio
        if getattr(data, "coupon_code", None):
            _company_disc_pct = 0.0
        _max_units_with_disc = (_employee_ctx_pricing or {}).get("discount_max_units")
        _units_with_disc_used = 0

        stock_to_decrement = []
        for ci in cart.get("items", []):
            pid = ci.get("product_id")
            if not pid:
                continue
            prod = await db.products.find_one({"product_id": pid, "active": True}, {"_id": 0})
            if not prod:
                continue
            
            qty = int(ci.get("quantity") or 1)
            if qty <= 0:
                continue

            # Estoque seguro (considera variação quando selecionada)
            vinfo = _resolve_product_variation(prod, ci.get("variation_id"))
            manage_stock = prod.get("manage_stock", True)
            eff_stock = vinfo["stock_override"] if vinfo["stock_override"] is not None else prod.get("stock")
            if manage_stock and eff_stock is not None:
                current_stock = int(eff_stock or 0)
                if current_stock < qty:
                    lbl_extra = f" ({vinfo['variation_label']})" if vinfo["variation_label"] else ""
                    raise HTTPException(status_code=400, detail=f"Estoque insuficiente para o produto: {prod.get('name', pid)}{lbl_extra}")
            
            # preco efetivo considerando pricing_tiers do usuario E override por tenant (ou preço da variação)
            try:
                price_info = store_extras.effective_price(prod, user, tenant=_tenant)
                price = float(vinfo["price_override"]) if vinfo["price_override"] is not None else float(price_info.get("price") or 0.0)
            except Exception:
                price = float(vinfo["price_override"] or prod.get("discount_price") or prod.get("price") or 0.0)
                price_info = {"price": price, "applied_tier": None}

            # Iter 66: desconto da empresa credenciada — respeitando max_units por pedido
            if _company_disc_pct > 0:
                if _max_units_with_disc is not None and _max_units_with_disc > 0:
                    remaining = max(0, int(_max_units_with_disc) - _units_with_disc_used)
                    qty_with_disc = min(qty, remaining)
                    qty_without_disc = qty - qty_with_disc
                    _units_with_disc_used += qty_with_disc
                else:
                    qty_with_disc = qty
                    qty_without_disc = 0
                if qty_with_disc > 0 and qty_without_disc == 0:
                    price = round(price * (1 - _company_disc_pct / 100), 2)
                elif qty_with_disc > 0 and qty_without_disc > 0:
                    # mistura: guarda o "unit medio" para exibir
                    p_disc = price * (1 - _company_disc_pct / 100)
                    mixed = (qty_with_disc * p_disc + qty_without_disc * price) / qty
                    price = round(mixed, 2)

            combo = store_extras.combo_line_total(prod, qty, price, allowed=combo_allowed)
            if combo.get("applied"):
                total = float(combo["line_total"])
                unit = float(combo["unit_from_combo"])
            else:
                unit = price
                total = round(price * qty, 2)

            subtotal += total
            items.append({
                "product_id": prod["product_id"],
                "variation_id": vinfo["variation_id"],
                "variation_type": vinfo["variation_type"],
                "variation_option": vinfo["variation_option"],
                "variation_label": vinfo["variation_label"],
                "variation_sku": vinfo["sku"] if vinfo["variation_id"] else None,
                "name": prod.get("name") or "Produto",
                "price": unit,
                "quantity": qty,
                "total": total,
                "image": vinfo["image"],
                "points_value": float(prod.get("points_value") or 0),
                "tier_applied": price_info.get("applied_tier"),
                "combo_applied": bool(combo.get("applied")),
                "combo_price": combo.get("combo_price"),
                "sku": vinfo["sku"],
                "ean": prod.get("ean"),
                "is_kit": bool(prod.get("is_kit", False)),
                "kit_items": prod.get("kit_items") or [],
                "manage_stock": manage_stock,
            })
            if manage_stock:
                stock_to_decrement.append((prod["product_id"], qty, vinfo["variation_id"], vinfo["stock_override"] is not None))

        if not items:
            raise HTTPException(status_code=400, detail="Nenhum produto valido")

        # ============ Frete ============
        # Iter 47: pickup zera o frete e ignora qualquer cotacao recebida do front.
        shipping = None
        shipping_meta = {}
        if is_pickup:
            shipping = 0.0
            shipping_meta = {
                "shipping_service_name": "Retirada no Local",
                "shipping_carrier": "Local",
                "shipping_service_id": "pickup",
                "shipping_delivery_days": 0,
            }
        elif data.shipping_price is not None and data.shipping_price >= 0:
            shipping = float(data.shipping_price)
            shipping_meta = {
                "shipping_service_name": data.shipping_service_name,
                "shipping_carrier": data.shipping_carrier,
                "shipping_service_id": data.shipping_service_id,
                "shipping_delivery_days": data.shipping_delivery_days,
            }
        else:
            # Recotar no provider ativo usando CEP do endereco escolhido
            cep_dest = (addr.get("zip_code") or "").replace("-", "").replace(".", "").strip()
            calc_items = []
            for it in items:
                prod = await db.products.find_one({"product_id": it["product_id"]}, {"_id": 0})
                calc_items.append({
                    "weight": prod.get("weight") or 0.3 if prod else 0.3,
                    "length_cm": prod.get("length_cm") if prod else None,
                    "width_cm": prod.get("width_cm") if prod else None,
                    "height_cm": prod.get("height_cm") if prod else None,
                    "quantity": it["quantity"],
                })
            try:
                fs_settings_tmp = await _get_site_settings(db, tenant_service.get_tenant(request))
                provider = (fs_settings_tmp.get("shipping_provider") or "correios").lower()
                if provider == "melhorenvio":
                    me_items = [{
                        "weight_kg": i.get("weight") or 0.3,
                        "length_cm": i.get("length_cm"), "width_cm": i.get("width_cm"), "height_cm": i.get("height_cm"),
                        "quantity": i.get("quantity", 1),
                        "insurance_value": (subtotal / max(len(calc_items), 1)),
                    } for i in calc_items]
                    calc = await melhorenvio_service.calculate_shipping(db, cep_dest, me_items, insurance_value=subtotal)
                else:
                    calc = await correios_service.calculate_freight(db, cep_dest, calc_items, subtotal)
                opts = (calc or {}).get("options") or []
                if opts:
                    best = min(opts, key=lambda o: float(o.get("price") or 0))
                    shipping = float(best.get("price") or 0)
                    shipping_meta = {
                        "shipping_service_name": best.get("service_name") or best.get("name"),
                        "shipping_carrier": best.get("company_name") or best.get("carrier"),
                        "shipping_service_id": best.get("service_id") or best.get("code"),
                        "shipping_delivery_days": best.get("delivery_days"),
                    }
            except Exception:
                pass

        if shipping is None:
            shipping = 0.0  # Em ultimo caso, evita cobrar valor fantasma

        # Aplica frete grátis ou frete fixo promocional se configurado em site_settings
        _prep_days = 0
        _prep_business = True
        try:
            fs_settings = await _get_site_settings(db, tenant_service.get_tenant(request))
            _prep_days = int(fs_settings.get("order_preparation_days") or 0)
            _prep_business = bool(fs_settings.get("order_preparation_business_days", True))
            if not is_pickup:
                apply_free, _ = _evaluate_free_shipping(fs_settings, user, subtotal)
                if apply_free:
                    shipping = 0.0
                else:
                    apply_flat, flat_info = _evaluate_flat_shipping_promo(fs_settings, subtotal)
                    if apply_flat:
                        shipping = float(flat_info.get("price") or 0.0)
                        if not shipping_meta.get("shipping_service_name"):
                            shipping_meta["shipping_service_name"] = flat_info.get("label") or "Frete fixo promocional"
                            shipping_meta["shipping_carrier"] = shipping_meta.get("shipping_carrier") or "Promocional"
        except Exception:
            pass

        # Cupom (opcional)
        coupon_discount = 0.0
        coupon_code_applied = None
        coupon_id_applied = None
        if getattr(data, "coupon_code", None):
            result = await store_extras.validate_coupon(db, data.coupon_code, round(subtotal, 2), user, items=items)
            if not result.get("valid"):
                raise HTTPException(status_code=400, detail=result.get("reason") or "Cupom inválido")
            coupon_discount = float(result.get("discount") or 0)
            coupon_code_applied = result["coupon"]["code"]
            coupon_id_applied = result["coupon"]["coupon_id"]

        # Regras de Desconto Dinâmicas (OxxPharma: usuário, categoria, funcionário, região, 1ª compra, produtos/exceções)
        automatic_discount = 0.0
        discount_rules_applied = []
        try:
            rules_eval = await discount_rules_service.evaluate_discount_rules(
                db=db,
                items=items,
                user=user,
                shipping_address=addr,
                payment_method=data.payment_method,
                coupon_applied=coupon_code_applied,
            )
            automatic_discount = float(rules_eval.get("total_discount") or 0)
            discount_rules_applied = rules_eval.get("rules_applied") or []
        except Exception as e_rules:
            logger.warning(f"Erro ao avaliar regras de desconto no checkout: {e_rules}")

        discount_amount = round(coupon_discount + automatic_discount, 2)

        settings = await get_settings(db)
        try:
            affiliate_rate = float(settings.get("affiliate_commission_rate") or 0.08)
        except Exception:
            affiliate_rate = 0.08

        # Identificar afiliado (prioridade: sponsor_id do usuario, senao ref_code do checkout)
        affiliate_id = None
        affiliate_code = None
        if user.get("sponsor_id"):
            aff = await db.users.find_one({"user_id": user["sponsor_id"]}, {"_id": 0})
            if aff:
                affiliate_id = aff["user_id"]
                affiliate_code = aff.get("referral_code")
        elif data.ref_code:
            code = data.ref_code.strip().upper()
            aff = await db.users.find_one({"referral_code": code}, {"_id": 0})
            if aff and aff["user_id"] != user["user_id"]:
                affiliate_id = aff["user_id"]
                affiliate_code = code
                # Iter 42l: Sticky — persiste o sponsor_id no perfil do usuario para preservar
                # afiliacao em pedidos futuros, Top 10 indicadores, comissoes MMN e relatorios.
                await db.users.update_one(
                    {"user_id": user["user_id"], "$or": [{"sponsor_id": None}, {"sponsor_id": {"$exists": False}}]},
                    {"$set": {"sponsor_id": affiliate_id, "sponsor_code": code}},
                )
                user["sponsor_id"] = affiliate_id
                user["sponsor_code"] = code

        commission_amount = round(subtotal * affiliate_rate, 2) if affiliate_id else 0

        # Iter 67: Desconto com saldo de Cashback por geração (máximo 30% da compra com aceite legal)
        cashback_discount = 0.0
        cashback_audit = None
        if data.use_cashback:
            if not data.cashback_accepted:
                raise HTTPException(
                    status_code=400,
                    detail="Para utilizar o saldo de cashback, é obrigatório aceitar o termo de consentimento digital.",
                )
            cb_info = await get_user_available_cashback(db, user["user_id"])
            avail_cb = float(cb_info.get("available_balance") or 0)
            if avail_cb <= 0:
                raise HTTPException(status_code=400, detail="Você não possui saldo de cashback disponível para utilizar.")
            
            # Base de cálculo: subtotal dos produtos deduzido de eventuais cupons
            eligible_base = max(0.0, float(subtotal) - float(discount_amount))
            max_cb_allowed = round(eligible_base * 0.30, 2)
            
            req_cb = float(data.cashback_amount) if (data.cashback_amount is not None and float(data.cashback_amount) > 0) else max_cb_allowed
            cashback_to_apply = round(min(req_cb, avail_cb, max_cb_allowed), 2)
            
            if cashback_to_apply > (max_cb_allowed + 0.05):
                raise HTTPException(
                    status_code=400,
                    detail=f"O desconto máximo permitido com cashback é de 30% do valor dos produtos (máx. R$ {max_cb_allowed:.2f}).",
                )
            if cashback_to_apply > avail_cb:
                raise HTTPException(
                    status_code=400,
                    detail=f"Saldo de cashback insuficiente. Disponível: R$ {avail_cb:.2f}.",
                )
            
            if cashback_to_apply > 0:
                cashback_discount = cashback_to_apply
                client_ip = (
                    request.headers.get("cf-connecting-ip")
                    or request.headers.get("x-real-ip")
                    or (request.headers.get("x-forwarded-for").split(",")[0].strip() if request.headers.get("x-forwarded-for") else None)
                    or (request.client.host if request.client else "unknown")
                )
                user_agent = (request.headers.get("user-agent") or "")[:500]
                now_dt_utc = datetime.now(timezone.utc)
                now_utc_str = now_dt_utc.isoformat()
                try:
                    import pytz
                    tz_br = pytz.timezone("America/Sao_Paulo")
                    now_br_str = now_dt_utc.astimezone(tz_br).strftime("%d/%m/%Y %H:%M:%S (Horário de Brasília)")
                except Exception:
                    now_br_str = now_dt_utc.strftime("%d/%m/%Y %H:%M:%S UTC")
                    
                loc_ref = "Retirada no Local" if is_pickup else (f"{addr.get('city', '')} - {addr.get('state', '')}" if isinstance(addr, dict) else "")
                user_full_name = user.get("name") or "Cliente"
                user_cpf_str = user.get("cpf") or user_cpf_digits or "Não informado"
                
                terms_text_rendered = data.cashback_terms_text or (
                    f"TERMO DE CONSENTIMENTO E AUTORIZAÇÃO DE USO DE SALDO DE CASHBACK\n\n"
                    f"Eu, {user_full_name}, portador(a) do CPF {user_cpf_str}, manifesto meu expresso consentimento "
                    f"e autorizo a OXXPHARMA a abater o montante de R$ {cashback_discount:.2f} do meu saldo acumulado "
                    f"de cashback por geração/indicação como desconto comercial nesta compra (Pedido OxxPharma). "
                    f"Declaro estar ciente de que este valor é imediatamente debitado do meu saldo de cashback disponível no sistema "
                    f"e não poderá ser revertido, resgatado em dinheiro ou transferido para cartão de benefícios após a conclusão da compra."
                )
                
                import hashlib
                raw_seed = f"{user['user_id']}|{client_ip}|{now_utc_str}|{cashback_discount:.2f}|{terms_text_rendered}"
                consent_hash = hashlib.sha256(raw_seed.encode("utf-8")).hexdigest()
                
                cashback_audit = {
                    "audit_id": gen_id("aud_cbk_"),
                    "order_id": None,
                    "user_id": user["user_id"],
                    "user_name": user_full_name,
                    "user_cpf": user_cpf_str,
                    "user_email": user.get("email") or "",
                    "user_phone": user.get("phone") or "",
                    "amount_used": cashback_discount,
                    "balance_before": avail_cb,
                    "balance_after": round(avail_cb - cashback_discount, 2),
                    "max_allowed_30pct": max_cb_allowed,
                    "eligible_subtotal": eligible_base,
                    "ip_address": client_ip,
                    "user_agent": user_agent,
                    "accepted_at_utc": now_utc_str,
                    "accepted_at_br": now_br_str,
                    "location_reference": loc_ref,
                    "client_metadata": data.cashback_client_info or {},
                    "terms_version": "v1.0",
                    "terms_text": terms_text_rendered,
                    "consent_hash": consent_hash,
                }

        # Iter 36: Voucher pre-pago (deduzido do total apos cashback)
        voucher_used = 0.0
        user_fresh = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "voucher_balance": 1})
        user_voucher = float((user_fresh or {}).get("voucher_balance") or 0)
        grand_total_before_cashback = round(subtotal + shipping - discount_amount, 2)
        grand_total = max(0.0, round(grand_total_before_cashback - cashback_discount, 2))
        requested_voucher = float(data.voucher_amount or 0)
        if requested_voucher > 0:
            # Limita ao saldo do user E ao total do pedido
            voucher_used = round(min(requested_voucher, user_voucher, grand_total), 2)
            if voucher_used <= 0:
                voucher_used = 0.0
        final_total = round(grand_total - voucher_used, 2)

        # Iter 66.3: Bonus de garantia (Ozoxx)
        warranty_bonus_amount = 0.0
        warranty_bonus_units_used = 0
        if int(data.warranty_bonus_units or 0) > 0:
            bonus_state = await warranty_bonus_routes.compute_usable_bonus(db, user["user_id"], subtotal)
            max_usable = int(bonus_state.get("usable_units") or 0)
            req = min(int(data.warranty_bonus_units), max_usable)
            if req > 0:
                warranty_bonus_units_used = req
                warranty_bonus_amount = round(req * float(bonus_state.get("amount_per_unit") or 0), 2)
                warranty_bonus_amount = min(warranty_bonus_amount, final_total)
                final_total = round(final_total - warranty_bonus_amount, 2)

        # Iter 66 (Convenio): Desconto em folha
        payroll_charge_pending = None
        employee_ctx_for_order = None
        payroll_inst_count = 1
        if data.payment_method == "payroll":
            if not data.payroll_accepted:
                raise HTTPException(status_code=400, detail="Aceite digital do desconto em folha e obrigatorio")
            employee_ctx_for_order = await convenio_routes.get_employee_context(db, user)
            if not employee_ctx_for_order:
                raise HTTPException(status_code=400, detail="Usuario nao e funcionario de empresa credenciada")
            if not employee_ctx_for_order.get("payroll_enabled"):
                raise HTTPException(status_code=400, detail="Empresa nao permite desconto em folha")
            payroll_inst_count = max(1, min(int(getattr(data, "payroll_installments", 1) or 1), 12))
            inst_amount = round(final_total / payroll_inst_count, 2)
            if inst_amount > employee_ctx_for_order.get("available_monthly_margin", 0):
                raise HTTPException(
                    status_code=400,
                    detail=f"A parcela de R$ {inst_amount:.2f} excede a sua margem mensal disponível de R$ {employee_ctx_for_order.get('available_monthly_margin', 0):.2f} (máximo 30% do salário).",
                )
            if final_total > employee_ctx_for_order.get("available_total_limit", 0):
                raise HTTPException(
                    status_code=400,
                    detail=f"O valor total do pedido (R$ {final_total:.2f}) excede o seu limite total acumulado disponível de R$ {employee_ctx_for_order.get('available_total_limit', 0):.2f} (máximo 100% do salário).",
                )
            payroll_charge_pending = employee_ctx_for_order

        order = {
            "order_id": gen_id("ord_"), "user_id": user["user_id"],
            "customer_name": user.get("name"), "customer_email": user.get("email"),
            "customer_cpf": user.get("cpf") or "",
            "customer_cpf_digits": user_cpf_digits,
            "customer_phone": user.get("phone") or "",
            "items": items, "subtotal": round(subtotal, 2),
            "shipping_cost": shipping,
            "preparation_days": _prep_days,
            "preparation_business_days": _prep_business,
            **shipping_meta,
            "coupon_discount": round(coupon_discount, 2),
            "automatic_discount": round(automatic_discount, 2),
            "discount_rules_applied": discount_rules_applied,
            "discount_amount": round(discount_amount, 2),
            "coupon_code": coupon_code_applied,
            "voucher_used": voucher_used,
            "voucher_balance_before": round(user_voucher, 2),
            "warranty_bonus_units_used": warranty_bonus_units_used,
            "warranty_bonus_amount": warranty_bonus_amount,
            "cashback_discount": cashback_discount,
            "cashback_audit": cashback_audit,
            "total_before_cashback": grand_total_before_cashback,
            "total": final_total,
            "total_before_voucher": grand_total,
            "shipping_address": addr, "payment_method": data.payment_method,
            "payroll_installments": payroll_inst_count if data.payment_method == "payroll" else None,
            "is_pickup": is_pickup,
            "pickup_snapshot": pickup_snapshot if is_pickup else None,
            "payment_status": "pending", "order_status": "pending",
            "payment_provider": "mock",  # Sera "mercadopago" quando integrado
            "payment_id": None, "payment_url": None,
            "affiliate_id": affiliate_id, "affiliate_code": affiliate_code,
            "affiliate_commission": commission_amount,
            "sponsor_id": (user.get("sponsor_id") or affiliate_id),
            "tenant": tenant_service.get_tenant(request),
            "notes": data.notes, "created_at": now_iso(),
        }
        await db.orders.insert_one(order)

        try:
            await abandoned_cart_routes.mark_cart_recovered(
                db,
                user_id=user["user_id"],
                email=user.get("email"),
                session_id=request.headers.get("X-Visitor-Session") or None,
                order_id=order["order_id"],
            )
        except Exception as e_ab:
            logger.warning(f"Erro marcando carrinho abandonado como recuperado: {e_ab}")

        if discount_rules_applied:
            try:
                await discount_rules_service.record_discount_rules_usage(db, discount_rules_applied)
            except Exception as e_usage:
                logger.warning(f"Erro registrando uso de regras de desconto: {e_usage}")

        # Decrement stock now that order is securely saved
        for dec_entry in stock_to_decrement:
            pid = dec_entry[0]
            q = dec_entry[1]
            vid = dec_entry[2] if len(dec_entry) > 2 else None
            has_var_stock = dec_entry[3] if len(dec_entry) > 3 else False
            try:
                if vid and has_var_stock:
                    await db.products.update_one(
                        {"product_id": pid, "variations.variation_id": vid},
                        {"$inc": {"variations.$.stock": -q}},
                    )
                else:
                    await db.products.update_one({"product_id": pid}, {"$inc": {"stock": -q}})
            except Exception as st_err:
                logger.warning(f"Erro decrementando estoque para {pid}: {st_err}")

        # Iter 67: Registro formal do uso de saldo de cashback e auditoria jurídica
        if cashback_discount > 0 and cashback_audit:
            try:
                cashback_audit["order_id"] = order["order_id"]
                await db.orders.update_one(
                    {"order_id": order["order_id"]},
                    {"$set": {"cashback_audit.order_id": order["order_id"]}}
                )
                await db.cashback_usages.insert_one({
                    "usage_id": gen_id("cbk_use_"),
                    "order_id": order["order_id"],
                    "user_id": user["user_id"],
                    "amount": cashback_discount,
                    "status": "applied",
                    "legal_acceptance": cashback_audit,
                    "created_at": now_iso(),
                })
                await db.users.update_one(
                    {"user_id": user["user_id"]},
                    {
                        "$inc": {"cashback_used_total": cashback_discount},
                        "$push": {
                            "cashback_usage_history": {
                                "order_id": order["order_id"],
                                "amount": cashback_discount,
                                "created_at": now_iso(),
                                "audit_id": cashback_audit["audit_id"],
                            }
                        }
                    }
                )
            except Exception as cb_err:
                logger.error(f"Erro ao registrar cashback_audit no checkout: {cb_err}")

        # Iter 66.3: consome bonus de garantia (marca como usados)
        if warranty_bonus_units_used > 0:
            try:
                await warranty_bonus_routes.consume_bonuses(db, user["user_id"], warranty_bonus_units_used, order["order_id"])
            except Exception as e:
                logger.error(f"Falha consumindo warranty_bonuses: {e}")

        # Iter 66 (Convenio): pedido pago via desconto em folha
        # -> marca pago imediatamente, roda hooks (comissoes, pontos, emails, nota fiscal)
        # -> cria PayrollCharges parcelados que viram parte dos fechamentos mensais da empresa
        # -> registra aceite digital com IP + user_agent + parcelas para conformidade legal
        if payroll_charge_pending:
            try:
                await mark_order_paid(db, order["order_id"], payment_id=None, source="payroll")
                acceptance = {
                    "ip": request.headers.get("x-forwarded-for") or (request.client.host if request.client else None),
                    "user_agent": request.headers.get("user-agent", "")[:300],
                    "terms_version": data.payroll_terms_version or "v1",
                    "payroll_terms_text": data.payroll_terms_text,
                }
                fresh_order = await db.orders.find_one({"order_id": order["order_id"]}, {"_id": 0})
                await convenio_routes.create_payroll_charge(
                    db, fresh_order or order, payroll_charge_pending, acceptance, installments=payroll_inst_count
                )
            except Exception as e:
                logger.error(f"Falha ao criar payroll charge: {e}")

        # Iter 36: Debita o voucher do user agora (lock-in para evitar consumir 2x)
        if voucher_used > 0:
            try:
                await db.users.update_one(
                    {"user_id": user["user_id"]},
                    {"$inc": {"voucher_balance": -voucher_used},
                     "$push": {"voucher_history": {
                         "delta": -voucher_used,
                         "source": "checkout",
                         "order_id": order["order_id"],
                         "received_at": now_iso(),
                     }}},
                )
            except Exception as v_err:
                logger.error(f"Erro debitando voucher: {v_err}")

        # Atualiza usage_count do cupom (apos criar a ordem)
        if coupon_id_applied:
            try:
                await store_extras.increment_coupon_usage(db, coupon_id_applied)
            except Exception as c_err:
                logger.warning(f"Erro ao incrementar cupom: {c_err}")

        # Clear cart
        await db.carts.delete_one({"user_id": user["user_id"]})
        final_order = await db.orders.find_one({"order_id": order["order_id"]}, {"_id": 0})

        # === EMAILS (async, nao bloqueia a response) ===
        try:
            ctx = order_ctx(final_order or order, user)
            user_email = user.get("email") or (final_order or {}).get("customer_email")
            if user_email:
                asyncio.create_task(email_service.trigger(db, "order_created", user_email, ctx))
            admins = await admin_recipients(db)
            if admins:
                app_url = get_app_url()
                asyncio.create_task(email_service.trigger(db, "admin_new_order", admins, {
                    **ctx, "items_count": len(items),
                    "admin_link": f"{app_url}/backoffice/pedidos",
                }))
        except Exception as em_err:
            logger.warning(f"Erro agendando emails do pedido: {em_err}")

        return final_order or order

    except HTTPException:
        raise
    except Exception as exc:
        err_tb = traceback.format_exc()
        logger.error(f"Erro crítico no checkout para user {user.get('user_id')}: {exc}\n{err_tb}")
        try:
            await db.system_errors.insert_one({
                "error_id": gen_id("err_chk_"),
                "source": "/api/checkout",
                "method": "POST",
                "user_id": user.get("user_id"),
                "user_email": user.get("email"),
                "error": str(exc),
                "error_type": type(exc).__name__,
                "traceback": err_tb,
                "created_at": now_iso(),
            })
        except Exception:
            pass
        raise HTTPException(
            status_code=500,
            detail=f"Não foi possível concluir o pedido ({type(exc).__name__}): {str(exc) or 'Consulte os logs do sistema'}",
        )

@app.get("/api/orders")
async def list_user_orders(request: Request, page: int = 1, limit: int = 10, user: dict = Depends(get_current_user)):
    db = request.app.db
    q = {"user_id": user["user_id"]}
    total = await db.orders.count_documents(q)
    orders = await db.orders.find(q, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"orders": orders, "total": total, "page": page}

@app.get("/api/orders/{order_id}")
async def get_order(request: Request, order_id: str, user: dict = Depends(get_current_user)):
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    is_admin = user.get("role") in ("admin", "super_admin") or user.get("access_level", 99) <= 1
    if not is_admin and o.get("user_id") != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")

    # Iter 68: enriquece itens de kit caso pedidos legados não tenham snapshotado is_kit
    items = o.get("items") or []
    prod_ids = [it.get("product_id") for it in items if it.get("product_id") and not it.get("is_kit")]
    if prod_ids:
        cur = db.products.find({"product_id": {"$in": prod_ids}, "is_kit": True}, {"_id": 0, "product_id": 1, "is_kit": 1, "kit_items": 1})
        p_map = {}
        async for p in cur:
            p_map[p["product_id"]] = p
        for it in items:
            if it.get("product_id") in p_map:
                it["is_kit"] = True
                it["kit_items"] = p_map[it["product_id"]].get("kit_items") or []

    # Se estiver pendente e for iPag, verifica status em tempo real com o gateway
    if o.get("payment_status") == "pending" and o.get("payment_provider") == "ipag":
        try:
            res = await ipag_service.consult_ipag_order_payment(db, o)
            if res.get("is_paid"):
                await mark_order_paid(db, order_id, payment_id=res.get("payment_id"), source="ipag_auto_check")
                o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
            elif res.get("is_rejected"):
                await db.orders.update_one({"order_id": order_id}, {"$set": {"payment_status": "rejected"}})
                o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
        except Exception as e:
            logger.warning(f"Erro auto-check iPag get_order ({order_id}): {e}")

    # Se ainda nao tem payment_url e esta pendente/nao pago, gera automaticamente se o gateway ativo for iPag
    if not o.get("payment_url") and o.get("payment_status") != "paid" and o.get("order_status") != "paid" and o.get("order_status") != "cancelled":
        try:
            provider = await payments_service.get_active_provider(db)
            if provider == "ipag" and await ipag_service.is_ipag_configured(db):
                frontend_url = get_app_url()
                backend_url = os.environ.get("BACKEND_URL") or frontend_url
                res_pay = await ipag_service.create_ipag_payment(
                    db=db,
                    order=o,
                    user=user,
                    payment_type="card",
                    payment_method=str(o.get("payment_method") or "card"),
                    frontend_url=frontend_url,
                    backend_url=backend_url,
                )
                if res_pay.get("payment_url"):
                    await db.orders.update_one(
                        {"order_id": order_id},
                        {"$set": {
                            "payment_provider": "ipag",
                            "payment_status": "pending",
                            "payment_id": res_pay.get("payment_id"),
                            "payment_url": res_pay.get("payment_url"),
                            "pix_qrcode": res_pay.get("pix_qrcode"),
                            "pix_qrcode_url": res_pay.get("pix_qrcode_url"),
                            "boleto_url": res_pay.get("boleto_url"),
                            "ipag_environment": res_pay.get("environment"),
                        }}
                    )
                    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
        except Exception as e:
            logger.warning(f"Nao foi possivel auto-gerar payment_url para pedido {order_id}: {e}")

    return o


@app.post("/api/orders/{order_id}/sync-payment")
async def sync_order_payment(request: Request, order_id: str, user: dict = Depends(get_current_user)):
    """Sincroniza o status de pagamento do pedido com o gateway (iPag / MercadoPago)."""
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    is_admin = user.get("role") in ("admin", "super_admin") or user.get("access_level", 99) <= 1
    if not is_admin and o.get("user_id") != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")

    # Iter 68: enriquece itens de kit caso pedidos legados não tenham snapshotado is_kit
    items = o.get("items") or []
    prod_ids = [it.get("product_id") for it in items if it.get("product_id") and not it.get("is_kit")]
    if prod_ids:
        cur = db.products.find({"product_id": {"$in": prod_ids}, "is_kit": True}, {"_id": 0, "product_id": 1, "is_kit": 1, "kit_items": 1})
        p_map = {}
        async for p in cur:
            p_map[p["product_id"]] = p
        for it in items:
            if it.get("product_id") in p_map:
                it["is_kit"] = True
                it["kit_items"] = p_map[it["product_id"]].get("kit_items") or []

    if o.get("payment_status") == "paid":
        return {"status": "paid", "already_paid": True, "order": o}

    provider = o.get("payment_provider")
    if provider == "ipag":
        res = await ipag_service.consult_ipag_order_payment(db, o)
        if res.get("is_paid"):
            await mark_order_paid(db, order_id, payment_id=res.get("payment_id"), source="ipag_sync_btn")
            fresh = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
            return {"status": "paid", "updated": True, "order": fresh}
        elif res.get("is_rejected"):
            await db.orders.update_one({"order_id": order_id}, {"$set": {"payment_status": "rejected"}})
            fresh = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
            return {"status": "rejected", "updated": True, "order": fresh}
        return {"status": "pending", "updated": False, "order": o}

    return {"status": o.get("payment_status", "pending"), "order": o}


@app.get("/api/orders/{order_id}/tracking")
async def get_order_tracking(request: Request, order_id: str, user: dict = Depends(get_current_user)):
    """Retorna dados de rastreamento detalhado em tempo real para o cliente ou admin."""
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    is_admin = user.get("role") in ("admin", "super_admin") or user.get("access_level", 99) <= 1
    if not is_admin and o.get("user_id") != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")

    # Iter 68: enriquece itens de kit caso pedidos legados não tenham snapshotado is_kit
    items = o.get("items") or []
    prod_ids = [it.get("product_id") for it in items if it.get("product_id") and not it.get("is_kit")]
    if prod_ids:
        cur = db.products.find({"product_id": {"$in": prod_ids}, "is_kit": True}, {"_id": 0, "product_id": 1, "is_kit": 1, "kit_items": 1})
        p_map = {}
        async for p in cur:
            p_map[p["product_id"]] = p
        for it in items:
            if it.get("product_id") in p_map:
                it["is_kit"] = True
                it["kit_items"] = p_map[it["product_id"]].get("kit_items") or []

    code = (o.get("tracking_code") or "").strip().upper()
    if not code:
        return {
            "has_tracking": False,
            "order_id": order_id,
            "tracking_code": None,
            "carrier": "Correios",
            "events": [],
        }

    cfg = await correios_service.get_config(db)
    track_res = await correios_service.track_correios_package(db, code, cfg)

    if track_res and track_res.get("events"):
        return {
            "has_tracking": True,
            "order_id": order_id,
            "tracking_code": code,
            "carrier": track_res.get("carrier") or "Correios",
            "status": track_res.get("status") or "shipped",
            "delivered": track_res.get("delivered") or False,
            "events": track_res.get("events") or [],
            "correios_url": track_res.get("correios_url") or f"https://rastreamento.correios.com.br/app/index.php?codigo={code}",
        }

    created_dt = o.get("created_at") or o.get("paid_at") or now_iso()
    try:
        dt_obj = datetime.fromisoformat(created_dt.replace("Z", "+00:00"))
        d_str = dt_obj.strftime("%d/%m/%Y")
        t_str = dt_obj.strftime("%H:%M")
    except Exception:
        d_str = created_dt[:10]
        t_str = created_dt[11:16]

    return {
        "has_tracking": True,
        "order_id": order_id,
        "tracking_code": code,
        "carrier": "Correios",
        "status": "shipped",
        "delivered": False,
        "events": [
            {
                "status": "Etiqueta emitida",
                "date": d_str,
                "time": t_str,
                "location": "Unidade dos Correios",
                "description": "Aguardando postagem pelo remetente",
                "completed": True,
            }
        ],
        "correios_url": f"https://rastreamento.correios.com.br/app/index.php?codigo={code}",
    }

# ==================== ADMIN ORDERS ====================


def _parse_iso_dt_utc(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        raw = str(val).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _resolve_writeoff_hours(settings: Dict) -> tuple:
    """Retorna (hours, value, unit, human_label) a partir da configuracao."""
    unit = str(settings.get("pending_order_auto_writeoff_unit") or "hours").strip().lower()
    if unit not in ("hours", "days"):
        unit = "hours"
    try:
        val = float(settings.get("pending_order_auto_writeoff_value") or 0)
    except Exception:
        val = 0.0
    if val <= 0:
        try:
            hours = float(settings.get("pending_order_auto_writeoff_hours") or 72)
        except Exception:
            hours = 72.0
        val = round(hours / 24.0, 2) if unit == "days" else hours
    hours = round(val * 24.0, 2) if unit == "days" else round(val, 2)
    val_display = int(val) if float(val).is_integer() else val
    label = f"{val_display} {'dia' if val_display == 1 else 'dias'}" if unit == "days" else f"{val_display} {'hora' if val_display == 1 else 'horas'}"
    return hours, val, unit, label


async def _writeoff_single_order(
    db,
    order: Dict,
    actor: str = "auto",
    reason: Optional[str] = None,
) -> Dict:
    """Da baixa em um pedido com pagamento pendente, revertendo estoque, cashback, voucher, bonus e cupom."""
    order_id = order.get("order_id")
    if not order_id:
        raise ValueError("order_id invalido")

    if order.get("payment_status") == "paid" or order.get("order_status") in (
        "paid", "separating", "shipped", "available_for_pickup", "delivered"
    ):
        raise ValueError("Nao e possivel dar baixa em um pedido ja pago/processado")

    if order.get("written_off") or order.get("order_status") == "written_off":
        return {"already_written_off": True, "order": order}

    reverted = {
        "stock_restored": False,
        "cashback_reverted": 0.0,
        "voucher_reverted": 0.0,
        "warranty_bonuses_reverted": 0,
        "coupon_reverted": None,
    }

    # 1) Restaurar estoque (se ainda nao restaurado e produto controla estoque)
    if not order.get("stock_restored") and order.get("order_status") not in ("cancelled", "written_off"):
        for it in (order.get("items") or []):
            pid = it.get("product_id")
            qty = int(it.get("quantity") or 0)
            if pid and qty > 0:
                prod = await db.products.find_one({"product_id": pid}, {"manage_stock": 1})
                if not prod or prod.get("manage_stock", True):
                    await db.products.update_one({"product_id": pid}, {"$inc": {"stock": qty}})
                    reverted["stock_restored"] = True

    # 2) Estornar uso de cashback (cashback_usages)
    cb_uses = await db.cashback_usages.find({"order_id": order_id, "status": "applied"}).to_list(20)
    for cu in cb_uses:
        amt = float(cu.get("amount") or 0)
        await db.cashback_usages.update_one(
            {"_id": cu["_id"]},
            {"$set": {"status": "cancelled", "cancelled_at": now_iso(), "cancelled_reason": "order_writeoff"}},
        )
        if amt > 0 and cu.get("user_id"):
            await db.users.update_one(
                {"user_id": cu["user_id"]},
                {"$inc": {"cashback_used_total": -amt}},
            )
            reverted["cashback_reverted"] = round(reverted["cashback_reverted"] + amt, 2)

    # 3) Estornar voucher pre-pago (se debitado no checkout)
    voucher_used = float(order.get("voucher_used") or 0)
    if voucher_used > 0 and not order.get("voucher_restored") and order.get("user_id"):
        await db.users.update_one(
            {"user_id": order["user_id"]},
            {
                "$inc": {"voucher_balance": voucher_used},
                "$push": {
                    "voucher_history": {
                        "delta": voucher_used,
                        "source": "order_writeoff",
                        "order_id": order_id,
                        "at": now_iso(),
                    }
                },
            },
        )
        reverted["voucher_reverted"] = voucher_used

    # 4) Liberar bonus de garantia consumidos por este pedido
    wb_res = await db.warranty_bonuses.update_many(
        {"used_in_order_id": order_id, "status": "used"},
        {"$set": {"status": "claimed"}, "$unset": {"used_in_order_id": "", "used_at": ""}},
    )
    reverted["warranty_bonuses_reverted"] = wb_res.modified_count

    # 5) Reverter usage_count do cupom (se usado e ainda nao revertido)
    if order.get("coupon_code") and not order.get("coupon_reverted"):
        coupon = await db.coupons.find_one({"code": order["coupon_code"]})
        if coupon and (coupon.get("usage_count") or 0) > 0:
            await db.coupons.update_one(
                {"code": order["coupon_code"]},
                {"$inc": {"usage_count": -1}},
            )
            reverted["coupon_reverted"] = order["coupon_code"]

    # 6) Cancelar eventuais comissoes pendentes associadas
    await db.commissions.update_many(
        {"order_id": order_id, "status": {"$in": ["pending", "pending_enrollment"]}},
        {"$set": {"status": "cancelled", "cancelled_at": now_iso()}},
    )

    now_ts = now_iso()
    final_reason = (reason or "").strip() or (
        "Pagamento pendente expirado automaticamente" if actor == "auto" else "Baixa manual pelo administrador"
    )
    new_pay_status = order.get("payment_status")
    if new_pay_status in (None, "", "pending"):
        new_pay_status = "expired"

    await db.orders.update_one(
        {"order_id": order_id},
        {
            "$set": {
                "written_off": True,
                "written_off_at": now_ts,
                "written_off_by": actor,
                "written_off_mode": "auto" if actor == "auto" else "manual",
                "written_off_reason": final_reason,
                "previous_order_status": order.get("order_status") or "pending",
                "order_status": "written_off",
                "payment_status": new_pay_status,
                "stock_restored": True,
                "voucher_restored": bool(voucher_used > 0) or bool(order.get("voucher_restored")),
                "coupon_reverted": bool(order.get("coupon_code")) or bool(order.get("coupon_reverted")),
                "updated_at": now_ts,
            }
        },
    )
    updated = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    return {"already_written_off": False, "reverted": reverted, "order": updated}


async def process_auto_writeoff_pending_orders(
    db,
    force_run: bool = False,
    override_hours: Optional[float] = None,
    actor: str = "auto",
) -> Dict:
    """Varre pedidos com pagamento pendente acima do tempo configurado e realiza a baixa."""
    settings = await get_settings(db)
    enabled = bool(settings.get("pending_order_auto_writeoff_enabled", False))
    if not force_run and not enabled:
        return {"ran": False, "reason": "disabled", "written_off_count": 0, "order_ids": []}

    hours, val, unit, label = _resolve_writeoff_hours(settings)
    if override_hours is not None and override_hours > 0:
        hours = float(override_hours)
        label = f"{int(hours) if hours.is_integer() else hours} hora(s)"

    if hours <= 0:
        return {"ran": False, "reason": "invalid_timeout", "written_off_count": 0, "order_ids": []}

    cutoff_dt = datetime.now(timezone.utc) - timedelta(hours=hours)

    candidates = await db.orders.find(
        {
            "order_status": "pending",
            "payment_status": {"$ne": "paid"},
            "written_off": {"$ne": True},
        },
        {"_id": 0},
    ).to_list(2000)

    written_off_ids = []
    errors = []
    reason_text = (
        f"Baixa automática: pagamento pendente há mais de {label}"
        if actor == "auto"
        else f"Baixa em lote ({actor}): pagamento pendente há mais de {label}"
    )

    for order in candidates:
        created_dt = _parse_iso_dt_utc(order.get("created_at"))
        if not created_dt or created_dt > cutoff_dt:
            continue
        try:
            res = await _writeoff_single_order(db, order, actor=actor, reason=reason_text)
            if not res.get("already_written_off"):
                written_off_ids.append(order["order_id"])
        except Exception as e:
            logger.warning(f"Erro ao dar baixa no pedido {order.get('order_id')}: {e}")
            errors.append({"order_id": order.get("order_id"), "error": str(e)})

    now_ts = now_iso()
    await db.settings.update_one(
        {"_id": "global"},
        {
            "$set": {
                "pending_order_auto_writeoff_last_run": now_ts,
                "pending_order_auto_writeoff_last_count": len(written_off_ids),
            }
        },
        upsert=True,
    )

    return {
        "ran": True,
        "written_off_count": len(written_off_ids),
        "order_ids": written_off_ids,
        "errors": errors,
        "hours": hours,
        "label": label,
        "cutoff_iso": cutoff_dt.isoformat(),
        "ran_at": now_ts,
    }


@app.get("/api/admin/orders/auto-writeoff-config")
async def admin_get_auto_writeoff_config(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    s = await get_settings(db)
    hours, val, unit, label = _resolve_writeoff_hours(s)
    cutoff_dt = datetime.now(timezone.utc) - timedelta(hours=hours)

    # Conta quantos pedidos pendentes seriam baixados agora com a configuracao atual
    candidates = await db.orders.find(
        {"order_status": "pending", "payment_status": {"$ne": "paid"}, "written_off": {"$ne": True}},
        {"_id": 0, "created_at": 1},
    ).to_list(2000)
    eligible_now = 0
    for c in candidates:
        dt = _parse_iso_dt_utc(c.get("created_at"))
        if dt and dt <= cutoff_dt:
            eligible_now += 1

    return {
        "enabled": bool(s.get("pending_order_auto_writeoff_enabled", False)),
        "value": val,
        "unit": unit,
        "hours": hours,
        "label": label,
        "last_run": s.get("pending_order_auto_writeoff_last_run"),
        "last_count": int(s.get("pending_order_auto_writeoff_last_count") or 0),
        "eligible_now_count": eligible_now,
        "total_pending_count": len(candidates),
    }


@app.put("/api/admin/orders/auto-writeoff-config")
async def admin_update_auto_writeoff_config(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json()
    enabled = bool(body.get("enabled", False))
    unit = str(body.get("unit") or "hours").strip().lower()
    if unit not in ("hours", "days"):
        raise HTTPException(status_code=400, detail="Unidade invalida. Use 'hours' ou 'days'.")
    try:
        val = float(body.get("value") or 0)
    except Exception:
        val = 0.0
    if val < 1:
        raise HTTPException(status_code=400, detail="Informe um tempo minimo de pelo menos 1 hora/dia.")
    hours = round(val * 24.0, 2) if unit == "days" else round(val, 2)

    await db.settings.update_one(
        {"_id": "global"},
        {
            "$set": {
                "pending_order_auto_writeoff_enabled": enabled,
                "pending_order_auto_writeoff_value": int(val) if val.is_integer() else val,
                "pending_order_auto_writeoff_unit": unit,
                "pending_order_auto_writeoff_hours": hours,
                "updated_at": now_iso(),
            }
        },
        upsert=True,
    )
    return await admin_get_auto_writeoff_config(request, user)


@app.post("/api/admin/orders/auto-writeoff/run")
async def admin_run_auto_writeoff(request: Request, user: dict = Depends(require_admin())):
    """Executa imediatamente a baixa em lote de pedidos pendentes expirados conforme o tempo configurado."""
    db = request.app.db
    try:
        body = await request.json()
    except Exception:
        body = {}
    override_hours = body.get("override_hours") if isinstance(body, dict) else None
    actor = user.get("email") or user.get("user_id") or "admin"
    res = await process_auto_writeoff_pending_orders(
        db, force_run=True, override_hours=float(override_hours) if override_hours else None, actor=actor
    )
    return res


@app.post("/api/admin/orders/{order_id}/write-off")
async def admin_writeoff_order(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Da baixa manualmente em um pedido com pagamento pendente."""
    db = request.app.db
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    try:
        body = await request.json()
    except Exception:
        body = {}
    reason = (body.get("reason") or "").strip() if isinstance(body, dict) else ""
    actor = user.get("email") or user.get("user_id") or "admin"
    try:
        res = await _writeoff_single_order(db, order, actor=actor, reason=reason or None)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, **res}


@app.post("/api/admin/orders/{order_id}/restore-writeoff")
async def admin_restore_writeoff_order(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Restaura um pedido baixado de volta para a lista principal (como pendente)."""
    db = request.app.db
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    if not order.get("written_off") and order.get("order_status") != "written_off":
        raise HTTPException(status_code=400, detail="Este pedido nao esta baixado")

    prev_status = order.get("previous_order_status") or "pending"
    if prev_status == "written_off":
        prev_status = "pending"
    await db.orders.update_one(
        {"order_id": order_id},
        {
            "$set": {
                "written_off": False,
                "order_status": prev_status,
                "payment_status": "pending",
                "restored_from_writeoff_at": now_iso(),
                "restored_from_writeoff_by": user.get("email") or user.get("user_id"),
                "updated_at": now_iso(),
            }
        },
    )
    updated = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    return {"ok": True, "order": updated}


@app.get("/api/admin/orders")
async def admin_list_orders(request: Request, status: Optional[str] = None, search: Optional[str] = None, tenant: Optional[str] = None, missing_data: Optional[bool] = False, pickup: Optional[bool] = False, missing_nf: Optional[bool] = False, network_type: Optional[str] = None, written_off: Optional[bool] = False, page: int = 1, limit: int = 20, user: dict = Depends(require_admin())):
    db = request.app.db
    q = {}
    and_clauses = []

    # Separacao limpa: lista principal exclui pedidos baixados; tabela de baixados traz apenas eles
    if written_off or status == "written_off":
        and_clauses.append({"$or": [{"written_off": True}, {"order_status": "written_off"}]})
    else:
        and_clauses.append({"written_off": {"$ne": True}})
        and_clauses.append({"order_status": {"$ne": "written_off"}})
        if status:
            q["order_status"] = status

    if pickup:
        q["is_pickup"] = True
    # Iter 43: filtro por tenant (param ou header X-Tenant)
    selected_tenant = (tenant or request.headers.get("x-tenant") or "").strip().lower() or None
    tenant_base = {}
    if selected_tenant in {"oxxpharma", "pharmakon"}:
        q["tenant"] = selected_tenant
        tenant_base["tenant"] = selected_tenant
    if search:
        and_clauses.append({"$or": [
            {"order_id": {"$regex": search, "$options": "i"}},
            {"customer_name": {"$regex": search, "$options": "i"}},
            {"customer_email": {"$regex": search, "$options": "i"}},
        ]})
    # Iter 45: filtro de pedidos com dados fiscais/logisticos faltantes (CPF ou CEP).
    if missing_data:
        and_clauses.append({"$or": [
            {"customer_cpf_digits": {"$in": [None, ""]}},
            {"customer_cpf_digits": {"$exists": False}},
            {"shipping_address.zip_code": {"$in": [None, ""]}},
            {"shipping_address.zip_code": {"$not": {"$regex": r"\d{5}-?\d{3}"}}},
        ]})
    if missing_nf:
        and_clauses.append({"$or": [
            {"nf_meta": None},
            {"nf_meta": {"$exists": False}},
            {"nf_meta": {}}
        ]})
    if network_type:
        net_val = network_type.strip().lower()
        if net_val == "distributor":
            dist_uids = await db.users.distinct("user_id", {"$or": [{"network_type": {"$in": ["network_1", "network_2"]}}, {"networks": {"$in": ["network_1", "network_2"]}}]})
            q["user_id"] = {"$in": dist_uids}
        elif net_val == "customer":
            dist_uids = await db.users.distinct("user_id", {"$or": [{"network_type": {"$in": ["network_1", "network_2"]}}, {"networks": {"$in": ["network_1", "network_2"]}}]})
            q["user_id"] = {"$nin": dist_uids}
        elif net_val in {"network_1", "network_2"}:
            net_uids = await db.users.distinct("user_id", {"$or": [{"network_type": net_val}, {"networks": net_val}]})
            q["user_id"] = {"$in": net_uids}

    if and_clauses:
        q["$and"] = and_clauses

    sort_field = [("written_off_at", -1), ("created_at", -1)] if (written_off or status == "written_off") else [("created_at", -1)]
    total = await db.orders.count_documents(q)
    orders = await db.orders.find(q, {"_id": 0}).sort(sort_field).skip((page-1)*limit).limit(limit).to_list(limit)

    written_off_total = await db.orders.count_documents({
        **tenant_base,
        "$or": [{"written_off": True}, {"order_status": "written_off"}],
    })
    active_total = await db.orders.count_documents({
        **tenant_base,
        "written_off": {"$ne": True},
        "order_status": {"$ne": "written_off"},
    })

    # Enrich customer_cpf, customer_phone, and customer_network_type from user record
    uids = list({o.get("user_id") for o in orders if o.get("user_id")})
    if uids:
        u_list = await db.users.find({"user_id": {"$in": uids}}, {"_id": 0, "user_id": 1, "cpf": 1, "cpf_digits": 1, "phone": 1, "phone_digits": 1, "network_type": 1, "networks": 1}).to_list(len(uids))
        users_map = {u["user_id"]: u for u in u_list}
        for o in orders:
            u = users_map.get(o.get("user_id")) or {}
            if not o.get("customer_cpf") and not o.get("customer_cpf_digits"):
                if u.get("cpf"): o["customer_cpf"] = u["cpf"]
                elif u.get("cpf_digits"): o["customer_cpf_digits"] = u["cpf_digits"]
            if not o.get("customer_phone"):
                phone_val = u.get("phone") or u.get("phone_digits") or (o.get("shipping_address") or {}).get("phone") or (o.get("pickup_snapshot") or {}).get("phone") or ""
                if phone_val: o["customer_phone"] = phone_val
            o["customer_network_type"] = u.get("network_type") or "customer"
            o["customer_networks"] = u.get("networks") or [o["customer_network_type"]]
    else:
        for o in orders:
            o["customer_network_type"] = "customer"
            o["customer_networks"] = ["customer"]

    # Iter 68: enriquece itens de kit caso pedidos legados não tenham snapshotado is_kit
    pids_to_check = set()
    for o in orders:
        for it in o.get("items") or []:
            if not it.get("is_kit") and it.get("product_id"):
                pids_to_check.add(it["product_id"])
    if pids_to_check:
        kit_prods = await db.products.find(
            {"product_id": {"$in": list(pids_to_check)}, "is_kit": True},
            {"_id": 0, "product_id": 1, "is_kit": 1, "kit_items": 1}
        ).to_list(len(pids_to_check))
        kit_map = {p["product_id"]: p for p in kit_prods}
        for o in orders:
            for it in o.get("items") or []:
                if it.get("product_id") in kit_map:
                    it["is_kit"] = True
                    it["kit_items"] = kit_map[it["product_id"]].get("kit_items") or []

    return {
        "orders": orders,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
        "active_total": active_total,
        "written_off_total": written_off_total,
    }


@app.post("/api/admin/orders/backfill-missing-data")
async def admin_backfill_missing_orders(request: Request, user: dict = Depends(require_admin())):
    """Iter 45: varre TODOS os pedidos com CPF/CEP faltantes e tenta preencher
    automaticamente puxando dados de:
      1) cadastro do usuario (users.cpf, users.cpf_digits)
      2) addresses[] do usuario (default ou primeiro com CEP de 8 digitos)
      3) shipping_address de pedidos anteriores do mesmo user com CEP valido
    Retorna estatisticas e a lista do que ainda continua faltando (para correcao manual)."""
    db = request.app.db
    query_missing = {"$or": [
        {"customer_cpf_digits": {"$in": [None, ""]}},
        {"customer_cpf_digits": {"$exists": False}},
        {"shipping_address.zip_code": {"$in": [None, ""]}},
        {"shipping_address.zip_code": {"$not": {"$regex": r"\d{5}-?\d{3}"}}},
    ]}
    orders = await db.orders.find(query_missing, {"_id": 0}).to_list(length=None)

    def _fmt_cpf(d: str) -> str:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"

    def _fmt_zip(d: str) -> str:
        return f"{d[:5]}-{d[5:]}"

    def _valid_zip_in_addr(addr: dict) -> Optional[str]:
        if not addr:
            return None
        z = re.sub(r"\D", "", str(addr.get("zip_code") or ""))
        return _fmt_zip(z) if len(z) == 8 else None

    stats = {
        "total_scanned": len(orders),
        "filled_cpf": 0,
        "filled_cep": 0,
        "fully_fixed": 0,
        "still_missing": [],  # [{order_id, customer, gaps}]
        "cpf_sources": {"user": 0},
        "cep_sources": {"order_own": 0, "user_address": 0, "prior_order": 0},
    }

    # Cache user e ultimo endereco bom por user_id
    user_cache: Dict[str, dict] = {}
    prior_good_addr_cache: Dict[str, dict] = {}

    async def _get_user(uid: str) -> dict:
        if uid in user_cache:
            return user_cache[uid]
        u = await db.users.find_one({"user_id": uid}, {"_id": 0, "cpf": 1, "cpf_digits": 1, "addresses": 1, "name": 1}) or {}
        user_cache[uid] = u
        return u

    async def _prior_good_address(uid: str, exclude_order_id: str) -> Optional[dict]:
        if uid in prior_good_addr_cache:
            return prior_good_addr_cache[uid]
        cur = db.orders.find(
            {"user_id": uid, "order_id": {"$ne": exclude_order_id}, "shipping_address": {"$exists": True}},
            {"_id": 0, "shipping_address": 1},
        ).sort("created_at", -1).limit(20)
        found = None
        async for o in cur:
            addr = o.get("shipping_address") or {}
            if _valid_zip_in_addr(addr):
                found = addr
                break
        prior_good_addr_cache[uid] = found
        return found

    for o in orders:
        uid = o.get("user_id")
        patch = {}

        # ===== CPF =====
        current_cpf_digits = re.sub(r"\D", "", (o.get("customer_cpf_digits") or o.get("customer_cpf") or ""))
        if len(current_cpf_digits) < 11:
            u = await _get_user(uid) if uid else {}
            user_cpf = re.sub(r"\D", "", (u.get("cpf") or u.get("cpf_digits") or ""))
            if len(user_cpf) == 11:
                patch["customer_cpf"] = _fmt_cpf(user_cpf)
                patch["customer_cpf_digits"] = user_cpf
                stats["filled_cpf"] += 1
                stats["cpf_sources"]["user"] += 1

        # ===== CEP / endereco =====
        current_addr = dict(o.get("shipping_address") or {})
        if not _valid_zip_in_addr(current_addr):
            new_addr: Optional[dict] = None
            source: Optional[str] = None
            # 1) tentar reaproveitar campos do proprio endereco do pedido se houver outros campos preenchidos
            #    + buscar zip no user.addresses
            u = await _get_user(uid) if uid else {}
            user_addresses = u.get("addresses") or []
            # default primeiro, depois qualquer um com CEP valido
            chosen = next((a for a in user_addresses if a.get("is_default") and _valid_zip_in_addr(a)), None) \
                or next((a for a in user_addresses if _valid_zip_in_addr(a)), None)
            if chosen:
                # mescla: preserva campos preenchidos no pedido se existirem (ex: nome), mas sobrescreve com endereco bom
                new_addr = {**current_addr, **{k: v for k, v in chosen.items() if v}}
                new_addr["zip_code"] = _valid_zip_in_addr(chosen)
                source = "user_address"
            else:
                prior = await _prior_good_address(uid, o.get("order_id")) if uid else None
                if prior:
                    new_addr = {**current_addr, **{k: v for k, v in prior.items() if v}}
                    new_addr["zip_code"] = _valid_zip_in_addr(prior)
                    source = "prior_order"
            if new_addr:
                patch["shipping_address"] = new_addr
                stats["filled_cep"] += 1
                stats["cep_sources"][source] = stats["cep_sources"].get(source, 0) + 1

        if patch:
            patch["updated_at"] = now_iso()
            patch["data_fixed_by"] = user["user_id"]
            patch["data_fixed_at"] = now_iso()
            patch["data_fixed_source"] = "backfill"
            await db.orders.update_one({"order_id": o["order_id"]}, {"$set": patch})

        # Verifica se ainda esta faltando algo apos o patch
        merged = {**o, **patch}
        merged_addr = patch.get("shipping_address") or o.get("shipping_address") or {}
        cpf_after = re.sub(r"\D", "", (merged.get("customer_cpf_digits") or merged.get("customer_cpf") or ""))
        zip_after = _valid_zip_in_addr(merged_addr)
        if len(cpf_after) == 11 and zip_after and patch:
            stats["fully_fixed"] += 1
        if len(cpf_after) < 11 or not zip_after:
            stats["still_missing"].append({
                "order_id": o.get("order_id"),
                "customer_name": o.get("customer_name"),
                "customer_email": o.get("customer_email"),
                "missing_cpf": len(cpf_after) < 11,
                "missing_cep": not zip_after,
            })

    return stats


async def _build_order_maxx_items_status(db, order: dict) -> dict:
    """Retorna o status de pontuação Maxx item a item de um pedido."""
    order_id = order["order_id"]
    logs = await db.points_log.find({"order_id": order_id}, {"_id": 0}).to_list(500)
    logs_by_prod: Dict[str, List[dict]] = {}
    all_log_ids: List[str] = []
    for lg in logs:
        pid = lg.get("product_id")
        if pid:
            logs_by_prod.setdefault(pid, []).append(lg)
        if lg.get("log_id"):
            all_log_ids.append(lg["log_id"])

    # Último erro registrado em maxx_logs para cada point_log_id deste pedido
    error_by_log_id: Dict[str, dict] = {}
    if all_log_ids:
        m_logs = await db.maxx_logs.find(
            {"point_log_ids": {"$in": all_log_ids}, "success": False},
            {"_id": 0, "point_log_ids": 1, "error": 1, "status_code": 1, "created_at": 1},
        ).sort("created_at", -1).to_list(100)
        for ml in m_logs:
            for lid in (ml.get("point_log_ids") or []):
                if lid not in error_by_log_id:
                    error_by_log_id[lid] = ml

    item_pids = [it.get("product_id") for it in (order.get("items") or []) if it.get("product_id")]
    prods_map: Dict[str, dict] = {}
    if item_pids:
        async for p in db.products.find({"product_id": {"$in": item_pids}}, {"_id": 0, "product_id": 1, "points_value": 1}):
            prods_map[p["product_id"]] = p

    items_status: Dict[str, dict] = {}
    for it in (order.get("items") or []):
        pid = it.get("product_id")
        if not pid:
            continue
        qty = int(it.get("quantity") or 1)
        prod_doc = prods_map.get(pid) or {}
        pv_item = float(it.get("points_value") or 0)
        pv_prod = float(prod_doc.get("points_value") or 0)
        pv = pv_item if pv_item > 0 else pv_prod
        expected_total = round(pv * qty, 2)

        p_logs = logs_by_prod.get(pid) or []
        sent_logs = [l for l in p_logs if l.get("sent_to_maxx") or l.get("applied_externally")]
        sent_at_vals = [l.get("sent_to_maxx_at") or l.get("applied_at") for l in sent_logs if (l.get("sent_to_maxx_at") or l.get("applied_at"))]
        last_sent_at = max(sent_at_vals) if sent_at_vals else None

        last_err = None
        for l in p_logs:
            if l.get("log_id") in error_by_log_id:
                err_doc = error_by_log_id[l["log_id"]]
                last_err = err_doc.get("error") or (f"HTTP {err_doc.get('status_code')}" if err_doc.get("status_code") else None)
                break

        logged_points_total = sum(float(l.get("points_total") or 0) for l in p_logs if l.get("source") != "team1_indicated")
        effective_points = round(logged_points_total, 2) if logged_points_total > 0 else expected_total

        items_status[pid] = {
            "product_id": pid,
            "points_per_unit": pv,
            "points_total": effective_points,
            "has_points": effective_points > 0,
            "has_logs": len(p_logs) > 0,
            "sent_to_maxx": len(sent_logs) > 0,
            "sent_at": last_sent_at,
            "logs_count": len(p_logs),
            "sent_logs_count": len(sent_logs),
            "last_error": last_err,
            "recipients": [
                {
                    "log_id": l.get("log_id"),
                    "user_name": l.get("user_name"),
                    "external_id": l.get("user_external_id"),
                    "points_total": float(l.get("points_total") or 0),
                    "source": l.get("source") or "buyer",
                    "sent_to_maxx": bool(l.get("sent_to_maxx") or l.get("applied_externally")),
                    "sent_at": l.get("sent_to_maxx_at") or l.get("applied_at"),
                }
                for l in p_logs
            ],
        }

    cfg = await maxx_service.get_config(db)
    return {
        "ok": True,
        "order_id": order_id,
        "maxx_enabled": bool(cfg.get("maxx_enabled")),
        "skip_points": bool(order.get("skip_points")),
        "skip_maxx_sync": bool(order.get("skip_maxx_sync")),
        "items_status": items_status,
    }


@app.get("/api/admin/orders/{order_id}/maxx-points")
async def admin_get_order_maxx_points(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Consulta o status de envio de pontuação Maxx para cada produto do pedido."""
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido não encontrado")
    return await _build_order_maxx_items_status(db, o)


@app.post("/api/admin/orders/{order_id}/items/{product_id}/resend-maxx")
async def admin_resend_item_maxx_points(
    request: Request,
    order_id: str,
    product_id: str,
    user: dict = Depends(require_admin()),
):
    """Envia ou reenvia para a integração Maxx a pontuação referente APENAS a um produto específico do pedido."""
    db = request.app.db
    body = {}
    try:
        body = await request.json() or {}
    except Exception:
        body = {}
    confirm_already_sent = bool(body.get("confirm_already_sent"))

    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido não encontrado")

    matching_items = [it for it in (o.get("items") or []) if it.get("product_id") == product_id]
    if not matching_items:
        raise HTTPException(status_code=404, detail="Produto não encontrado neste pedido")

    cfg = await maxx_service.get_config(db)
    if not cfg.get("maxx_enabled"):
        raise HTTPException(status_code=400, detail="A integração com a Maxx está desabilitada nas configurações.")
    if not (cfg.get("maxx_api_url") or "").strip():
        raise HTTPException(status_code=400, detail="URL da API Maxx não configurada.")

    target_logs = await db.points_log.find(
        {"order_id": order_id, "product_id": product_id},
        {"_id": 0},
    ).to_list(100)

    # Se ainda não existem logs de pontos para este produto neste pedido, gera apenas para ele
    if not target_logs:
        prod_doc = await db.products.find_one({"product_id": product_id}, {"_id": 0, "points_value": 1}) or {}
        order_user = await db.users.find_one({"user_id": o["user_id"]}, {"_id": 0, "password_hash": 0})
        if not order_user:
            raise HTTPException(status_code=404, detail="Cliente do pedido não encontrado")

        _order_tenant = o.get("tenant") or tenant_service.DEFAULT_TENANT
        new_logs = []
        for it in matching_items:
            pv = float(it.get("points_value") or prod_doc.get("points_value") or 0)
            if pv <= 0:
                continue
            qty = int(it.get("quantity") or 1)
            total_points = round(pv * qty, 2)
            new_logs.append({
                "log_id": gen_id("pts_"),
                "user_id": order_user["user_id"],
                "user_name": order_user.get("name"),
                "user_email": order_user.get("email"),
                "user_external_id": order_user.get("external_id"),
                "order_id": order_id,
                "product_id": product_id,
                "product_name": it.get("name"),
                "quantity": qty,
                "points_per_unit": pv,
                "points_total": total_points,
                "registered_at": now_iso(),
                "applied_externally": False,
                "tenant": _order_tenant,
            })

        sponsor_id = order_user.get("sponsor_id")
        if new_logs and sponsor_id:
            sponsor = await db.users.find_one({"user_id": sponsor_id}, {"_id": 0, "password_hash": 0})
            if sponsor and sponsor.get("network_type") == NETWORK_1:
                for it in matching_items:
                    pv = float(it.get("points_value") or prod_doc.get("points_value") or 0)
                    if pv <= 0:
                        continue
                    qty = int(it.get("quantity") or 1)
                    total_points = round(pv * qty, 2)
                    new_logs.append({
                        "log_id": gen_id("pts_"),
                        "user_id": sponsor["user_id"],
                        "user_name": sponsor.get("name"),
                        "user_email": sponsor.get("email"),
                        "user_external_id": sponsor.get("external_id"),
                        "order_id": order_id,
                        "product_id": product_id,
                        "product_name": it.get("name"),
                        "quantity": qty,
                        "points_per_unit": pv,
                        "points_total": total_points,
                        "registered_at": now_iso(),
                        "applied_externally": False,
                        "source": "team1_indicated",
                        "indicated_user_id": order_user["user_id"],
                        "indicated_user_name": order_user.get("name"),
                        "tenant": _order_tenant,
                    })

        if not new_logs:
            raise HTTPException(status_code=400, detail="Este produto não possui pontuação configurada (0 pts).")

        await db.points_log.insert_many(new_logs)
        target_logs = new_logs
    else:
        already_sent = any(l.get("sent_to_maxx") or l.get("applied_externally") for l in target_logs)
        if already_sent and not confirm_already_sent:
            raise HTTPException(
                status_code=409,
                detail="A pontuação deste produto já foi enviada para a Maxx. Confirme para reenviar.",
            )

    res = await maxx_service.send_points(db, target_logs, kind="manual_item_resend")
    if res.get("success"):
        log_ids = [l["log_id"] for l in target_logs if l.get("log_id")]
        if log_ids:
            await db.points_log.update_many(
                {"log_id": {"$in": log_ids}},
                {
                    "$set": {"last_manual_resend_at": now_iso(), "last_manual_resend_by": user.get("email")},
                    "$inc": {"manual_resend_count": 1},
                },
            )

    refreshed = await _build_order_maxx_items_status(db, o)
    return {
        "ok": bool(res.get("success")),
        "success": bool(res.get("success")),
        "sent_count": res.get("sent_count", 0),
        "status_code": res.get("status_code"),
        "error": res.get("error"),
        "item_status": refreshed["items_status"].get(product_id),
    }


@app.post("/api/admin/orders/{order_id}/resend-invoice")
async def admin_resend_invoice_email(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Iter 46: reenvia o e-mail de fatura detalhada (mesmo template
    'invoice_admin_paid' disparado quando o pedido vira pago) para o destinatario
    configurado em 'order_invoice_email_to'. Permite opcionalmente sobrescrever
    o destinatario via body {"to": "outro@email.com"}."""
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    order_user = await db.users.find_one({"user_id": o.get("user_id")}, {"_id": 0, "password_hash": 0}) or {}
    body = {}
    try:
        body = await request.json() or {}
    except Exception:
        body = {}
    override_to = (body.get("to") or "").strip()
    if override_to:
        # Trocamos temporariamente o destinatario salvo nas settings antes de chamar
        # a funcao existente (que ja sabe montar SKU/EAN/endereco/CPF perfeitamente).
        s = await get_settings(db)
        original = s.get("order_invoice_email_to") or ""
        await db.settings.update_one({"_id": "global"}, {"$set": {"order_invoice_email_to": override_to}}, upsert=True)
        try:
            await _send_admin_invoice_if_configured(db, o, order_user)
        finally:
            await db.settings.update_one({"_id": "global"}, {"$set": {"order_invoice_email_to": original}}, upsert=True)
    else:
        s = await get_settings(db)
        to_addr = (s.get("order_invoice_email_to") or "").strip()
        if not to_addr:
            raise HTTPException(
                status_code=400,
                detail="Defina o e-mail de faturamento em Configuracoes > E-mails (campo 'order_invoice_email_to') antes de reenviar.",
            )
        await _send_admin_invoice_if_configured(db, o, order_user)
    return {"ok": True, "sent_to": override_to or (await get_settings(db)).get("order_invoice_email_to")}


@app.put("/api/admin/orders/{order_id}/fix-missing")
async def admin_fix_order_missing(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Iter 45: permite ao admin completar CPF e/ou endereco de pedidos legados
    que vieram sem dados fiscais/logisticos. Tambem replica para o user master se solicitado."""
    db = request.app.db
    body = await request.json() or {}
    o = await db.orders.find_one({"order_id": order_id})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    patch = {}
    # CPF
    cpf_raw = (body.get("customer_cpf") or "").strip()
    if cpf_raw:
        digits = re.sub(r"\D", "", cpf_raw)
        if len(digits) != 11:
            raise HTTPException(status_code=400, detail="CPF deve ter 11 digitos")
        patch["customer_cpf"] = f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
        patch["customer_cpf_digits"] = digits
        if body.get("propagate_to_user"):
            await db.users.update_one(
                {"user_id": o.get("user_id")},
                {"$set": {"cpf": patch["customer_cpf"], "cpf_digits": digits}},
            )
    # Endereco (campo a campo dentro de shipping_address)
    addr_patch = body.get("shipping_address") or {}
    if addr_patch:
        current = dict(o.get("shipping_address") or {})
        for k in ("street", "number", "complement", "neighborhood", "city", "state", "zip_code", "name"):
            v = addr_patch.get(k)
            if v is not None and str(v).strip():
                current[k] = str(v).strip()
        # Valida CEP final
        zip_digits = re.sub(r"\D", "", str(current.get("zip_code") or ""))
        if zip_digits:
            if len(zip_digits) != 8:
                raise HTTPException(status_code=400, detail="CEP deve ter 8 digitos")
            current["zip_code"] = f"{zip_digits[:5]}-{zip_digits[5:]}"
        patch["shipping_address"] = current
    if not patch:
        raise HTTPException(status_code=400, detail="Nada a atualizar")
    patch["updated_at"] = now_iso()
    patch["data_fixed_by"] = user["user_id"]
    patch["data_fixed_at"] = now_iso()
    await db.orders.update_one({"order_id": order_id}, {"$set": patch})
    return await db.orders.find_one({"order_id": order_id}, {"_id": 0})


@app.put("/api/admin/orders/{order_id}/status")
async def admin_update_order_status(request: Request, order_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json()
    status = body.get("status")
    tracking_code = body.get("tracking_code")
    if not status:
        raise HTTPException(status_code=400, detail="Status obrigatorio")
    o = await db.orders.find_one({"order_id": order_id})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    update = {"order_status": status, "updated_at": now_iso()}
    if status == "paid":
        update["payment_status"] = "paid"
        update["paid_at"] = now_iso()
        # Auto-emitir nota de faturamento na 1a vez que pedido for marcado como pago
        if not o.get("invoice_number"):
            inv = await issue_invoice(db, o)
            update["invoice_number"] = inv["number"]
            update["invoice_issued_at"] = inv["issued_at"]
    elif status == "shipped":
        update["shipped_at"] = now_iso()
        if tracking_code:
            update["tracking_code"] = tracking_code
    elif status == "delivered":
        update["delivered_at"] = now_iso()
    elif status == "cancelled":
        update["cancelled_at"] = now_iso()
        # Restore stock (apenas produtos com controle de estoque ativo)
        for item in o.get("items", []):
            prod = await db.products.find_one({"product_id": item["product_id"]}, {"manage_stock": 1})
            if not prod or prod.get("manage_stock", True):
                await db.products.update_one({"product_id": item["product_id"]}, {"$inc": {"stock": item["quantity"]}})
    await db.orders.update_one({"order_id": order_id}, {"$set": update})
    # Iter 42c+d: comissoes NAO transitam mais para "paid" automaticamente.
    # Iter 42d: AO marcar pedido como "paid" pela primeira vez, criamos as comissoes
    # (status pending|pending_enrollment). Admin aprova manualmente em
    # /backoffice/comissoes-por-geracao.
    if status == "paid":
        await _create_commissions_for_paid_order(db, order_id)
        # Registra pontos
        await register_points_from_order(db, order_id)
    elif status == "cancelled":
        await db.commissions.update_many(
            {"order_id": order_id, "status": {"$in": ["pending", "paid"]}},
            {"$set": {"status": "cancelled"}},
        )
        # Iter 67: estorna cashback_usage se o pedido usou cashback
        cb_uses = await db.cashback_usages.find({"order_id": order_id, "status": "applied"}).to_list(10)
        for cu in cb_uses:
            await db.cashback_usages.update_one(
                {"_id": cu["_id"]},
                {"$set": {"status": "cancelled", "cancelled_at": now_iso()}},
            )
            await db.users.update_one(
                {"user_id": cu["user_id"]},
                {"$inc": {"cashback_used_total": -float(cu.get("amount") or 0)}}
            )
    final = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    # Gatilhos de email
    order_user = await db.users.find_one({"user_id": final.get("user_id")}, {"_id": 0, "password_hash": 0}) if final else None
    if final and order_user and order_user.get("email"):
        ctx = order_ctx(final, order_user)
        slug_map = {"paid": "order_paid", "shipped": "order_shipped", "delivered": "order_delivered"}
        slug = slug_map.get(status)
        if slug:
            asyncio.create_task(email_service.trigger(db, slug, order_user["email"], ctx))
    # Fatura detalhada para email configurado (apenas quando vira 'paid')
    if status == "paid" and final and order_user:
        asyncio.create_task(_send_admin_invoice_if_configured(db, final, order_user))
    return final

async def _send_admin_invoice_if_configured(db, order, order_user):
    """Envia copia da fatura detalhada para o email configurado em site_settings.
    Acionado quando order vira 'paid' (status de pagamento confirmado).
    """
    try:
        # BUGFIX Iter 38: a chave 'order_invoice_email_to' eh salva em settings {_id: "global"}
        # via PUT /api/admin/settings. _get_site_settings le de {_id: "site"} (aparencia/loja),
        # portanto nunca via a config. Usamos get_settings(db) para ler o doc global.
        s = await get_settings(db)
        to_addr = (s.get("order_invoice_email_to") or "").strip()
        if not to_addr:
            return
        ctx = order_ctx(order, order_user)
        # Pre-renderiza HTML com items, endereco, totais (o render_template nao suporta loops)
        items = order.get("items") or []
        # Iter 46/68: enriquece SKU/EAN e dados de Kit para pedidos legados
        prod_ids = [it.get("product_id") for it in items if it.get("product_id")]
        prod_info_lookup: dict = {}
        if prod_ids:
            cur = db.products.find({"product_id": {"$in": prod_ids}}, {"_id": 0, "product_id": 1, "sku": 1, "ean": 1, "is_kit": 1, "kit_items": 1})
            async for p in cur:
                prod_info_lookup[p["product_id"]] = p
        items_rows = []
        for it in items:
            qty = int(it.get("quantity") or 1)
            unit = float(it.get("price") or 0)
            total = float(it.get("total") or (qty * unit))
            is_kit = bool(it.get("is_kit") or (prod_info_lookup.get(it.get("product_id"), {}).get("is_kit")))
            kit_items = it.get("kit_items") or prod_info_lookup.get(it.get("product_id"), {}).get("kit_items") or []

            # Iter 43/46/68: SKU + EAN + Kit
            sku = (it.get("sku") or "").strip()
            ean = (it.get("ean") or "").strip()
            if (not sku or not ean) and it.get("product_id") in prod_info_lookup:
                sku = sku or prod_info_lookup[it["product_id"]].get("sku") or ""
                ean = ean or prod_info_lookup[it["product_id"]].get("ean") or ""

            if is_kit and kit_items:
                sku_cell = f"<span style='background:#ffedd5;color:#9a3412;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:bold;'>KIT ({len(kit_items)} itens)</span>"
                if sku:
                    sku_cell += f"<br><span style='font-size:10px;color:#666;'>{sku}</span>"
            else:
                sku_cell = sku or "—"

            ean_html = f"<br><span style='color:#999;font-size:10px;'>EAN: {ean}</span>" if ean else ""
            name_cell = (it.get('name') or it.get('product_name') or '')[:80]
            var_lbl_email = (it.get("variation_label") or "").strip()
            if var_lbl_email:
                name_cell += f"<br><span style='display:inline-block;margin-top:3px;padding:2px 6px;border-radius:4px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:bold;'>{var_lbl_email}</span>"

            if is_kit and kit_items:
                kit_lines = []
                for ki in kit_items:
                    k_qty = int(ki.get("quantity") or 1) * qty
                    k_name = ki.get("name") or "Item"
                    k_sku = ki.get("sku") or "S/N"
                    kit_lines.append(
                        f"<div style='font-size:11px;color:#7c2d12;margin:2px 0;'>"
                        f"&bull; <strong>{k_qty}x</strong> {k_name} "
                        f"<span style='font-family:monospace;background:#ffedd5;padding:1px 4px;border-radius:3px;'>SKU: {k_sku}</span>"
                        f"</div>"
                    )
                name_cell += (
                    f"<div style='margin-top:6px;padding:6px 8px;background:#fff7ed;border-left:3px solid #f97316;border-radius:4px;text-align:left;'>"
                    f"<div style='font-size:10px;font-weight:bold;color:#9a3412;text-transform:uppercase;'>&#128230; Composição do Kit para Separação:</div>"
                    + "".join(kit_lines) +
                    f"</div>"
                )

            items_rows.append(
                f"<tr>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #EEE;'>{name_cell}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #EEE;font-family:monospace;font-size:12px;color:#222;white-space:nowrap;'>{sku_cell}{ean_html}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #EEE;text-align:center;'>{qty}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #EEE;text-align:right;'>R$ {unit:.2f}</td>"
                f"<td style='padding:6px 8px;border-bottom:1px solid #EEE;text-align:right;font-weight:bold;'>R$ {total:.2f}</td>"
                f"</tr>"
            )
        items_table = (
            "<table width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse;font-size:13px;'>"
            "<thead><tr style='background:#F7F7F7;'>"
            "<th style='padding:6px 8px;text-align:left;'>Produto</th>"
            "<th style='padding:6px 8px;text-align:left;'>SKU</th>"
            "<th style='padding:6px 8px;text-align:center;'>Qtd</th>"
            "<th style='padding:6px 8px;text-align:right;'>Unit.</th>"
            "<th style='padding:6px 8px;text-align:right;'>Total</th>"
            "</tr></thead><tbody>" + "".join(items_rows) + "</tbody></table>"
        )
        addr = order.get("shipping_address") or {}
        # Iter 45: usa CEP do snapshot direto; valida e formata por seguranca
        zip_digits = re.sub(r"\D", "", str(addr.get('zip_code') or ''))
        zip_fmt = f"{zip_digits[:5]}-{zip_digits[5:]}" if len(zip_digits) == 8 else (addr.get('zip_code') or '— CEP nao informado —')
        cpf_snapshot = order.get("customer_cpf") or order_user.get("cpf") or ""
        cpf_line = f"CPF: {cpf_snapshot}<br>" if cpf_snapshot else ""
        # Iter 47: bloco especial para Retirada no Local
        if order.get("is_pickup"):
            pk = order.get("pickup_snapshot") or {}
            extra_lines = []
            if pk.get("hours"):
                extra_lines.append(f"<div style='font-size:13px;'><strong>Horario:</strong> {pk['hours']}</div>")
            if pk.get("phone"):
                extra_lines.append(f"<div style='font-size:13px;'><strong>Telefone:</strong> {pk['phone']}</div>")
            if pk.get("instructions"):
                extra_lines.append(f"<div style='font-size:12px;color:#666;font-style:italic;'>{pk['instructions']}</div>")
            address_html = (
                "<div style='background:#FFF4E6;border:2px solid #F59E0B;border-radius:8px;padding:14px;'>"
                "<div style='color:#B45309;font-weight:900;font-size:14px;margin-bottom:8px;'>"
                "&#127978; RETIRADA NO LOCAL"
                "</div>"
                f"<div><strong>Cliente:</strong> {addr.get('name') or order_user.get('name') or ''}</div>"
                f"<div>{cpf_line.replace('<br>', '')}</div>"
                f"<div style='margin-top:6px;font-weight:bold;'>{pk.get('address') or addr.get('street') or ''}</div>"
                + "".join(extra_lines) +
                "<div style='margin-top:10px;padding-top:10px;border-top:1px solid #FCD34D;font-size:12px;color:#92400E;'>"
                "<strong>Importante:</strong> apresente esta fatura no ato da retirada."
                "</div>"
                "</div>"
            )
        else:
            address_html = (
                f"{addr.get('name') or order_user.get('name') or ''}<br>"
                f"{cpf_line}"
                f"{addr.get('street') or ''}, {addr.get('number') or ''} {addr.get('complement') or ''}<br>"
                f"{addr.get('neighborhood') or ''} - {addr.get('city') or ''}/{addr.get('state') or ''}<br>"
                f"CEP {zip_fmt}"
            )
        ctx["invoice"] = {
            "items_table_html": items_table,
            "address_html": address_html,
            "subtotal_fmt": f"R$ {float(order.get('subtotal') or 0):.2f}",
            "shipping_fmt": f"R$ {float(order.get('shipping_cost') or 0):.2f}",
            "discount_fmt": f"R$ {float(order.get('discount_amount') or 0):.2f}",
            "total_fmt": f"R$ {float(order.get('total') or 0):.2f}",
            "shipping_service": order.get("shipping_service_name") or "-",
            "shipping_carrier": order.get("shipping_carrier") or "-",
            "payment_method": (order.get("payment_method") or "-").upper(),
            "paid_at_fmt": (order.get("paid_at") or "")[:19].replace("T", " "),
            "invoice_number": order.get("invoice_number") or "-",
            "coupon_code": order.get("coupon_code") or "-",
        }
        await email_service.trigger(db, "invoice_admin_paid", to_addr, ctx, meta={"order_id": order.get("order_id")})
    except Exception as e:
        logger.warning(f"Falha enviando fatura admin: {e}")


@app.delete("/api/admin/orders/{order_id}")
async def admin_delete_order(
    request: Request,
    order_id: str,
    restore_stock: bool = True,
    user: dict = Depends(require_admin()),
):
    """Delecao em cascata de um pedido (util para limpeza de testes).

    Remove:
      - o pedido (`orders`)
      - comissoes associadas (`commissions`)
      - pontos associados (`points_log`)
      - logs de webhook de pagamento (`payment_webhook_logs`)
      - logs de webhook MMN/Maxx (`webhook_logs`)
    Reverte:
      - estoque dos produtos do pedido (se `restore_stock=true`, default true)
      - usage_count do cupom (se o pedido usou cupom)
    """
    db = request.app.db
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")

    summary = {
        "order_id": order_id,
        "commissions_deleted": 0,
        "points_deleted": 0,
        "payment_webhook_logs_deleted": 0,
        "webhook_logs_deleted": 0,
        "stock_restored": False,
        "coupon_reverted": None,
    }

    # 1) Comissoes geradas pelo pedido
    r = await db.commissions.delete_many({"order_id": order_id})
    summary["commissions_deleted"] = r.deleted_count

    # 2) Pontos gerados
    r = await db.points_log.delete_many({"order_id": order_id})
    summary["points_deleted"] = r.deleted_count

    # 3) Logs de webhooks
    r = await db.payment_webhook_logs.delete_many(
        {"$or": [{"order_id": order_id}, {"external_reference": order_id}]}
    )
    summary["payment_webhook_logs_deleted"] = r.deleted_count

    r = await db.webhook_logs.delete_many({"order_id": order_id})
    summary["webhook_logs_deleted"] = r.deleted_count

    # 4) Reverter estoque (apenas se pedido tinha items abatidos e admin pediu)
    if restore_stock and order.get("items"):
        # Se o pedido ja foi cancelado ou baixado antes, o estoque ja foi restaurado;
        # evitamos dupla restauracao checando o status e a flag stock_restored.
        if order.get("order_status") not in ("cancelled", "written_off") and not order.get("stock_restored"):
            for it in order["items"]:
                prod = await db.products.find_one({"product_id": it["product_id"]}, {"manage_stock": 1})
                if not prod or prod.get("manage_stock", True):
                    await db.products.update_one(
                        {"product_id": it["product_id"]},
                        {"$inc": {"stock": int(it.get("quantity", 0))}},
                    )
            summary["stock_restored"] = True

    # 5) Reverter usage_count do cupom (se o pedido usou e ainda nao foi revertido)
    if order.get("coupon_code") and not order.get("coupon_reverted"):
        coupon = await db.coupons.find_one({"code": order["coupon_code"]})
        if coupon and (coupon.get("usage_count") or 0) > 0:
            await db.coupons.update_one(
                {"code": order["coupon_code"]},
                {"$inc": {"usage_count": -1}},
            )
            summary["coupon_reverted"] = order["coupon_code"]

    # 6) Deleta o pedido
    await db.orders.delete_one({"order_id": order_id})

    logger.info(f"Admin {user['user_id']} deletou pedido {order_id}: {summary}")
    return {"ok": True, "summary": summary}


# ==================== ADMIN ORDER NF (Nota Fiscal) — Iter 55 ====================

class OrderNfIn(BaseModel):
    data: str  # data URL: "data:application/pdf;base64,..." ou XML/imagem
    name: Optional[str] = None


def _parse_data_url(data_url: str) -> Dict:
    """Extrai mime, tamanho e base64 do data URL. Levanta HTTPException se invalido."""
    if not data_url or not data_url.startswith("data:"):
        raise HTTPException(status_code=400, detail="Formato invalido (envie data URL: data:<mime>;base64,<payload>)")
    try:
        header, payload = data_url.split(",", 1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Data URL malformado")
    mime = "application/octet-stream"
    if ";" in header:
        mime = header[5:].split(";")[0] or mime
    # Estima tamanho em bytes (base64 -> ~3/4)
    est_bytes = int(len(payload) * 3 / 4)
    max_size = 8 * 1024 * 1024  # 8 MB
    if est_bytes > max_size:
        raise HTTPException(status_code=400, detail=f"Arquivo muito grande ({round(est_bytes/1024/1024, 1)} MB). Limite: 8 MB")
    return {"mime": mime, "size": est_bytes}


@app.post("/api/admin/orders/{order_id}/nf")
async def admin_upload_order_nf(request: Request, order_id: str, body: OrderNfIn, user: dict = Depends(require_admin())):
    """Anexa (ou substitui) a Nota Fiscal de um pedido. Aceita PDF, XML, JPG, PNG.
    Guarda historico de substituicoes (audit trail: quem/quando)."""
    db = request.app.db
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0, "order_id": 1, "nf_meta": 1})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    info = _parse_data_url(body.data)
    now = now_iso()
    name = (body.name or "").strip() or f"nf_{order_id[-8:].upper()}"
    meta = {
        "name": name,
        "mime": info["mime"],
        "size": info["size"],
        "uploaded_by": user["user_id"],
        "uploaded_by_name": user.get("name") or user.get("email"),
        "uploaded_at": now,
    }
    # Historico: preserva metadata da anterior no `nf_history` do pedido
    prev = order.get("nf_meta")
    history_entry = None
    if prev:
        history_entry = {**prev, "replaced_at": now, "replaced_by": user["user_id"], "replaced_by_name": user.get("name") or user.get("email")}
    # Persiste arquivo em coleccao separada (mantem o doc do pedido leve)
    await db.orders_nf.update_one(
        {"order_id": order_id},
        {"$set": {"order_id": order_id, "data_url": body.data, **meta}},
        upsert=True,
    )
    upd: Dict = {"nf_meta": meta}
    order_update = {"$set": upd}
    if history_entry:
        order_update["$push"] = {"nf_history": history_entry}
    await db.orders.update_one({"order_id": order_id}, order_update)
    logger.info(f"Admin {user['user_id']} anexou NF em {order_id} ({name}, {info['mime']}, {info['size']}b)")
    return {"success": True, "order_id": order_id, "nf_meta": meta}


@app.get("/api/admin/orders/{order_id}/nf")
async def admin_get_order_nf(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Retorna o data URL da NF + metadata (para download no browser)."""
    db = request.app.db
    doc = await db.orders_nf.find_one({"order_id": order_id}, {"_id": 0})
    if not doc:
        # Fallback: se tiver XML da Opery gravado no pedido, gera o DANFE PDF sob demanda
        order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
        if order and order.get("opery_nf_xml"):
            import opery_nf
            pdf_bytes = opery_nf.render_danfe_pdf(order["opery_nf_xml"])
            if pdf_bytes:
                import base64
                b64 = base64.b64encode(pdf_bytes).decode("utf-8")
                data_url = f"data:application/pdf;base64,{b64}"
                nf_num = order.get("opery_nf_number") or order_id[-8:].upper()
                nf_name = f"DANFE_{nf_num}.pdf"
                now = now_iso()
                meta = {
                    "name": nf_name,
                    "mime": "application/pdf",
                    "size": len(pdf_bytes),
                    "uploaded_by": "opery_integration",
                    "uploaded_by_name": "Integração Opery (Automático)",
                    "uploaded_at": now,
                    "source": "opery"
                }
                doc = {"order_id": order_id, "data_url": data_url, **meta}
                try:
                    await db.orders_nf.update_one({"order_id": order_id}, {"$set": doc}, upsert=True)
                    await db.orders.update_one({"order_id": order_id}, {"$set": {"nf_meta": meta}})
                except Exception as e:
                    logger.warning(f"admin_get_order_nf: erro ao persistir doc: {e}")
                return doc
        raise HTTPException(status_code=404, detail="NF nao encontrada")
    return doc


@app.delete("/api/admin/orders/{order_id}/nf")
async def admin_delete_order_nf(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Remove a NF anexada de um pedido (mantem metadata no historico)."""
    db = request.app.db
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0, "nf_meta": 1})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    prev = order.get("nf_meta")
    if not prev:
        raise HTTPException(status_code=404, detail="Pedido nao tem NF anexada")
    now = now_iso()
    await db.orders_nf.delete_one({"order_id": order_id})
    await db.orders.update_one(
        {"order_id": order_id},
        {"$unset": {"nf_meta": ""}, "$push": {"nf_history": {**prev, "deleted_at": now, "deleted_by": user["user_id"], "deleted_by_name": user.get("name") or user.get("email")}}},
    )
    logger.info(f"Admin {user['user_id']} removeu NF de {order_id}")
    return {"success": True, "order_id": order_id}


# ==================== ADMIN PDV / MANUAL ORDER (Iter 53) ====================

class PDVAddressIn(BaseModel):
    label: Optional[str] = "Balcão"
    name: Optional[str] = ""
    street: str = ""
    number: str = ""
    complement: str = ""
    neighborhood: str = ""
    city: str = ""
    state: str = ""
    zip_code: str = ""


class PDVCustomerIn(BaseModel):
    name: str = ""
    email: str = ""
    cpf: str = ""
    phone: str = ""
    address: Optional[PDVAddressIn] = None


class PDVItemIn(BaseModel):
    product_id: str
    quantity: int
    unit_price: Optional[float] = None
    # `tier_key` opcional: identifica qual pricing_tier aplicar. Formato:
    #   'base'                        -> preco base
    #   'tier:<index>'                -> pricing_tiers[index]
    #   'custom'                      -> respeita unit_price
    tier_key: Optional[str] = None


class PDVShippingIn(BaseModel):
    mode: str = "value"  # 'value' | 'free' | 'pickup'
    value: Optional[float] = 0.0
    service_name: Optional[str] = None
    carrier: Optional[str] = None


class PDVPaymentIn(BaseModel):
    method: str  # 'card' | 'card_installments' | 'pix'
    installments: Optional[int] = None
    notes: Optional[str] = ""


class PDVOrderIn(BaseModel):
    user_id: Optional[str] = None
    customer: Optional[PDVCustomerIn] = None
    items: List[PDVItemIn]
    shipping: PDVShippingIn
    payment: PDVPaymentIn
    order_notes: Optional[str] = ""
    skip_maxx_sync: bool = False
    skip_points: bool = False
    mark_paid: bool = True

    @field_validator("items")
    @classmethod
    def _v_items(cls, v):
        if not v:
            raise ValueError("Pelo menos 1 item")
        return v


def _resolve_pdv_price(product: Dict, item: PDVItemIn, user_doc: Optional[Dict], tenant: Optional[str]) -> Dict:
    """Resolve preco unitario do item do PDV.
    Prioridade:
      1) `unit_price` explicito (override manual, sempre respeita)
      2) `tier_key` — pega da lista `pricing_tiers` do produto
      3) `effective_price` (fallback: aplica melhor tier do user, senao base)
    """
    if item.unit_price is not None and float(item.unit_price) >= 0:
        return {"price": round(float(item.unit_price), 2), "applied_tier": {"label": "Personalizado", "type": "custom"}}
    tk = (item.tier_key or "").strip().lower()
    if tk == "base":
        base = float(product.get("price") or 0)
        pbt = product.get("price_by_tenant") or {}
        if tenant and isinstance(pbt, dict) and pbt.get(tenant):
            base = float(pbt.get(tenant))
        return {"price": round(base, 2), "applied_tier": {"label": "Preço base", "type": "base"}}
    if tk.startswith("tier:"):
        try:
            idx = int(tk.split(":", 1)[1])
            tiers = product.get("pricing_tiers") or []
            if 0 <= idx < len(tiers):
                t = tiers[idx]
                p = float(t.get("price") or 0)
                if p > 0:
                    return {"price": round(p, 2), "applied_tier": {"type": t.get("type"), "label": t.get("label") or "", "user_category_id": t.get("user_category_id"), "network_type": t.get("network_type"), "price": p}}
        except (ValueError, IndexError):
            pass
    info = store_extras.effective_price(product, user_doc, tenant=tenant)
    return {"price": round(float(info["price"]), 2), "applied_tier": info.get("applied_tier")}


@app.post("/api/admin/orders/manual")
async def admin_create_manual_order(request: Request, body: PDVOrderIn, user: dict = Depends(require_admin())):
    """Cria pedido manualmente pelo admin (PDV / frente de caixa).
    - Sem checkout de gateway: `payment_method` e `payment_status` sao gravados
      direto no pedido.
    - Aceita user_id existente OU dados de guest (nome/email/cpf/endereco).
    - Aceita override por item (unit_price) e/ou selecao explicita de tier
      cadastrado no produto.
    - Aceita frete manual, gratis ou pickup.
    - `skip_maxx_sync` / `skip_points` cortam integracoes/gamificacao pontuais.
    """
    db = request.app.db
    tenant = tenant_service.get_tenant(request)

    # 1) Cliente: usuario cadastrado ou snapshot de guest
    order_user: Optional[Dict] = None
    if body.user_id:
        order_user = await db.users.find_one({"user_id": body.user_id}, {"_id": 0, "password_hash": 0})
        if not order_user:
            raise HTTPException(status_code=404, detail="Usuário não encontrado")
    cust = body.customer or PDVCustomerIn()
    # Merge: campos do form sobrescrevem se preenchidos, senao pega do user
    name = (cust.name or (order_user or {}).get("name") or "").strip()
    email = (cust.email or (order_user or {}).get("email") or "").strip().lower()
    cpf_raw = (cust.cpf or (order_user or {}).get("cpf") or "").strip()
    cpf_digits = re.sub(r"\D", "", cpf_raw)
    phone = (cust.phone or (order_user or {}).get("phone") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Nome do cliente obrigatório")

    # 2) Endereco de entrega (nao obrigatorio se pickup)
    is_pickup = body.shipping.mode == "pickup"
    ship_addr: Optional[Dict] = None
    if not is_pickup:
        # Prioriza address do form; senao usa default do user
        addr_in = body.customer.address if (body.customer and body.customer.address) else None
        if addr_in and (addr_in.street or addr_in.zip_code):
            zd = re.sub(r"\D", "", addr_in.zip_code or "")
            ship_addr = {
                "address_id": "pdv_snapshot",
                "label": addr_in.label or "Balcão",
                "name": addr_in.name or name,
                "street": addr_in.street or "",
                "number": addr_in.number or "",
                "complement": addr_in.complement or "",
                "neighborhood": addr_in.neighborhood or "",
                "city": addr_in.city or "",
                "state": (addr_in.state or "").upper()[:2],
                "zip_code": f"{zd[:5]}-{zd[5:]}" if len(zd) == 8 else (addr_in.zip_code or ""),
            }
        elif order_user:
            addrs = order_user.get("addresses") or []
            ship_addr = next((a for a in addrs if a.get("is_default")), addrs[0] if addrs else None)

    # 3) Produtos + precos
    pids = [it.product_id for it in body.items]
    products = {}
    async for p in db.products.find({"product_id": {"$in": pids}, "active": True}, {"_id": 0}):
        products[p["product_id"]] = p
    order_items = []
    subtotal = 0.0
    for it in body.items:
        p = products.get(it.product_id)
        if not p:
            raise HTTPException(status_code=400, detail=f"Produto {it.product_id} inexistente/inativo")
        qty = int(it.quantity or 1)
        if qty <= 0:
            continue
        manage_stock = p.get("manage_stock", True)
        if manage_stock and int(p.get("stock") or 0) < qty:
            raise HTTPException(status_code=400, detail=f"Estoque insuficiente para {p.get('name')}")
        resolved = _resolve_pdv_price(p, it, order_user, tenant)
        unit_price = resolved["price"]
        line_total = round(unit_price * qty, 2)
        subtotal += line_total
        order_items.append({
            "product_id": p["product_id"],
            "name": p.get("name"),
            "price": unit_price,
            "quantity": qty,
            "total": line_total,
            "image": (p.get("images") or [None])[0],
            "points_value": float(p.get("points_value") or 0),
            "tier_applied": resolved.get("applied_tier"),
            "sku": p.get("sku"),
            "ean": p.get("ean"),
            "is_kit": bool(p.get("is_kit", False)),
            "kit_items": p.get("kit_items") or [],
            "manage_stock": manage_stock,
        })
    if not order_items:
        raise HTTPException(status_code=400, detail="Nenhum item válido")

    # 4) Frete
    if is_pickup:
        shipping_cost = 0.0
        shipping_meta = {"shipping_service_name": "Retirada no Local", "shipping_carrier": "Local", "shipping_service_id": "pickup", "shipping_delivery_days": 0}
    elif body.shipping.mode == "free":
        shipping_cost = 0.0
        shipping_meta = {"shipping_service_name": body.shipping.service_name or "Frete Grátis", "shipping_carrier": body.shipping.carrier or "Cortesia", "shipping_service_id": "free", "shipping_delivery_days": None}
    else:
        shipping_cost = round(float(body.shipping.value or 0), 2)
        shipping_meta = {"shipping_service_name": body.shipping.service_name or "Frete manual (PDV)", "shipping_carrier": body.shipping.carrier or "PDV", "shipping_service_id": "manual", "shipping_delivery_days": None}

    total = round(subtotal + shipping_cost, 2)

    # 5) Pagamento
    method = (body.payment.method or "").lower().strip()
    if method not in ("card", "card_installments", "pix"):
        raise HTTPException(status_code=400, detail="payment.method invalido")
    installments = 1
    if method == "card_installments":
        installments = max(2, min(12, int(body.payment.installments or 2)))

    # 6) Monta o pedido
    now = now_iso()
    is_paid = bool(body.mark_paid)
    cpf_fmt = f"{cpf_digits[:3]}.{cpf_digits[3:6]}.{cpf_digits[6:9]}-{cpf_digits[9:]}" if len(cpf_digits) == 11 else cpf_raw
    order = {
        "order_id": gen_id("ord_"),
        "user_id": order_user.get("user_id") if order_user else None,
        "customer_name": name,
        "customer_email": email,
        "customer_cpf": cpf_fmt,
        "customer_cpf_digits": cpf_digits if len(cpf_digits) == 11 else "",
        "customer_phone": phone,
        "items": order_items,
        "subtotal": round(subtotal, 2),
        "shipping_cost": shipping_cost,
        **shipping_meta,
        "discount_amount": 0.0,
        "coupon_code": None,
        "voucher_used": 0.0,
        "total": total,
        "total_before_voucher": total,
        "shipping_address": ship_addr,
        "is_pickup": is_pickup,
        "payment_method": method,
        "payment_installments": installments,
        "payment_notes": body.payment.notes or "",
        "payment_status": "paid" if is_paid else "pending",
        "order_status": "paid" if is_paid else "pending",
        "paid_at": now if is_paid else None,
        "sponsor_id": (order_user.get("sponsor_id") if order_user else None),
        "tenant": tenant,
        # PDV-specific flags
        "source": "pdv",
        "manual": True,
        "created_by_admin": user.get("user_id"),
        "created_by_admin_name": user.get("name"),
        "admin_notes": body.order_notes or "",
        "skip_maxx_sync": bool(body.skip_maxx_sync),
        "skip_points": bool(body.skip_points),
        "created_at": now,
        "updated_at": now,
    }
    await db.orders.insert_one(order)
    for it in order_items:
        if it.get("manage_stock", True):
            await db.products.update_one({"product_id": it["product_id"]}, {"$inc": {"stock": -it["quantity"]}})

    # 7) Hooks (se marcado como pago)
    if is_paid:
        await _create_commissions_for_paid_order(db, order["order_id"])
        await register_points_from_order(db, order["order_id"])
        try:
            asyncio.create_task(_send_admin_invoice_if_configured(db, order, order_user))
        except Exception:
            pass

    final = await db.orders.find_one({"order_id": order["order_id"]}, {"_id": 0})
    return final


# ==================== ADMIN USERS ====================

@app.get("/api/admin/users")
async def admin_list_users(request: Request, search: Optional[str] = None, role: Optional[str] = None, page: int = 1, limit: int = 20, user: dict = Depends(require_admin())):
    db = request.app.db
    q = {}
    if role:
        q["role"] = role
    if search:
        q["$or"] = [{"name": {"$regex": search, "$options": "i"}}, {"email": {"$regex": search, "$options": "i"}}]
    total = await db.users.count_documents(q)
    users = await db.users.find(q, {"_id": 0, "password_hash": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"users": users, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit)}

@app.get("/api/admin/users/{user_id}")
async def admin_get_user(request: Request, user_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not u:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    order_count = await db.orders.count_documents({"user_id": user_id})
    u["total_orders"] = order_count
    return u


# ============ Deteccao e fusao de usuarios duplicados ============
def _user_short(u: Dict) -> Dict:
    return {
        "user_id": u.get("user_id"),
        "name": u.get("name") or "",
        "email": u.get("email") or "",
        "phone": u.get("phone") or "",
        "cpf": u.get("cpf") or "",
        "external_id": u.get("external_id") or "",
        "leader_external_id": u.get("leader_external_id") or "",
        "network_type": u.get("network_type") or "",
        "created_at": u.get("created_at"),
        "addresses": u.get("addresses") or [],
        "has_orders": False,
        "has_points": False,
    }


@app.get("/api/admin/duplicate-users")
async def admin_duplicate_users(request: Request, user: dict = Depends(require_admin())):
    """Cruza usuarios por CPF, email e telefone (normalizados) e retorna grupos
    com 2+ usuarios. Usa Mongo aggregate para performance."""
    db = request.app.db

    async def _groups_by(field):
        pipeline = [
            {"$match": {field: {"$exists": True, "$ne": None, "$nin": ["", None]}}},
            {"$group": {"_id": f"${field}", "user_ids": {"$addToSet": "$user_id"}, "count": {"$sum": 1}}},
            {"$match": {"count": {"$gte": 2}}},
        ]
        return await db.users.aggregate(pipeline).to_list(5000)

    groups = []
    seen_pairs = set()  # (uid_a, uid_b) ordenado para nao duplicar grupo

    # Pre-popular phone_digits para users que nao tem (lazy migration)
    async for udoc in db.users.find({"phone": {"$exists": True, "$ne": ""}, "phone_digits": {"$exists": False}}, {"_id": 0, "user_id": 1, "phone": 1}):
        pd = _clean_phone(udoc.get("phone"))
        if pd:
            await db.users.update_one({"user_id": udoc["user_id"]}, {"$set": {"phone_digits": pd}})

    # Coleta groups por cpf_digits
    cpf_groups = await _groups_by("cpf_digits")
    email_groups = await _groups_by("email")
    phone_groups = await _groups_by("phone_digits")

    raw = []
    for g in cpf_groups:
        raw.append({"match_field": "cpf", "match_value": g["_id"], "user_ids": g["user_ids"]})
    for g in email_groups:
        raw.append({"match_field": "email", "match_value": g["_id"], "user_ids": g["user_ids"]})
    for g in phone_groups:
        raw.append({"match_field": "phone", "match_value": g["_id"], "user_ids": g["user_ids"]})

    # Hidratar com dados do usuario + flags
    for grp in raw:
        users_full = await db.users.find({"user_id": {"$in": grp["user_ids"]}}, {"_id": 0, "password_hash": 0}).to_list(20)
        if len(users_full) < 2:
            continue
        # Skip se for o mesmo "par" ja visto via outro campo
        ids_sorted = tuple(sorted(grp["user_ids"]))
        if ids_sorted in seen_pairs and len(ids_sorted) == 2:
            # Adicionar o match_field como info adicional no grupo ja existente
            for existing in groups:
                ex_ids = tuple(sorted([u["user_id"] for u in existing["users"]]))
                if ex_ids == ids_sorted:
                    if grp["match_field"] not in existing["match_fields"]:
                        existing["match_fields"].append(grp["match_field"])
                    break
            continue
        seen_pairs.add(ids_sorted)

        # Ordenar: o mais recente com external_id primeiro (sugerido como "drop")
        # mas user com mais historico (orders/points) eh sugerido como "keep"
        for u in users_full:
            u["has_orders"] = (await db.orders.count_documents({"user_id": u["user_id"]})) > 0
            u["has_points"] = (await db.points_log.count_documents({"user_id": u["user_id"]})) > 0
            u["has_external_id"] = bool(u.get("external_id"))
        # Sugestao: keep = o que tem mais "historico", drop = o duplicado vindo da API ou sem historico
        users_full.sort(key=lambda u: (
            -1 if (u["has_orders"] or u["has_points"]) else 1,
            -1 if u.get("external_id") else 1,
            u.get("created_at") or "",
        ))

        groups.append({
            "match_fields": [grp["match_field"]],
            "match_value": grp["match_value"],
            "users": [_user_short({**u, "has_orders": u["has_orders"], "has_points": u["has_points"]}) for u in users_full],
            "suggested_keep": users_full[0]["user_id"],
            "suggested_drop": users_full[-1]["user_id"] if len(users_full) > 1 else None,
        })

    return {"groups": groups, "total_groups": len(groups)}


class _MergeBody(BaseModel):
    keep_user_id: str
    drop_user_id: str


@app.post("/api/admin/merge-users")
async def admin_merge_users(request: Request, data: _MergeBody, user: dict = Depends(require_admin())):
    """Funde 2 usuarios. O 'keep' permanece e absorve relacionamentos do 'drop'.

    Substitui dados cadastrais do keep pelos do drop SE o drop tiver valor preenchido
    (cobre o caso "user da Maxx tinha external_id mas faltavam dados que estavam na OxxPharma"
    e tambem o inverso).
    """
    try:
        return await _do_merge_users(request, data, user)
    except HTTPException:
        raise
    except Exception as e:
        # Iter 42f: nunca deixar exception virar 500 cru (frontend trava no JSON.parse).
        logger.exception(f"merge-users falhou: keep={data.keep_user_id} drop={data.drop_user_id}")
        raise HTTPException(status_code=500, detail=f"Erro interno na fusao: {type(e).__name__}: {str(e)[:200]}")


async def _do_merge_users(request: Request, data: _MergeBody, user: dict):
    db = request.app.db
    if data.keep_user_id == data.drop_user_id:
        raise HTTPException(status_code=400, detail="keep_user_id e drop_user_id sao iguais")
    keep = await db.users.find_one({"user_id": data.keep_user_id})
    drop = await db.users.find_one({"user_id": data.drop_user_id})
    if not keep or not drop:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")

    # 1. Atualizar dados cadastrais do keep com os do drop (se preenchido)
    overwrite_fields = ["name", "email", "phone", "cpf", "cpf_digits", "phone_digits",
                        "external_id", "leader_external_id", "network_type",
                        "rg", "birth_date", "mother_name"]
    update_set = {}
    for f in overwrite_fields:
        v_drop = drop.get(f)
        if v_drop and str(v_drop).strip():  # so substitui se drop tem valor
            update_set[f] = v_drop
    # Email: garantir lower
    if "email" in update_set:
        update_set["email"] = str(update_set["email"]).lower().strip()
    # Recalcula cpf_digits/phone_digits se valor veio do drop
    if "cpf" in update_set:
        update_set["cpf_digits"] = _clean_cpf(update_set["cpf"]) or update_set.get("cpf_digits")
    if "phone" in update_set:
        update_set["phone_digits"] = _clean_phone(update_set["phone"]) or update_set.get("phone_digits")

    # Iter 42o: check defensivo contra colisao com TERCEIRO usuario (alem de email).
    # Se um campo unico do drop ja existe em outro user que NAO seja keep/drop,
    # PULA aquele campo no update (mantem o do keep) em vez de quebrar com 500.
    # Os index unique cobrem: email, cpf_digits, phone_digits, external_id, referral_code.
    # Acumulamos warnings pra mostrar no response.
    skipped_due_collision = {}
    unique_indexed_fields = ("email", "cpf_digits", "phone_digits", "external_id", "referral_code")
    for f in unique_indexed_fields:
        if f not in update_set:
            continue
        val = update_set[f]
        if not val:
            continue
        # case-insensitive p/ email; o resto compara exato
        if f == "email":
            query = {"email": {"$regex": f"^{re.escape(val)}$", "$options": "i"}}
        else:
            query = {f: val}
        query["user_id"] = {"$nin": [data.keep_user_id, data.drop_user_id]}
        coll = await db.users.find_one(query, {"_id": 0, "user_id": 1, "email": 1, "name": 1})
        if coll:
            skipped_due_collision[f] = {"value": val, "owned_by": coll}
            # Remove do update_set: mantem o que ja esta no keep
            del update_set[f]
            # Tambem remove campos derivados se o pai foi pulado
            if f == "cpf_digits" and "cpf" in update_set:
                del update_set["cpf"]
            if f == "phone_digits" and "phone" in update_set:
                del update_set["phone"]

    # Mesclar enderecos: keep + drop, deduplicando por (zip+number)
    keep_addrs = keep.get("addresses") or []
    drop_addrs = drop.get("addresses") or []
    if drop_addrs:
        existing_keys = {(a.get("zip_code"), a.get("number"), a.get("street")) for a in keep_addrs}
        merged = list(keep_addrs)
        for a in drop_addrs:
            k = (a.get("zip_code"), a.get("number"), a.get("street"))
            if k not in existing_keys:
                merged.append(a)
                existing_keys.add(k)
        update_set["addresses"] = merged

    # PIX: se keep nao tem mas drop tem
    if not keep.get("pix_key") and drop.get("pix_key"):
        update_set["pix_key"] = drop["pix_key"]
        update_set["pix_key_type"] = drop.get("pix_key_type")

    # referral_program_active: ficar TRUE se algum dos dois tiver
    if drop.get("referral_program_active") and not keep.get("referral_program_active"):
        update_set["referral_program_active"] = True
        if drop.get("referral_code") and not keep.get("referral_code") and "referral_code" not in skipped_due_collision:
            update_set["referral_code"] = drop.get("referral_code")
        if drop.get("referral_enrollment"):
            update_set["referral_enrollment"] = drop["referral_enrollment"]

    update_set["updated_at"] = now_iso()
    update_set["merged_from_user_ids"] = (keep.get("merged_from_user_ids") or []) + [data.drop_user_id]

    # Iter 42p: Estrategia robusta para evitar E11000 dup key error.
    # PROBLEMA: ao fazer $set no keep com campos unicos do drop (email, cpf, etc),
    # o indice unique do Mongo bloqueia se o valor existir em qualquer doc — incluindo
    # o proprio drop, que ainda nao foi deletado. O $unset previo no drop funciona
    # na maioria dos casos mas em alguns cenarios o Mongo mantem a chave em "snapshot"
    # ate o commit final, gerando colisao.
    # SOLUCAO DEFINITIVA: DELETAR o drop antes de fazer $set no keep. Os relacionamentos
    # (orders, commissions, etc) sao migrados depois — eles nao dependem do user doc
    # existir, so do user_id como string.
    # Reforco: caso ainda persista (por race condition ou terceiro user nao identificado
    # no pre-check), tentamos um retry removendo o campo problematico.
    await db.users.delete_one({"user_id": data.drop_user_id})

    attempts = 0
    max_attempts = 5
    while True:
        try:
            await db.users.update_one({"user_id": data.keep_user_id}, {"$set": update_set})
            break
        except Exception as e:
            err_str = str(e)
            # Detecta DuplicateKeyError e tenta remover o campo problematico
            if "E11000" not in err_str and "duplicate key" not in err_str.lower():
                raise HTTPException(status_code=500, detail=f"Erro inesperado: {err_str[:300]}")
            attempts += 1
            if attempts > max_attempts:
                raise HTTPException(status_code=409, detail=f"Conflito apos {max_attempts} tentativas: {err_str[:200]}")
            # Tenta extrair o nome do indice/campo: "index: <field>_1 dup key"
            m = re.search(r"index:\s*([a-zA-Z_]+?)_1", err_str)
            field = m.group(1) if m else None
            if not field or field not in update_set:
                # Nao conseguiu identificar — log e propaga
                logger.error(f"merge: dup key sem campo identificavel: {err_str[:300]}")
                raise HTTPException(status_code=409, detail=f"Conflito ao gravar dados: {err_str[:200]}")
            val = update_set.pop(field, None)
            # Tenta achar o terceiro user dono pra informar na resposta
            try:
                third = await db.users.find_one(
                    {field: val, "user_id": {"$ne": data.keep_user_id}},
                    {"_id": 0, "user_id": 1, "name": 1, "email": 1},
                )
            except Exception:
                third = None
            skipped_due_collision[field] = {
                "value": val,
                "owned_by": third or {"detail": "nao identificado"},
                "detected_via": "retry_on_duplicate_key",
            }
            # Tambem remove campos derivados se aplicavel
            if field == "cpf_digits" and "cpf" in update_set:
                update_set.pop("cpf", None)
            if field == "phone_digits" and "phone" in update_set:
                update_set.pop("phone", None)
            logger.warning(f"merge: removeu campo {field}={val!r} apos E11000 e tenta de novo (attempt {attempts})")

    # 2. Migrar relacionamentos (compras, pontos, comissoes, saques, batches do cartao,
    #    referidos, indicacoes, e qualquer ref a user_id)
    moved = {}
    for coll_name, field in [
        ("orders", "user_id"),
        ("commissions", "user_id"),
        ("commissions", "from_user_id"),
        ("withdrawals", "user_id"),
        ("points_log", "user_id"),
        ("payment_webhook_logs", "user_id"),
        ("addresses", "user_id"),
    ]:
        coll = db[coll_name]
        try:
            r = await coll.update_many({field: data.drop_user_id}, {"$set": {field: data.keep_user_id}})
            moved[f"{coll_name}.{field}"] = r.modified_count
        except Exception as e:
            moved[f"{coll_name}.{field}"] = f"err: {e}"

    # 3. Atualizar referencias de SPONSOR/LEADER de outros users
    # Quem tinha drop como sponsor passa a ter keep
    r1 = await db.users.update_many({"sponsor_id": data.drop_user_id}, {"$set": {"sponsor_id": data.keep_user_id}})
    moved["users.sponsor_id"] = r1.modified_count
    r2 = await db.users.update_many({"network_sponsor_id": data.drop_user_id}, {"$set": {"network_sponsor_id": data.keep_user_id}})
    moved["users.network_sponsor_id"] = r2.modified_count

    # 4. Mover lines do card_batches (estrutura: lines[].user_id)
    try:
        r3 = await db.card_batches.update_many({"lines.user_id": data.drop_user_id}, {"$set": {"lines.$[elem].user_id": data.keep_user_id}}, array_filters=[{"elem.user_id": data.drop_user_id}])
        moved["card_batches.lines"] = r3.modified_count
    except Exception as e:
        moved["card_batches.lines"] = f"err: {e}"

    # 5. Audit log da fusao (rastreabilidade)
    try:
        # Filtra so campos cadastrais reais para o log (descarta updated_at, merged_from_user_ids etc)
        cadastral_fields_set = set(overwrite_fields) | {"addresses", "pix_key", "pix_key_type", "referral_program_active", "referral_code", "referral_enrollment"}
        fields_overwritten = sorted([k for k in update_set.keys() if k in cadastral_fields_set])
        await db.merge_audit_log.insert_one({
            "merge_id": str(uuid.uuid4()),
            "kept_user_id": data.keep_user_id,
            "deleted_user_id": data.drop_user_id,
            "performed_by_user_id": user.get("user_id"),
            "performed_by_email": user.get("email"),
            "performed_at": now_iso(),
            "kept_snapshot_before": {k: keep.get(k) for k in overwrite_fields if keep.get(k)},
            "drop_snapshot": {k: drop.get(k) for k in overwrite_fields if drop.get(k)},
            "fields_overwritten": fields_overwritten,
            "moved_counts": {k: v for k, v in moved.items() if isinstance(v, int)},
        })
    except Exception as e:
        logger.warning(f"merge_audit_log insert failed: {e}")

    # 6. Drop ja foi deletado no inicio (Iter 42p) para liberar indices unicos
    # antes do $set no keep. Nao deletar novamente aqui.

    fresh = await db.users.find_one({"user_id": data.keep_user_id}, {"_id": 0, "password_hash": 0})
    return {
        "success": True,
        "kept": fresh,
        "deleted_user_id": data.drop_user_id,
        "moved": moved,
        "skipped_due_collision": skipped_due_collision,
    }


@app.get("/api/admin/merge-audit-log")
async def admin_merge_audit_log(request: Request, limit: int = 100, user: dict = Depends(require_admin())):
    """Historico de fusoes manuais de contas (auditoria)."""
    db = request.app.db
    rows = await db.merge_audit_log.find({}, {"_id": 0}).sort("performed_at", -1).limit(int(limit)).to_list(int(limit))
    return {"items": rows, "total": len(rows)}


@app.get("/api/admin/users/{user_id}/details")
async def admin_user_details(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Painel agregador: retorna user + KPIs + listas (commissions, orders, network,
    card balance/logs, points). Usado por /backoffice/usuarios/:id."""
    db = request.app.db
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not u:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")

    settings = await get_settings(db)
    release_days = int(settings.get("withdrawal_release_days") or 0)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=release_days)).isoformat()

    # ---- KPIs / Saldos ----
    available_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "paid", "withdrawal_id": {"$in": [None, ""]}, "paid_at": {"$lte": cutoff}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    quarantine_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "paid", "withdrawal_id": {"$in": [None, ""]}, "paid_at": {"$gt": cutoff}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    pending_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "pending"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    earned_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": {"$in": ["paid", "pending"]}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    withdrawn_agg = await db.withdrawals.aggregate([
        {"$match": {"user_id": user_id, "status": "paid_out"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    spent_agg = await db.orders.aggregate([
        {"$match": {"user_id": user_id, "payment_status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": "$total"}, "count": {"$sum": 1}}}
    ]).to_list(1)
    total_orders = await db.orders.count_documents({"user_id": user_id})
    last_order = await db.orders.find_one({"user_id": user_id}, {"_id": 0}, sort=[("created_at", -1)])

    # Cartao de beneficios: somar batches enviados deste user
    card_sent_agg = await db.card_batches.aggregate([
        {"$unwind": "$lines"},
        {"$match": {"lines.user_id": user_id}},
        {"$group": {"_id": None, "total": {"$sum": "$lines.amount"}}}
    ]).to_list(1)
    card_total = round(card_sent_agg[0]["total"] if card_sent_agg else 0, 2)

    # Pontos totais
    points_agg = await db.points_log.aggregate([
        {"$match": {"user_id": user_id}},
        {"$group": {"_id": None, "total": {"$sum": "$points_total"}}}
    ]).to_list(1)
    points_total = int(points_agg[0]["total"] if points_agg else 0)

    # Downline direto (1a geracao)
    direct_downline = await db.users.count_documents({"network_sponsor_id": user_id})
    direct_referrals = await db.users.count_documents({"sponsor_id": user_id})

    kpis = {
        "available": round(available_agg[0]["total"] if available_agg else 0, 2),
        "quarantine": round(quarantine_agg[0]["total"] if quarantine_agg else 0, 2),
        "pending_commissions": round(pending_agg[0]["total"] if pending_agg else 0, 2),
        "total_earned": round(earned_agg[0]["total"] if earned_agg else 0, 2),
        "total_withdrawn": round(withdrawn_agg[0]["total"] if withdrawn_agg else 0, 2),
        "total_spent": round(spent_agg[0]["total"] if spent_agg else 0, 2),
        "total_orders": total_orders,
        "paid_orders": int(spent_agg[0]["count"] if spent_agg else 0),
        "card_total_sent": card_total,
        "points_total": points_total,
        "direct_downline": direct_downline,
        "direct_referrals": direct_referrals,
        "last_order_at": last_order.get("created_at") if last_order else None,
    }

    # Iter 35: breakdown de comissoes por origem (Indicacao / Equipe 1 / Equipe 2)
    by_source_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id}},
        {"$group": {
            "_id": {"type": "$type", "network_type": "$network_type", "status": "$status"},
            "total": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
    ]).to_list(50)
    commissions_by_source = {
        "affiliate": {"pending": 0, "paid": 0, "paid_out": 0, "count": 0},
        "network_1": {"pending": 0, "paid": 0, "paid_out": 0, "count": 0},
        "network_2": {"pending": 0, "paid": 0, "paid_out": 0, "count": 0},
    }
    for s in by_source_agg:
        key = "affiliate" if s["_id"].get("type") == "affiliate" else (s["_id"].get("network_type") or "network_1")
        if key not in commissions_by_source:
            commissions_by_source[key] = {"pending": 0, "paid": 0, "paid_out": 0, "count": 0}
        st = s["_id"].get("status") or "pending"
        if st in ("pending", "paid", "paid_out"):
            commissions_by_source[key][st] = round(commissions_by_source[key].get(st, 0) + (s["total"] or 0), 2)
        commissions_by_source[key]["count"] += s["count"]
    kpis["commissions_by_source"] = commissions_by_source

    # ---- Comissoes (ate 200 mais recentes) ----
    commissions = await db.commissions.find({"user_id": user_id}, {"_id": 0}).sort("created_at", -1).limit(200).to_list(200)

    # ---- Pedidos (ate 100 mais recentes) ----
    orders = await db.orders.find({"user_id": user_id}, {"_id": 0}).sort("created_at", -1).limit(100).to_list(100)

    # ---- Rede MMN ----
    sponsor = None
    if u.get("sponsor_id"):
        sp = await db.users.find_one({"user_id": u["sponsor_id"]}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "referral_code": 1})
        if sp:
            sponsor = sp
    network_sponsor = None
    if u.get("network_sponsor_id"):
        nsp = await db.users.find_one({"user_id": u["network_sponsor_id"]}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "external_id": 1, "network_type": 1})
        if nsp:
            network_sponsor = nsp
    referrals = await db.users.find({"sponsor_id": user_id}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "created_at": 1, "referral_program_active": 1}).sort("created_at", -1).limit(100).to_list(100)
    network_downline = await db.users.find({"network_sponsor_id": user_id}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "external_id": 1, "network_type": 1, "created_at": 1}).sort("created_at", -1).limit(100).to_list(100)

    # Downline ate 6 geracoes (BFS)
    # Iter 31: agrega cadeia de afiliados (sponsor_id) + cadeia MMN herdada
    # (network_sponsor_id) - dedup por user_id. Reflete a regra de comissao MMN
    # que sobe por sponsor_id|network_sponsor_id.
    downline_by_generation = []
    current_ids = [user_id]
    seen = {user_id}
    for gen in range(1, 7):
        level_users = await db.users.find(
            {"$or": [
                {"sponsor_id": {"$in": current_ids}},
                {"network_sponsor_id": {"$in": current_ids}},
            ], "user_id": {"$nin": list(seen)}},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "phone": 1, "external_id": 1, "network_type": 1, "created_at": 1, "referral_program_active": 1, "sponsor_id": 1, "network_sponsor_id": 1},
        ).sort("created_at", -1).limit(2000).to_list(2000)
        downline_by_generation.append({
            "generation": gen,
            "members_count": len(level_users),
            "members": level_users,
        })
        new_ids = [u["user_id"] for u in level_users]
        seen.update(new_ids)
        current_ids = new_ids
        if not current_ids:
            # preenche zeros ate 6
            for g in range(gen + 1, 7):
                downline_by_generation.append({"generation": g, "members_count": 0, "members": []})
            break

    # ---- Cartao: batches/lines deste user ----
    card_lines = await db.card_batches.aggregate([
        {"$unwind": "$lines"},
        {"$match": {"lines.user_id": user_id}},
        {"$project": {
            "_id": 0,
            "batch_id": "$batch_id",
            "batch_created_at": "$created_at",
            "batch_status": "$status",
            "amount": "$lines.amount",
            "commissions_count": "$lines.commissions_count",
            "sent_at": "$exported_at",
        }},
        {"$sort": {"batch_created_at": -1}},
        {"$limit": 100},
    ]).to_list(100)

    # ---- Pontos: ultimos 200 ----
    points_logs = await db.points_log.find({"user_id": user_id}, {"_id": 0}).sort("registered_at", -1).limit(200).to_list(200)

    return {
        "user": u,
        "kpis": kpis,
        "commissions": commissions,
        "orders": orders,
        "network": {
            "sponsor": sponsor,
            "network_sponsor": network_sponsor,
            "referrals": referrals,
            "downline": network_downline,
            "downline_by_generation": downline_by_generation,
        },
        "card": {
            "total_sent": card_total,
            "lines": card_lines,
        },
        "points": {
            "total": points_total,
            "logs": points_logs,
        },
    }


# ==================== ADMIN DASHBOARD ====================

# ==================== COMMISSION HELPER (reusable) ====================

async def compute_order_commissions(db, order, customer, settings, *, mark_retroactive=False, batch_id=None):
    """Calcula a lista de comissoes (afiliado + MMN ate 6 geracoes) para um pedido.

    Iter 40: Comissoes sao SEMPRE geradas para todos os usuarios na cadeia (afiliado +
    network_1/network_2 ate 6 geracoes). O programa de beneficios controla apenas a
    *visibilidade e o pagamento*: se o beneficiario nao esta com `referral_program_active=True`
    no momento da geracao, a comissao fica com status='pending_enrollment' e nao aparece
    para ele em `/api/users/me/commissions` ate ele se inscrever. Quando ele ativa o
    programa, todas as comissoes pendentes dele sao promovidas para 'pending'.

    Iter 43: cada comissao herda o `tenant` do pedido (para relatorios por marca).

    Reproduz a regra do /api/checkout (Iter 31), removendo apenas o filtro de inscricao:
      - afiliado: sponsor_id direto do customer recebe affiliate_commission_rate (gen 0)
      - MMN: sobe pela cadeia sponsor_id -> network_sponsor_id ate 6 niveis. Em cada nivel,
        ancestor recebe se for network_1 ou network_2 (independente de inscricao).
      - Se mark_retroactive=True, marca cada doc com retroactive + recalc_batch_id.

    Retorna lista de dicts prontos para inserir em db.commissions (NAO insere).
    """
    subtotal = float(order.get("subtotal") or order.get("total") or 0)
    order_id = order["order_id"]
    customer_id = customer["user_id"]
    customer_name = customer.get("name")
    affiliate_rate = float(settings.get("affiliate_commission_rate") or 0)
    # Iter 43: tenant da comissao herda do pedido (fallback default)
    order_tenant = order.get("tenant") or tenant_service.DEFAULT_TENANT
    order_created_at = order.get("created_at") or now_iso()

    out = []

    def _status_for(beneficiary: dict) -> tuple:
        """Retorna (status, program_active) baseado na inscricao do beneficiario.
        Membros de rede MMN (network_1 ou network_2) estao sempre ativos para receber comissoes de rede.
        """
        is_net = (
            beneficiary.get("network_type") in (NETWORK_1, NETWORK_2)
            or "network_1" in (beneficiary.get("networks") or [])
            or "network_2" in (beneficiary.get("networks") or [])
        )
        active = bool(beneficiary.get("referral_program_active")) or is_net
        return ("pending" if active else "pending_enrollment", active)

    # 1) Afiliado
    sp_id = customer.get("sponsor_id")
    if sp_id and sp_id != customer_id:
        amt = round(subtotal * affiliate_rate, 2)
        if amt > 0:
            sponsor = await db.users.find_one({"user_id": sp_id}, {"_id": 0})
            status, program_active = _status_for(sponsor or {})
            doc = {
                "commission_id": gen_id("com_"),
                "user_id": sp_id,
                "order_id": order_id,
                "customer_id": customer_id,
                "customer_name": customer_name,
                "type": "affiliate",
                "network_type": None,
                "generation": 0,
                "amount": amt,
                "rate": affiliate_rate,
                "order_subtotal": round(subtotal, 2),
                "status": status,
                "program_active_at_creation": program_active,
                "tenant": order_tenant,
                "created_at": order_created_at,
            }
            if mark_retroactive:
                doc["retroactive"] = True
                doc["recalc_batch_id"] = batch_id
            out.append(doc)

    # 2) MMN ate 6 geracoes (Iter 40: sem filtro de inscricao; cadeia em estrutura linear)
    # Importante: para MMN, a hierarquia primaria e' `network_sponsor_id` (lider de equipe).
    # Se o usuario nao possui `network_sponsor_id`, recorre a `sponsor_id`.
    network1_pcts = settings.get("network1_generations", []) or []
    network2_pcts = settings.get("network2_generations", []) or []
    current_id = customer.get("network_sponsor_id") or customer.get("sponsor_id")
    visited = {customer_id}
    generation = 1
    while generation <= 6 and current_id and current_id not in visited:
        visited.add(current_id)
        ancestor = await db.users.find_one({"user_id": current_id}, {"_id": 0})
        if not ancestor:
            break
        a_net = ancestor.get("network_type")
        if a_net in (NETWORK_1, NETWORK_2):
            pcts = network1_pcts if a_net == NETWORK_1 else network2_pcts
            pct = pcts[generation - 1] if generation - 1 < len(pcts) else 0
            # Iter 54: campanha do multiplicador — aplica sobre gen 3-6 do beneficiario
            # SE ele estava com o multiplicador ativo no mes da criacao da comissao.
            mult_val = 1.0
            mult_applied = False
            if generation >= 3 and pct > 0:
                try:
                    active, val = await multiplier_campaign.is_active_for(db, ancestor["user_id"])
                    if active and val > 1.0:
                        mult_val = float(val)
                        mult_applied = True
                        pct = round(pct * mult_val, 6)
                except Exception as _e:
                    logger.warning(f"multiplier check failed for {ancestor['user_id']}: {_e}")
            if pct > 0:
                amt = round(subtotal * pct / 100, 2)
                if amt > 0:
                    status, program_active = _status_for(ancestor)
                    doc = {
                        "commission_id": gen_id("com_"),
                        "user_id": ancestor["user_id"],
                        "order_id": order_id,
                        "customer_id": customer_id,
                        "customer_name": customer_name,
                        "type": "network_gen",
                        "network_type": a_net,
                        "generation": generation,
                        "amount": amt,
                        "rate": pct / 100,
                        "order_subtotal": round(subtotal, 2),
                        "status": status,
                        "program_active_at_creation": program_active,
                        "tenant": order_tenant,
                        "created_at": order_created_at,
                    }
                    if mult_applied:
                        doc["multiplier_applied"] = mult_val
                        doc["multiplier_month"] = multiplier_campaign.month_key()
                    if mark_retroactive:
                        doc["retroactive"] = True
                        doc["recalc_batch_id"] = batch_id
                    out.append(doc)
        # Avanca para o proximo ancestral MMN (network_sponsor_id tem prioridade sobre sponsor_id)
        current_id = ancestor.get("network_sponsor_id") or ancestor.get("sponsor_id")
        generation += 1

    return out


async def _create_commissions_for_paid_order(db, order_id: str, *, fire_emails: bool = True) -> list:
    """Iter 42d: gera as comissoes para um pedido recem-pago.

    - Idempotente: se ja existe comissao para a chave (user_id, type, generation), nao duplica;
      mas se faltar alguma comissao (ex: MMN ou afiliado), insere apenas as faltantes.
    - Status inicial: 'pending' (afiliado/MMN inscrito) ou 'pending_enrollment'
      (beneficiario ainda nao inscrito no Clube). NUNCA cria como 'paid' direto -
      admin precisa aprovar manualmente.
    - Fire emails: dispara 'commission_earned' para cada afiliado direto criado.

    Retorna a lista das comissoes criadas (vazia se ja havia todas).
    """
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        return []
    customer = await db.users.find_one({"user_id": order.get("user_id")}, {"_id": 0}) if order.get("user_id") else None
    if not customer:
        return []
    settings = await get_settings(db)
    comms = await compute_order_commissions(db, order, customer, settings, mark_retroactive=False)
    if not comms:
        return []

    # Verifica quais ja estao persistidas para nao duplicar
    existing_keys = set()
    async for ex in db.commissions.find(
        {"order_id": order_id},
        {"_id": 0, "user_id": 1, "type": 1, "generation": 1}
    ):
        existing_keys.add((ex.get("user_id"), ex.get("type"), ex.get("generation")))

    to_insert = [c for c in comms if (c["user_id"], c.get("type"), c.get("generation")) not in existing_keys]
    if not to_insert:
        return []
    try:
        await db.commissions.insert_many(to_insert, ordered=False)
    except Exception as e:
        logger.warning(f"_create_commissions_for_paid_order insert error (order={order_id}): {e}")

    # Emails de comissao para afiliados diretos
    if fire_emails:
        for comm in comms:
            if comm.get("type") != "affiliate":
                continue
            receiver = await db.users.find_one({"user_id": comm["user_id"]}, {"_id": 0, "password_hash": 0})
            if not receiver or not receiver.get("email"):
                continue
            asyncio.create_task(email_service.trigger(db, "commission_earned", receiver["email"], {
                **order_ctx(order, receiver),
                "customer_name": customer.get("name"),
                "commission": {
                    "amount": f"{comm['amount']:.2f}",
                    "rate_pct": f"{comm.get('rate', 0) * 100:.1f}",
                },
            }))
    return comms


# ==================== COMMISSION HELPER END ====================

@app.get("/api/admin/dashboard")
async def admin_dashboard(request: Request, start: Optional[str] = None, end: Optional[str] = None, tenant: Optional[str] = None, user: dict = Depends(require_admin())):
    """Iter 41: aceita filtro de periodo (start/end em YYYY-MM-DD). Sem filtro = tudo.
    Os comparativos semanais e os 30 dias de receita continuam baseados em hoje.
    Iter 43: aceita ?tenant=oxxpharma|pharmakon (ou header X-Tenant) — filtra orders
    e commissions por marca. Sem param = todos."""
    db = request.app.db
    n = datetime.now(timezone.utc)
    month_start = n.replace(day=1, hour=0, minute=0, second=0).isoformat()
    today_start = n.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = (today_start - timedelta(days=7)).isoformat()
    prev_week_start = (today_start - timedelta(days=14)).isoformat()
    last_30_start = (today_start - timedelta(days=29)).isoformat()

    # Iter 43: filtro de tenant — query param OU header X-Tenant. None = todos.
    tenant_filter: Dict = {}
    selected_tenant = (tenant or request.headers.get("x-tenant") or "").strip().lower() or None
    if selected_tenant and selected_tenant in {"oxxpharma", "pharmakon"}:
        tenant_filter = {"tenant": selected_tenant}

    # Filtro do periodo selecionado (para stats absolutos, top buyers, top indicadores)
    period_filter: Dict = {**tenant_filter}
    if start:
        period_filter.setdefault("created_at", {})["$gte"] = start + "T00:00:00"
    if end:
        period_filter.setdefault("created_at", {})["$lte"] = end + "T23:59:59"
    # has_period agora significa "tem algum filtro" (data ou tenant) — usado para
    # decidir se aplica period_filter nas queries downstream.
    has_period = bool(period_filter)

    total_users = await db.users.count_documents({"role": "customer"})
    orders_period_filter = {**period_filter}
    total_orders = await db.orders.count_documents(orders_period_filter)
    month_orders = await db.orders.count_documents({"created_at": {"$gte": month_start}})

    rev_match = {"payment_status": "paid"}
    if has_period:
        rev_match.update(period_filter)
    revenue_agg = await db.orders.aggregate([{"$match": rev_match}, {"$group": {"_id": None, "total": {"$sum": "$total"}, "count": {"$sum": 1}}}]).to_list(1)
    total_revenue = revenue_agg[0]["total"] if revenue_agg else 0
    paid_count = revenue_agg[0]["count"] if revenue_agg else 0
    month_rev_agg = await db.orders.aggregate([{"$match": {"payment_status": "paid", "created_at": {"$gte": month_start}}}, {"$group": {"_id": None, "total": {"$sum": "$total"}}}]).to_list(1)
    month_revenue = month_rev_agg[0]["total"] if month_rev_agg else 0
    pending_orders = await db.orders.count_documents({"order_status": "pending"})
    total_products = await db.products.count_documents({"active": True})
    recent_orders = await db.orders.find({}, {"_id": 0}).sort("created_at", -1).limit(5).to_list(5)

    # Status breakdown (respeita periodo)
    status_match = period_filter if has_period else {}
    status_agg = await db.orders.aggregate(([{"$match": status_match}] if status_match else []) + [
        {"$group": {"_id": "$order_status", "count": {"$sum": 1}, "total": {"$sum": "$total"}}}
    ]).to_list(20)
    by_status = [{"status": s["_id"] or "pending", "count": s["count"], "total": round(s["total"] or 0, 2)} for s in status_agg]

    # Comparativo semanal (sempre semana atual vs anterior — independente do periodo do filtro)
    cur_week = await db.orders.aggregate([
        {"$match": {"payment_status": "paid", "created_at": {"$gte": week_start}}},
        {"$group": {"_id": None, "total": {"$sum": "$total"}, "count": {"$sum": 1}}}
    ]).to_list(1)
    prev_week = await db.orders.aggregate([
        {"$match": {"payment_status": "paid", "created_at": {"$gte": prev_week_start, "$lt": week_start}}},
        {"$group": {"_id": None, "total": {"$sum": "$total"}, "count": {"$sum": 1}}}
    ]).to_list(1)
    cw_rev = cur_week[0]["total"] if cur_week else 0
    cw_count = cur_week[0]["count"] if cur_week else 0
    pw_rev = prev_week[0]["total"] if prev_week else 0
    pw_count = prev_week[0]["count"] if prev_week else 0
    def _pct(cur, prev):
        if not prev:
            return None
        return round((cur - prev) / prev * 100, 2)

    # Receita por dia no periodo selecionado (ou mes atual / ultimos 30 dias se sem filtro)
    try:
        if start and end:
            from_date = datetime.strptime(start[:10], "%Y-%m-%d").date()
            to_date = datetime.strptime(end[:10], "%Y-%m-%d").date()
        elif start:
            from_date = datetime.strptime(start[:10], "%Y-%m-%d").date()
            to_date = today_start.date()
        elif end:
            from_date = (today_start - timedelta(days=29)).date()
            to_date = datetime.strptime(end[:10], "%Y-%m-%d").date()
        else:
            from_date = (today_start - timedelta(days=29)).date()
            to_date = today_start.date()
    except Exception:
        from_date = (today_start - timedelta(days=29)).date()
        to_date = today_start.date()

    if from_date > to_date:
        from_date, to_date = to_date, from_date

    num_days = (to_date - from_date).days + 1
    num_days = max(1, min(num_days, 366))

    daily_match = {"payment_status": "paid"}
    daily_match["created_at"] = {
        "$gte": from_date.isoformat() + "T00:00:00",
        "$lte": to_date.isoformat() + "T23:59:59"
    }
    if tenant_filter:
        daily_match.update(tenant_filter)

    daily = await db.orders.aggregate([
        {"$match": daily_match},
        {"$group": {
            "_id": {"$substr": ["$created_at", 0, 10]},
            "revenue": {"$sum": "$total"},
            "orders": {"$sum": 1},
        }},
        {"$sort": {"_id": 1}},
    ]).to_list(400)

    daily_map = {d["_id"]: {"revenue": round(d["revenue"], 2), "orders": d["orders"]} for d in daily}
    revenue_by_day = []
    for i in range(num_days):
        day = (from_date + timedelta(days=i)).isoformat()
        d = daily_map.get(day, {"revenue": 0, "orders": 0})
        revenue_by_day.append({"date": day, "revenue": d["revenue"], "orders": d["orders"]})

    # Top 10 compradores (respeita periodo)
    buyers_match = {"payment_status": "paid", "user_id": {"$ne": None}}
    if has_period:
        buyers_match.update(period_filter)
    top_buyers_agg = await db.orders.aggregate([
        {"$match": buyers_match},
        {"$group": {"_id": "$user_id", "total": {"$sum": "$total"}, "orders": {"$sum": 1}}},
        {"$sort": {"total": -1}},
        {"$limit": 10},
    ]).to_list(10)
    top_buyer_ids = [b["_id"] for b in top_buyers_agg]
    buyer_users = {}
    if top_buyer_ids:
        async for u in db.users.find({"user_id": {"$in": top_buyer_ids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "network_type": 1}):
            buyer_users[u["user_id"]] = u
    top_buyers = []
    for b in top_buyers_agg:
        u = buyer_users.get(b["_id"], {})
        top_buyers.append({
            "user_id": b["_id"],
            "name": u.get("name") or "(sem nome)",
            "email": u.get("email"),
            "network_type": u.get("network_type") or "customer",
            "total": round(b["total"] or 0, 2),
            "orders": b["orders"],
        })

    # Iter 41 (refeito 42k/42l): Top 10 indicadores — agrupa por SPONSOR direto do cliente
    # que comprou. Funciona independente do affiliate_commission_rate (admin pode usar
    # so network_gen). Mostra volume de vendas em link de indicacao + cashback ganho.
    # Iter 42l: prioriza order.sponsor_id (snapshot do checkout) com fallback ao
    # user.sponsor_id atual — garante que pedidos via ref_code (sem user.sponsor_id)
    # tambem apareçam no ranking.
    sponsor_match = {"payment_status": "paid", "user_id": {"$ne": None}}
    if has_period:
        sponsor_match.update(period_filter)
    # Faz join com users para pegar o sponsor_id de cada comprador (fallback)
    top_aff_agg = await db.orders.aggregate([
        {"$match": sponsor_match},
        {"$lookup": {
            "from": "users",
            "localField": "user_id",
            "foreignField": "user_id",
            "as": "_buyer",
        }},
        {"$unwind": {"path": "$_buyer", "preserveNullAndEmptyArrays": False}},
        {"$addFields": {
            "_effective_sponsor": {"$ifNull": ["$sponsor_id", "$_buyer.sponsor_id"]},
        }},
        {"$match": {"_effective_sponsor": {"$ne": None}}},
        {"$group": {
            "_id": "$_effective_sponsor",
            "direct_revenue": {"$sum": "$subtotal"},
            "direct_orders": {"$addToSet": "$order_id"},
        }},
        {"$project": {
            "direct_revenue": 1,
            "direct_orders": 1,
            "orders_count": {"$size": "$direct_orders"},
        }},
        {"$sort": {"direct_revenue": -1}},
        {"$limit": 10},
    ]).to_list(10)
    top_aff_ids = [a["_id"] for a in top_aff_agg]
    # Iter 42n: cashback APENAS dos pedidos via link de indicacao (nao a conta inteira).
    # Para cada sponsor, soma comissoes cujo order_id pertence aos pedidos diretos dele.
    # Iter 42o: NAO aplicar period_filter nas commissions — os order_ids ja foram
    # restritos pelo periodo no top_aff_agg, e commissions podem ter created_at
    # diferente do pedido (ex: recalculo retroativo) causando R$ 0,00 indevido.
    aff_commissions = {}
    if top_aff_ids:
        for a in top_aff_agg:
            sponsor_id = a["_id"]
            sponsor_order_ids = list(a.get("direct_orders") or [])
            if not sponsor_order_ids:
                aff_commissions[sponsor_id] = {"commission_total": 0, "commission_paid": 0}
                continue
            comm_match = {"user_id": sponsor_id, "order_id": {"$in": sponsor_order_ids}}
            rows = await db.commissions.aggregate([
                {"$match": comm_match},
                {"$group": {"_id": None,
                            "commission_total": {"$sum": "$amount"},
                            "commission_paid": {"$sum": {"$cond": [{"$eq": ["$status", "paid"]}, "$amount", 0]}}}}
            ]).to_list(1)
            if rows:
                aff_commissions[sponsor_id] = rows[0]
            else:
                aff_commissions[sponsor_id] = {"commission_total": 0, "commission_paid": 0}
    aff_users = {}
    referral_counts = {}
    if top_aff_ids:
        async for u in db.users.find({"user_id": {"$in": top_aff_ids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "network_type": 1, "referral_code": 1}):
            aff_users[u["user_id"]] = u
        ref_agg = await db.users.aggregate([
            {"$match": {"sponsor_id": {"$in": top_aff_ids}}},
            {"$group": {"_id": "$sponsor_id", "n": {"$sum": 1}}},
        ]).to_list(50)
        referral_counts = {r["_id"]: r["n"] for r in ref_agg}
    top_affiliates = []
    for a in top_aff_agg:
        u = aff_users.get(a["_id"], {})
        c = aff_commissions.get(a["_id"], {})
        top_affiliates.append({
            "user_id": a["_id"],
            "name": u.get("name") or "(sem nome)",
            "email": u.get("email"),
            "network_type": u.get("network_type") or "customer",
            "referral_code": u.get("referral_code"),
            "direct_revenue": round(a.get("direct_revenue") or 0, 2),
            "direct_orders": a.get("orders_count") or 0,
            "commission_total": round(c.get("commission_total") or 0, 2),
            "commission_paid": round(c.get("commission_paid") or 0, 2),
            "referrals_count": referral_counts.get(a["_id"], 0),
        })

    # Comissoes consolidadas (respeita periodo)
    comm_match = period_filter if has_period else {}
    comm_agg = await db.commissions.aggregate(([{"$match": comm_match}] if comm_match else []) + [
        {"$group": {"_id": "$status", "total": {"$sum": "$amount"}}}
    ]).to_list(10)
    commissions_summary = {(s["_id"] or "pending"): round(s["total"] or 0, 2) for s in comm_agg}

    avg_ticket = round(total_revenue / paid_count, 2) if paid_count else 0

    # Iter 42o: Top 10 produtos mais vendidos (qty + receita) no periodo
    prod_match = {"payment_status": "paid"}
    if has_period:
        prod_match.update(period_filter)
    top_products_agg = await db.orders.aggregate([
        {"$match": prod_match},
        {"$unwind": "$items"},
        {"$group": {
            "_id": "$items.product_id",
            "name": {"$first": "$items.name"},
            "qty_sold": {"$sum": "$items.quantity"},
            "revenue": {"$sum": {"$multiply": [{"$ifNull": ["$items.price", 0]}, {"$ifNull": ["$items.quantity", 0]}]}},
            "orders_count": {"$addToSet": "$order_id"},
        }},
        {"$project": {
            "product_id": "$_id", "name": 1, "qty_sold": 1, "revenue": 1,
            "orders_count": {"$size": "$orders_count"}, "_id": 0,
        }},
        {"$sort": {"qty_sold": -1}},
        {"$limit": 10},
    ]).to_list(10)
    # Enriquece com imagem do produto
    top_products = []
    if top_products_agg:
        pids = [tp["product_id"] for tp in top_products_agg if tp.get("product_id")]
        prods = {}
        async for p in db.products.find({"product_id": {"$in": pids}}, {"_id": 0, "product_id": 1, "images": 1, "name": 1}):
            prods[p["product_id"]] = p
        for tp in top_products_agg:
            p = prods.get(tp.get("product_id"), {})
            top_products.append({
                "product_id": tp.get("product_id"),
                "name": tp.get("name") or p.get("name") or "(produto removido)",
                "image": (p.get("images") or [None])[0],
                "qty_sold": int(tp.get("qty_sold") or 0),
                "revenue": round(tp.get("revenue") or 0, 2),
                "orders_count": int(tp.get("orders_count") or 0),
            })

    return {
        "total_users": total_users, "total_orders": total_orders, "month_orders": month_orders,
        "total_revenue": round(total_revenue, 2), "month_revenue": round(month_revenue, 2),
        "pending_orders": pending_orders, "total_products": total_products,
        "paid_orders": paid_count, "avg_ticket": avg_ticket,
        "recent_orders": recent_orders, "orders_by_status": by_status,
        "revenue_by_day": revenue_by_day,
        "weekly_comparison": {
            "current_revenue": round(cw_rev, 2),
            "previous_revenue": round(pw_rev, 2),
            "revenue_pct": _pct(cw_rev, pw_rev),
            "current_orders": cw_count,
            "previous_orders": pw_count,
            "orders_pct": _pct(cw_count, pw_count),
        },
        "top_buyers": top_buyers,
        "top_affiliates": top_affiliates,
        "top_products": top_products,
        "commissions_summary": commissions_summary,
        "filter": {"start": start, "end": end},
    }


# ==================== ADMIN: RECALCULAR COMISSOES (RETROATIVO) ====================

class _RecalcBody(BaseModel):
    date_from: Optional[str] = None  # ISO date inclusive (YYYY-MM-DD)
    date_to: Optional[str] = None    # ISO date inclusive
    user_id: Optional[str] = None    # filtra por user_id (comprador)
    customer_email: Optional[str] = None  # filtra por email do comprador
    order_ids: Optional[List[str]] = None  # opcional, lista especifica
    force: bool = False              # Iter 41: se True, apaga comissoes existentes e recalcula


async def _list_orders_for_recalc(db, body: _RecalcBody):
    """Retorna orders pagos. Se body.force, retorna TODOS no filtro (mesmo que ja tenham
    comissoes — elas serao apagadas no apply). Caso contrario, apenas os que estao SEM
    comissao (comportamento original)."""
    q = {"payment_status": "paid"}
    if body.date_from:
        q.setdefault("created_at", {})["$gte"] = body.date_from + "T00:00:00"
    if body.date_to:
        q.setdefault("created_at", {})["$lte"] = body.date_to + "T23:59:59"
    if body.user_id:
        q["user_id"] = body.user_id
    if body.customer_email:
        cust = await db.users.find_one({"email": body.customer_email.strip().lower()}, {"_id": 0, "user_id": 1})
        if not cust:
            return []
        q["user_id"] = cust["user_id"]
    if body.order_ids:
        q["order_id"] = {"$in": body.order_ids}

    orders = await db.orders.find(q, {"_id": 0}).sort("created_at", -1).limit(2000).to_list(2000)
    if not orders:
        return []
    if body.force:
        return orders
    order_ids = [o["order_id"] for o in orders]
    have = await db.commissions.distinct("order_id", {"order_id": {"$in": order_ids}})
    have_set = set(have)
    return [o for o in orders if o["order_id"] not in have_set]


# Mantem nome antigo para compatibilidade com chamadas existentes
async def _list_orders_missing_commissions(db, body: _RecalcBody):
    return await _list_orders_for_recalc(db, body)


async def _build_recalc_preview(db, body: _RecalcBody):
    """Para cada order elegivel, simula compute_order_commissions e agrega o resultado."""
    settings = await get_settings(db)
    orders = await _list_orders_missing_commissions(db, body)
    by_user = {}  # user_id -> {name, email, total, count}
    affected_orders = []
    total_amount = 0.0
    total_commissions = 0
    for o in orders:
        cust = await db.users.find_one({"user_id": o.get("user_id")}, {"_id": 0}) if o.get("user_id") else None
        if not cust:
            affected_orders.append({
                "order_id": o["order_id"], "customer_name": o.get("customer_name"),
                "customer_email": o.get("customer_email"), "subtotal": o.get("subtotal"),
                "total": o.get("total"), "created_at": o.get("created_at"),
                "commissions_count": 0, "commissions_total": 0,
                "skipped_reason": "Comprador nao encontrado",
            })
            continue
        comms = await compute_order_commissions(db, o, cust, settings, mark_retroactive=False)
        order_total = round(sum(c["amount"] for c in comms), 2)
        affected_orders.append({
            "order_id": o["order_id"],
            "customer_name": o.get("customer_name") or cust.get("name"),
            "customer_email": o.get("customer_email") or cust.get("email"),
            "subtotal": o.get("subtotal"),
            "total": o.get("total"),
            "created_at": o.get("created_at"),
            "commissions_count": len(comms),
            "commissions_total": order_total,
            "commissions_breakdown": [
                {"user_id": c["user_id"], "type": c["type"], "generation": c["generation"],
                 "amount": c["amount"], "rate": c["rate"], "status": c.get("status"),
                 "program_active_at_creation": c.get("program_active_at_creation")}
                for c in comms
            ],
        })
        for c in comms:
            uid = c["user_id"]
            row = by_user.setdefault(uid, {"user_id": uid, "total": 0, "count": 0})
            row["total"] = round(row["total"] + c["amount"], 2)
            row["count"] += 1
        total_amount = round(total_amount + order_total, 2)
        total_commissions += len(comms)

    # Hidrata nomes/emails dos beneficiarios
    if by_user:
        async for u in db.users.find({"user_id": {"$in": list(by_user.keys())}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "network_type": 1}):
            by_user[u["user_id"]]["name"] = u.get("name")
            by_user[u["user_id"]]["email"] = u.get("email")
            by_user[u["user_id"]]["network_type"] = u.get("network_type")

    by_user_list = sorted(by_user.values(), key=lambda x: -x["total"])

    # Iter 40: split por status (pending = inscrito; pending_enrollment = aguardando)
    pending_count = 0
    pending_enrollment_count = 0
    pending_amount = 0.0
    pending_enrollment_amount = 0.0
    for o in affected_orders:
        for c in (o.get("commissions_breakdown") or []):
            if c.get("status") == "pending_enrollment":
                pending_enrollment_count += 1
                pending_enrollment_amount = round(pending_enrollment_amount + (c.get("amount") or 0), 2)
            else:
                pending_count += 1
                pending_amount = round(pending_amount + (c.get("amount") or 0), 2)

    return {
        "orders_eligible": len(orders),
        "orders_with_commissions": len([o for o in affected_orders if o["commissions_count"] > 0]),
        "orders_without_eligible_chain": len([o for o in affected_orders if o["commissions_count"] == 0]),
        "total_commissions": total_commissions,
        "total_amount": total_amount,
        "commissions_pending": pending_count,
        "commissions_pending_amount": pending_amount,
        "commissions_pending_enrollment": pending_enrollment_count,
        "commissions_pending_enrollment_amount": pending_enrollment_amount,
        "affected_orders": affected_orders,
        "beneficiaries": by_user_list,
    }


@app.post("/api/admin/recalc-commissions/preview")
async def admin_recalc_preview(request: Request, body: _RecalcBody, user: dict = Depends(require_admin())):
    """Modo SIMULAR: nao grava nada. Retorna resumo das comissoes que seriam criadas."""
    db = request.app.db
    return await _build_recalc_preview(db, body)


@app.post("/api/admin/recalc-commissions/apply")
async def admin_recalc_apply(request: Request, body: _RecalcBody, user: dict = Depends(require_admin())):
    """Modo APLICAR: cria comissoes retroativas para orders pagos sem comissao,
    seguindo a mesma regra do checkout (afiliado + MMN ate 6 geracoes via cadeia
    sponsor_id->network_sponsor_id, MMN com programa ativo).

    Cada commission criada recebe retroactive=True e recalc_batch_id=<batch>.
    Audit log em db.recalc_audit_log.
    """
    db = request.app.db
    settings = await get_settings(db)
    orders = await _list_orders_missing_commissions(db, body)
    if not orders:
        return {"success": True, "batch_id": None, "orders_processed": 0, "commissions_created": 0, "total_amount": 0}

    batch_id = gen_id("recalc_")
    all_docs = []
    processed_ids = []
    deleted_count = 0
    for o in orders:
        cust = await db.users.find_one({"user_id": o.get("user_id")}, {"_id": 0}) if o.get("user_id") else None
        if not cust:
            continue
        if body.force:
            # Iter 41/42: apaga apenas as comissoes "abertas" (pending/pending_enrollment) deste pedido.
            # Comissoes ja PAGAS (paid) ou SAQUEADAS (paid_out) sao preservadas como historico imutavel.
            del_res = await db.commissions.delete_many({
                "order_id": o["order_id"],
                "status": {"$in": ["pending", "pending_enrollment"]},
            })
            deleted_count += del_res.deleted_count
        else:
            if await db.commissions.count_documents({"order_id": o["order_id"]}) > 0:
                continue
        comms = await compute_order_commissions(db, o, cust, settings, mark_retroactive=True, batch_id=batch_id)
        if body.force:
            # Iter 42: nao recriar comissoes ja PAGAS (paid) nem SAQUEADAS (paid_out)
            # Sem isso, paid_out era ignorado e gerava DUPLICATAS no recalc force.
            existing_keys = set()
            async for ex in db.commissions.find(
                {"order_id": o["order_id"], "status": {"$in": ["paid", "paid_out"]}},
                {"_id": 0, "user_id": 1, "type": 1, "generation": 1}
            ):
                existing_keys.add((ex.get("user_id"), ex.get("type"), ex.get("generation")))
            comms = [c for c in comms if (c["user_id"], c["type"], c.get("generation")) not in existing_keys]
        if comms:
            all_docs.extend(comms)
            processed_ids.append(o["order_id"])

    total_amount = round(sum(d["amount"] for d in all_docs), 2)
    if all_docs:
        try:
            await db.commissions.insert_many(all_docs, ordered=False)
        except Exception as e:
            logger.warning(f"recalc insert_many partial failure: {e}")

    # Audit log
    try:
        await db.recalc_audit_log.insert_one({
            "batch_id": batch_id,
            "performed_by_user_id": user.get("user_id"),
            "performed_by_email": user.get("email"),
            "performed_at": now_iso(),
            "filters": body.dict(),
            "orders_processed": len(processed_ids),
            "commissions_created": len(all_docs),
            "total_amount": total_amount,
            "order_ids": processed_ids,
        })
    except Exception as e:
        logger.warning(f"recalc_audit_log insert failed: {e}")

    return {
        "success": True,
        "batch_id": batch_id,
        "orders_processed": len(processed_ids),
        "commissions_created": len(all_docs),
        "total_amount": total_amount,
    }


@app.get("/api/admin/recalc-commissions/history")
async def admin_recalc_history(request: Request, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    rows = await db.recalc_audit_log.find({}, {"_id": 0}).sort("performed_at", -1).limit(int(limit)).to_list(int(limit))
    return {"items": rows, "total": len(rows)}


# ==================== REVERT COMMISSIONS (super_admin only) ====================

class _RevertCommissionsBody(BaseModel):
    """Reverter comissoes pagas (paid|paid_out) -> pending.

    Pode receber qualquer combinacao de filtros (pelo menos UM precisa estar setado):
      - commission_ids: lista de IDs especificos (ex: ['com_xxx','com_yyy'])
      - order_ids: lista de pedidos (reverte TODAS as comissoes paid/paid_out desses pedidos)
      - user_id: reverte todas as comissoes do beneficiario
      - start / end: janela ISO (filtra por created_at)
      - status_in: por padrao ['paid','paid_out']; pode restringir a um deles
    Campo `confirm=True` eh obrigatorio para revertes em massa (>1 pedido).
    """
    commission_ids: Optional[List[str]] = None
    order_ids: Optional[List[str]] = None
    user_id: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    status_in: Optional[List[str]] = None  # default: ["paid","paid_out"]
    confirm: Optional[bool] = False


@app.post("/api/admin/commissions/revert/preview")
async def admin_commissions_revert_preview(request: Request, body: _RevertCommissionsBody, user: dict = Depends(require_super_admin())):
    """Mostra o que seria revertido sem persistir."""
    db = request.app.db
    q, err = _build_revert_query(body)
    if err:
        raise HTTPException(status_code=400, detail=err)
    cursor = db.commissions.find(q, {"_id": 0, "commission_id": 1, "user_id": 1, "customer_name": 1,
                                     "order_id": 1, "type": 1, "generation": 1, "amount": 1,
                                     "status": 1, "withdrawal_id": 1, "created_at": 1}).limit(2000)
    items = await cursor.to_list(2000)
    total = await db.commissions.count_documents(q)
    total_amount = round(sum(i.get("amount") or 0 for i in items), 2)
    affected_users = len({i.get("user_id") for i in items})
    affected_withdrawals = sorted({i.get("withdrawal_id") for i in items if i.get("withdrawal_id")})
    return {
        "total": total,
        "shown": len(items),
        "total_amount": total_amount,
        "affected_users": affected_users,
        "affected_withdrawals": affected_withdrawals,
        "items": items,
    }


@app.post("/api/admin/commissions/revert/apply")
async def admin_commissions_revert_apply(request: Request, body: _RevertCommissionsBody, user: dict = Depends(require_super_admin())):
    """Reverte status para pending e desvincula withdrawal_id.

    Para revertes em massa (>1 pedido afetado), exige confirm=True.
    """
    db = request.app.db
    q, err = _build_revert_query(body)
    if err:
        raise HTTPException(status_code=400, detail=err)

    # Conta pedidos afetados para regra de confirmacao
    distinct_orders = await db.commissions.distinct("order_id", q)
    if len(distinct_orders) > 1 and not body.confirm:
        raise HTTPException(status_code=400, detail=f"Esta operacao afeta {len(distinct_orders)} pedidos. Reenvie com confirm=true para confirmar.")

    # Snapshot pre-update para auditoria leve
    pre = await db.commissions.find(q, {"_id": 0, "commission_id": 1, "status": 1,
                                         "withdrawal_id": 1, "amount": 1}).to_list(5000)
    if not pre:
        return {"success": True, "modified": 0, "total_amount": 0, "affected_orders": 0}

    now = now_iso()
    res = await db.commissions.update_many(
        {"commission_id": {"$in": [p["commission_id"] for p in pre]}},
        {
            "$set": {
                "status": "pending",
                "reverted_at": now,
                "reverted_by_user_id": user.get("user_id"),
                "reverted_by_email": user.get("email"),
            },
            "$unset": {
                "paid_at": "",
                "paid_out_at": "",
                "withdrawal_id": "",
            },
        },
    )

    total_amount = round(sum(p.get("amount") or 0 for p in pre), 2)
    return {
        "success": True,
        "modified": res.modified_count,
        "total_amount": total_amount,
        "affected_orders": len(distinct_orders),
        "affected_withdrawals": sorted({p.get("withdrawal_id") for p in pre if p.get("withdrawal_id")}),
    }


def _build_revert_query(body: _RevertCommissionsBody):
    """Constroi o filtro Mongo para o revert. Retorna (query, error_msg|None)."""
    statuses = body.status_in or ["paid", "paid_out"]
    invalid = [s for s in statuses if s not in ("paid", "paid_out")]
    if invalid:
        return {}, f"status_in deve conter apenas 'paid' e/ou 'paid_out' (recebido: {invalid})"
    return _build_commissions_query(body, statuses)


def _build_approve_query(body: "_ApproveCommissionsBody"):
    """Filtro para aprovar (pending -> paid). Retorna (query, error|None)."""
    return _build_commissions_query(body, ["pending"])


def _build_commissions_query(body, statuses: list):
    q = {"status": {"$in": statuses}}
    has_filter = False
    if getattr(body, "commission_ids", None):
        q["commission_id"] = {"$in": body.commission_ids}
        has_filter = True
    if getattr(body, "order_ids", None):
        q["order_id"] = {"$in": body.order_ids}
        has_filter = True
    if getattr(body, "user_id", None):
        q["user_id"] = body.user_id
        has_filter = True
    if getattr(body, "start", None) or getattr(body, "end", None):
        rng = {}
        if body.start:
            rng["$gte"] = body.start if "T" in body.start else body.start + "T00:00:00"
        if body.end:
            rng["$lte"] = body.end if "T" in body.end else body.end + "T23:59:59"
        q["created_at"] = rng
        has_filter = True
    if not has_filter:
        return {}, "Forneca pelo menos um filtro: commission_ids, order_ids, user_id ou intervalo start/end."
    return q, None


# ==================== APPROVE COMMISSIONS (pending -> paid, super_admin only) ====================

class _ApproveCommissionsBody(BaseModel):
    """Aprovar comissoes pending -> paid manualmente.
    Aceita os mesmos filtros do revert (commission_ids/order_ids/user_id/start-end).
    """
    commission_ids: Optional[List[str]] = None
    order_ids: Optional[List[str]] = None
    user_id: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    confirm: Optional[bool] = False


@app.post("/api/admin/commissions/approve/preview")
async def admin_commissions_approve_preview(request: Request, body: _ApproveCommissionsBody, user: dict = Depends(require_super_admin())):
    db = request.app.db
    q, err = _build_approve_query(body)
    if err:
        raise HTTPException(status_code=400, detail=err)
    cursor = db.commissions.find(q, {"_id": 0, "commission_id": 1, "user_id": 1, "customer_name": 1,
                                     "order_id": 1, "type": 1, "generation": 1, "amount": 1,
                                     "status": 1, "created_at": 1}).limit(2000)
    items = await cursor.to_list(2000)
    total = await db.commissions.count_documents(q)
    total_amount = round(sum(i.get("amount") or 0 for i in items), 2)
    affected_users = len({i.get("user_id") for i in items})
    return {
        "total": total,
        "shown": len(items),
        "total_amount": total_amount,
        "affected_users": affected_users,
        "affected_withdrawals": [],  # nao afeta saques (pending nunca tem withdrawal_id)
        "items": items,
    }


@app.post("/api/admin/commissions/approve/apply")
async def admin_commissions_approve_apply(request: Request, body: _ApproveCommissionsBody, user: dict = Depends(require_super_admin())):
    """Marca comissoes pending como paid (manual)."""
    db = request.app.db
    q, err = _build_approve_query(body)
    if err:
        raise HTTPException(status_code=400, detail=err)

    distinct_orders = await db.commissions.distinct("order_id", q)
    if len(distinct_orders) > 1 and not body.confirm:
        raise HTTPException(status_code=400, detail=f"Esta operacao afeta {len(distinct_orders)} pedidos. Reenvie com confirm=true para confirmar.")

    pre = await db.commissions.find(q, {"_id": 0, "commission_id": 1, "amount": 1}).to_list(5000)
    if not pre:
        return {"success": True, "modified": 0, "total_amount": 0, "affected_orders": 0}

    now = now_iso()
    res = await db.commissions.update_many(
        {"commission_id": {"$in": [p["commission_id"] for p in pre]}},
        {
            "$set": {
                "status": "paid",
                "paid_at": now,
                "approved_by_user_id": user.get("user_id"),
                "approved_by_email": user.get("email"),
            },
            # Limpa marca de revert se a comissao tinha sido revertida antes
            "$unset": {"reverted_at": "", "reverted_by_user_id": "", "reverted_by_email": ""},
        },
    )

    total_amount = round(sum(p.get("amount") or 0 for p in pre), 2)
    return {
        "success": True,
        "modified": res.modified_count,
        "total_amount": total_amount,
        "affected_orders": len(distinct_orders),
        "affected_withdrawals": [],
    }


# ==================== /APPROVE ====================


# ==================== AFFILIATE / REFERRALS ====================

@app.get("/api/referrals/validate/{code}")
async def validate_referral_code(request: Request, code: str):
    """Valida codigo de indicacao publico - usado pela loja antes do checkout.
    Iter 39: tambem registra um click na collection `referral_clicks` para
    estatisticas do indicador na pagina /indique-ganhe.
    Iter 65: retorna `is_self` (usuario logado tentando usar o proprio link) e
    `already_sponsored` (usuario ja tem sponsor_id fixado) para o frontend
    ignorar o link e nao sobrescrever o cache de indicacao.
    """
    db = request.app.db
    code_norm = code.strip().upper()
    u = await db.users.find_one({"referral_code": code_norm, "status": "active"}, {"_id": 0, "password_hash": 0})
    if not u:
        return {"valid": False}
    # Iter 65: checagens contextuais para o usuario logado (se houver)
    is_self = False
    already_sponsored = False
    try:
        current = await get_optional_user(request)
    except Exception:
        current = None
    if current:
        if current.get("user_id") == u.get("user_id"):
            is_self = True
        if current.get("sponsor_id") and current.get("sponsor_id") != u.get("user_id"):
            already_sponsored = True
    # Registra clique (best-effort, nao bloqueia resposta) — ignora self-referral
    if not is_self:
        try:
            await db.referral_clicks.insert_one({
                "click_id": gen_id("clk_"),
                "code": code_norm,
                "owner_user_id": u.get("user_id"),
                "ip": (request.client.host if request.client else None),
                "user_agent": request.headers.get("user-agent", "")[:300],
                "referer": request.headers.get("referer", "")[:300],
                "created_at": now_iso(),
            })
        except Exception as e:
            logger.debug(f"referral_clicks insert error: {e}")
    return {
        "valid": True,
        "code": code_norm,
        "affiliate_name": u.get("name"),
        "is_self": is_self,
        "already_sponsored": already_sponsored,
    }

@app.get("/api/users/me/referrals")
async def my_referrals_list(request: Request, page: int = 1, limit: int = 20, user: dict = Depends(get_current_user)):
    """Iter 39: lista quem entrou pelo link do usuario logado, com status agregado:
    cadastrou, comprou (qtd/total), aderiu ao programa de beneficios.
    Tambem retorna sumario de cliques (total + ultimos 30 dias).
    """
    db = request.app.db
    uid = user["user_id"]

    # Cliques no link
    clicks_total = await db.referral_clicks.count_documents({"owner_user_id": uid})
    from datetime import timedelta
    since_30 = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    clicks_30 = await db.referral_clicks.count_documents({
        "owner_user_id": uid, "created_at": {"$gte": since_30}
    })

    # Lista de pessoas indicadas (sponsor_id = uid). Ordena por mais recente.
    q = {"sponsor_id": uid}
    total = await db.users.count_documents(q)
    skip = max(0, (page - 1) * limit)
    cursor = db.users.find(
        q,
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "created_at": 1,
         "referral_program_active": 1, "referral_enrollment_status": 1}
    ).sort("created_at", -1).skip(skip).limit(limit)
    indicated = await cursor.to_list(limit)

    # Para cada usuario, agrega pedidos pagos e total gasto
    paid_filter = {"$in": ["paid", "shipped", "delivered"]}
    enriched = []
    enrolled_total = 0
    purchasers_total = 0
    for u in indicated:
        agg = await db.orders.aggregate([
            {"$match": {"user_id": u["user_id"], "payment_status": paid_filter}},
            {"$group": {"_id": None, "count": {"$sum": 1}, "total": {"$sum": "$total"}}},
        ]).to_list(1)
        orders_count = agg[0]["count"] if agg else 0
        orders_total = round(agg[0]["total"], 2) if agg else 0
        if orders_count > 0:
            purchasers_total += 1
        enrolled = bool(u.get("referral_program_active") or u.get("referral_enrollment_status") in ("approved", "pending_approval"))
        if enrolled:
            enrolled_total += 1
        # Mascara o email para privacidade (ex.: ma****@gmail.com)
        email = u.get("email") or ""
        masked_email = email
        if email and "@" in email:
            local, _, domain = email.partition("@")
            if len(local) > 3:
                masked_email = local[:2] + "*" * max(2, len(local) - 4) + local[-2:] + "@" + domain
        enriched.append({
            "user_id": u["user_id"],
            "name": (u.get("name") or "").split(" ")[0] + (" " + (u.get("name") or "").split(" ")[-1][:1] + "." if len((u.get("name") or "").split(" ")) > 1 else ""),
            "email_masked": masked_email,
            "registered_at": u.get("created_at"),
            "orders_count": orders_count,
            "orders_total": orders_total,
            "has_purchases": orders_count > 0,
            "enrolled_in_program": enrolled,
            "enrollment_status": u.get("referral_enrollment_status"),
        })

    # Totais agregados (independente da paginacao)
    enrolled_count_full = await db.users.count_documents({
        "sponsor_id": uid,
        "$or": [
            {"referral_program_active": True},
            {"referral_enrollment_status": {"$in": ["approved", "pending_approval"]}},
        ],
    })
    # Compradores: precisa de aggregation (orders join) - faz lookup compacto
    purchasers_pipeline = [
        {"$match": {"sponsor_id": uid}},
        {"$lookup": {
            "from": "orders",
            "let": {"uid": "$user_id"},
            "pipeline": [
                {"$match": {"$expr": {"$and": [
                    {"$eq": ["$user_id", "$$uid"]},
                    {"$in": ["$payment_status", ["paid", "shipped", "delivered"]]},
                ]}}},
                {"$limit": 1},
            ],
            "as": "paid_orders",
        }},
        {"$match": {"paid_orders.0": {"$exists": True}}},
        {"$count": "n"},
    ]
    pres = await db.users.aggregate(purchasers_pipeline).to_list(1)
    purchasers_count_full = pres[0]["n"] if pres else 0

    return {
        "summary": {
            "clicks_total": clicks_total,
            "clicks_30d": clicks_30,
            "registered_count": total,
            "purchasers_count": purchasers_count_full,
            "enrolled_in_program_count": enrolled_count_full,
        },
        "users": enriched,
        "page": page,
        "limit": limit,
        "total": total,
        "pages": max(1, (total + limit - 1) // limit),
    }


@app.get("/api/users/me/referral")
async def my_referral(request: Request, start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(get_current_user)):
    db = request.app.db
    # referral_code agora so eh gerado quando usuario adere ao programa (via /referral-enrollment)
    has_program = bool(user.get("referral_program_active") and user.get("referral_code"))
    # Iter 49: filtro de periodo aplicavel a commissions.created_at
    date_range: Dict = {}
    if start:
        date_range["$gte"] = start + "T00:00:00"
    if end:
        date_range["$lte"] = end + "T23:59:59"
    # Estatisticas
    stats_match: Dict = {"user_id": user["user_id"]}
    if date_range:
        stats_match["created_at"] = date_range
    total_comm = await db.commissions.aggregate([
        {"$match": stats_match},
        {"$group": {"_id": "$status", "total": {"$sum": "$amount"}, "count": {"$sum": 1}}}
    ]).to_list(10)
    stats = {"pending": 0, "paid": 0, "cancelled": 0, "total_count": 0, "total_earned": 0}
    for s in total_comm:
        k = s["_id"] or "pending"
        stats[k] = round(s["total"], 2)
        stats["total_count"] += s["count"]
    # Total ganho considera comissões pagas e pendentes de envio
    stats["total_earned"] = round(stats.get("paid", 0) + stats.get("pending", 0), 2)
    # Total de pessoas indicadas
    referrals_count = await db.users.count_documents({"sponsor_id": user["user_id"]})
    # Iter 67: Saldo acumulado na conta considerando comissões ativas menos cashback já usado em compras
    cashback_info = await get_user_available_cashback(db, user["user_id"])
    account_balance = cashback_info["available_balance"]
    sent_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user["user_id"], "sent_to_card": True}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    # Historico detalhado de envios para o cartao (D+2)
    history_pipeline = [
        {"$match": {"user_id": user["user_id"], "sent_to_card": True}},
        {"$group": {
            "_id": {"batch_id": "$card_batch_id", "sent_at": "$sent_to_card_at"},
            "amount": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
        {"$sort": {"_id.sent_at": -1}},
        {"$limit": 50},
    ]
    raw = await db.commissions.aggregate(history_pipeline).to_list(50)
    card_history = []
    for r in raw:
        sent_at = r["_id"].get("sent_at")
        if not sent_at:
            continue
        try:
            sent_dt = datetime.fromisoformat(sent_at.replace("Z", "+00:00")) if isinstance(sent_at, str) else sent_at
            available_dt = sent_dt + timedelta(days=2)
        except Exception:
            available_dt = None
        card_history.append({
            "sent_at": sent_at,
            "available_at": available_dt.isoformat() if available_dt else None,
            "amount": round(r["amount"], 2),
            "commissions_count": r["count"],
        })
    return {
        "has_referral_program": has_program,
        "referral_code": user.get("referral_code") if has_program else None,
        "commission_rate": AFFILIATE_COMMISSION_RATE,
        "referrals_count": referrals_count,
        "stats": stats,
        "account_balance": account_balance,
        "cashback_available": account_balance,
        "cashback_accumulated": cashback_info["total_accumulated"],
        "cashback_used_in_purchases": cashback_info["total_used"],
        "max_discount_pct": 30,
        "can_use_in_checkout": True,
        "sent_to_card_total": round((sent_agg[0]["total"] if sent_agg else 0), 2),
        "card_history": card_history,
        "card_release_days": 2,
        "referral_enrollment": user.get("referral_enrollment"),
        "referral_enrollment_status": user.get("referral_enrollment_status"),
        "referral_rejected_reason": user.get("referral_rejected_reason"),
    }

@app.get("/api/users/me/commissions")
async def my_commissions(request: Request, page: int = 1, limit: int = 20, start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(get_current_user)):
    db = request.app.db
    # Iter 40: usuario nao ve comissoes em status pending_enrollment (geradas antes
    # dele se inscrever no programa). Quando ele ativa, sao promovidas para 'pending'.
    q: Dict = {"user_id": user["user_id"], "status": {"$ne": "pending_enrollment"}}
    if start:
        q.setdefault("created_at", {})["$gte"] = start + "T00:00:00"
    if end:
        q.setdefault("created_at", {})["$lte"] = end + "T23:59:59"
    total = await db.commissions.count_documents(q)
    comms = await db.commissions.find(q, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"commissions": comms, "total": total, "page": page}

# ==================== PAYMENT - MERCADO PAGO ====================

@app.get("/api/payments/config")
async def payments_config(request: Request):
    """Config publica do MP (env + public_key)."""
    return await payments_service.get_public_config(request.app.db)


@app.post("/api/payments/create/{order_id}")
async def create_payment(request: Request, order_id: str, user: dict = Depends(get_current_user)):
    db = request.app.db
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    if order["user_id"] != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")
    if order.get("payment_status") == "paid":
        raise HTTPException(status_code=400, detail="Pedido ja pago")
    if order.get("order_status") in ("cancelled", "written_off") or order.get("written_off"):
        raise HTTPException(status_code=400, detail="Pedido cancelado ou baixado por expiracao")

    order_total = float(order.get("total") or 0)
    if order_total <= 0.005:
        await mark_order_paid(db, order_id, payment_id=f"voucher_{uuid.uuid4().hex[:10]}", source="voucher")
        return {
            "order_id": order_id,
            "payment_id": None,
            "payment_url": None,
            "provider": "voucher",
            "paid": True,
        }

    provider = await payments_service.get_active_provider(db)

    items_full = order.get("items", []) + [{"product_id": "shipping", "name": "Frete", "price": float(order.get("shipping_cost") or 0), "quantity": 1}]
    items_full = [it for it in items_full if (it.get("price") or 0) > 0]

    voucher_used = float(order.get("voucher_used") or 0)
    discount_amount = float(order.get("discount_amount") or 0)
    cashback_discount = float(order.get("cashback_discount") or 0)
    warranty_bonus_amount = float(order.get("warranty_bonus_amount") or 0)
    total_discounts = round(voucher_used + discount_amount + cashback_discount + warranty_bonus_amount, 2)
    items_sum = round(sum(float(it.get("price") or it.get("unit_price") or 0) * int(it.get("quantity", 1) or 1) for it in items_full), 2)

    if (total_discounts > 0 or abs(items_sum - order_total) > 0.005) and order_total > 0:
        prod_names = [it.get("name") for it in order.get("items", []) if it.get("name")]
        short_id = str(order.get("order_id") or "")[-8:].upper()
        if len(prod_names) == 1:
            desc_title = f"{prod_names[0][:40]} (Pedido #{short_id})"
        elif len(prod_names) > 1:
            desc_title = f"Pedido #{short_id} ({len(prod_names)} itens)"
        else:
            desc_title = f"Pedido #{order.get('order_id')}"

        items_full = [{
            "product_id": order.get("order_id"),
            "name": desc_title,
            "price": round(order_total, 2),
            "quantity": 1,
        }]

    frontend_url = get_app_url()
    backend_url = os.environ.get("BACKEND_URL") or frontend_url

    if provider == "ipag":
        if not await ipag_service.is_ipag_configured(db):
            payment_id = f"mock_{uuid.uuid4().hex[:12]}"
            await db.orders.update_one(
                {"order_id": order_id},
                {"$set": {"payment_provider": "mock", "payment_id": payment_id, "payment_url": None}},
            )
            return {"order_id": order_id, "payment_id": payment_id, "payment_url": None, "provider": "mock"}

        pm = str(order.get("payment_method") or "pix").lower()
        payment_type = "pix"
        if pm in ("credit_card", "card"):
            payment_type = "card"
        elif pm == "boleto":
            payment_type = "boleto"

        try:
            res = await ipag_service.create_ipag_payment(
                db=db,
                order=order,
                user=user,
                payment_type=payment_type,
                payment_method=pm,
                frontend_url=frontend_url,
                backend_url=backend_url,
            )
        except Exception as e:
            logger.exception(f"Falha criando pagamento iPag para {order_id}: {e}")
            raise HTTPException(status_code=502, detail=f"Erro iPag: {e}")

        await db.orders.update_one(
            {"order_id": order_id},
            {"$set": {
                "payment_provider": "ipag",
                "payment_status": "pending",
                "payment_id": res["payment_id"],
                "payment_url": res.get("payment_url"),
                "pix_qrcode": res.get("pix_qrcode"),
                "pix_qrcode_url": res.get("pix_qrcode_url"),
                "boleto_url": res.get("boleto_url"),
                "ipag_environment": res.get("environment"),
            }},
        )
        return {
            "order_id": order_id,
            "payment_id": res["payment_id"],
            "payment_url": res.get("payment_url"),
            "pix_qrcode": res.get("pix_qrcode"),
            "pix_qrcode_url": res.get("pix_qrcode_url"),
            "boleto_url": res.get("boleto_url"),
            "provider": "ipag",
            "environment": res.get("environment"),
        }

    elif provider == "mercadopago":
        if not await payments_service.is_mp_configured(db):
            payment_id = f"mock_{uuid.uuid4().hex[:12]}"
            await db.orders.update_one(
                {"order_id": order_id},
                {"$set": {"payment_provider": "mock", "payment_id": payment_id, "payment_url": None}},
            )
            return {"order_id": order_id, "payment_id": payment_id, "payment_url": None, "provider": "mock"}

        try:
            pref = await payments_service.create_preference(db, order, user, items_full, frontend_url, backend_url)
        except Exception as e:
            logger.exception(f"Falha criando preferencia MP para {order_id}: {e}")
            raise HTTPException(status_code=502, detail=f"Erro MercadoPago: {e}")

        env = pref.get("environment")
        init_point = pref.get("sandbox_init_point") if env == "test" else pref.get("init_point")
        init_point = init_point or pref.get("init_point")

        await db.orders.update_one(
            {"order_id": order_id},
            {"$set": {
                "payment_provider": "mercadopago",
                "payment_id": pref["preference_id"],
                "payment_url": init_point,
                "mp_environment": env,
            }},
        )
        return {
            "order_id": order_id,
            "payment_id": pref["preference_id"],
            "payment_url": init_point,
            "provider": "mercadopago",
            "environment": env,
        }

    else:
        payment_id = f"mock_{uuid.uuid4().hex[:12]}"
        await db.orders.update_one(
            {"order_id": order_id},
            {"$set": {"payment_provider": "mock", "payment_id": payment_id, "payment_url": None}},
        )
        return {"order_id": order_id, "payment_id": payment_id, "payment_url": None, "provider": "mock"}


@app.post("/api/payments/mock/confirm/{order_id}")
async def mock_confirm_payment(request: Request, order_id: str, user: dict = Depends(get_current_user)):
    """Confirma pagamento manualmente (mock). Disponivel quando provider for mock ou ambiente for test/sandbox."""
    db = request.app.db
    provider = await payments_service.get_active_provider(db)
    if provider == "mercadopago":
        env = await payments_service.get_mp_environment(db)
        if env == "production" and await payments_service.is_mp_configured(db):
            raise HTTPException(status_code=403, detail="Mock indisponivel em producao com MercadoPago configurado")
    elif provider == "ipag":
        env = await ipag_service.get_ipag_environment(db)
        if env == "production" and await ipag_service.is_ipag_configured(db):
            raise HTTPException(status_code=403, detail="Mock indisponivel em producao com iPag configurado")

    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    if order["user_id"] != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")
    return await mark_order_paid(db, order_id, payment_id=order.get("payment_id") or f"mock_{uuid.uuid4().hex[:8]}", source="mock")


async def mark_order_paid(db, order_id: str, payment_id: Optional[str] = None, source: str = "mp"):
    """Helper centralizado: marca pedido como pago, cria nota, paga commissions, registra pontos, dispara email.

    Iter 58: **transicao atomica** para `payment_status=paid`. O gateway Mercado
    Pago costuma enviar mais de um webhook por pagamento em milissegundos; a
    checagem antiga (`find_one` -> `update_one`) permitia que ambos passassem o
    guard e disparassem comissoes/pontos duplicados. Agora usamos
    `find_one_and_update` condicional -> apenas um webhook 'vence' e roda os
    hooks; os demais recebem o pedido ja pago e retornam idempotentes.
    """
    updated = await db.orders.find_one_and_update(
        {"order_id": order_id, "payment_status": {"$ne": "paid"}},
        {"$set": {"payment_status": "paid", "order_status": "paid", "written_off": False, "paid_at": now_iso(), "payment_id": payment_id, "paid_via": source}},
        return_document=True,
    )
    if updated is None:
        # Ja estava pago (ou nao existe) -> nao roda hooks de novo
        return await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    # Nota fiscal
    fresh = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if fresh and not fresh.get("invoice_number"):
        inv = await issue_invoice(db, fresh)
        await db.orders.update_one(
            {"order_id": order_id},
            {"$set": {"invoice_number": inv["number"], "invoice_issued_at": inv["issued_at"]}},
        )
    # Iter 42c: comissoes NAO transitam mais para "paid" automaticamente.
    # Iter 42d: cria as comissoes (status pending|pending_enrollment) ao confirmar pagamento.
    await _create_commissions_for_paid_order(db, order_id)
    # Iter 66 (Convenio): comissoes de propagandista (gen1 funcionarios + gen2 indicacoes)
    try:
        await convenio_routes.create_propagandista_commissions_for_order(db, await db.orders.find_one({"order_id": order_id}, {"_id": 0}) or {})
    except Exception as e:
        logger.error(f"Falha ao criar propagandista commissions: {e}")
    # Pontos
    await register_points_from_order(db, order_id)
    # Email
    final = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    order_user = await db.users.find_one({"user_id": final.get("user_id")}, {"_id": 0, "password_hash": 0}) if final else None
    if final and order_user and order_user.get("email"):
        asyncio.create_task(email_service.trigger(db, "order_paid", order_user["email"], order_ctx(final, order_user)))
    # Fatura detalhada para email configurado no admin
    if final and order_user:
        asyncio.create_task(_send_admin_invoice_if_configured(db, final, order_user))
    # Iter 67: dispara pedido pago para a Opery (ERP) — outbound assincrono
    if final:
        opery_service.schedule_outbound(db, final)
    return final


async def register_points_from_order(db, order_id: str):
    """Registra logs de pontos para cada item com points_value > 0.
    Iter 53: respeita flags `skip_points` (nao gera logs) e `skip_maxx_sync`
    (gera logs mas nao dispara realtime para Maxx). Sao setadas no PDV admin
    para permitir vendas de balcao/ajustes sem impactar rede/pontuacao.

    Iter 58: **guard atomico** contra race conditions. Webhooks do Mercado Pago
    (e outros gatilhos concorrentes) podiam invocar essa funcao duas vezes em
    milissegundos, cada chamada passando pelo check antigo (find_one) antes da
    outra inserir logs, resultando em ENVIO DUPLICADO de pontos para a Maxx.
    Agora usamos `find_one_and_update` com filtro `points_registered != True`
    -> apenas UMA invocacao consegue marcar o pedido; as demais retornam.
    """
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        return
    if o.get("skip_points"):
        return
    # Iter 58: guarda atomica — vence quem conseguir setar points_registered=True
    won = await db.orders.find_one_and_update(
        {"order_id": order_id, "points_registered": {"$ne": True}},
        {"$set": {"points_registered": True, "points_registered_at": now_iso()}},
    )
    if won is None:
        # Outra invocacao concorrente ja registrou. Idempotente.
        return
    # Iter 58: safety net legado — se por algum motivo ha logs pre-existentes
    # (pedidos antigos criados antes deste guard), nao duplica.
    existing = await db.points_log.find_one({"order_id": order_id})
    if existing:
        return
    user = await db.users.find_one({"user_id": o["user_id"]}, {"_id": 0, "password_hash": 0})
    if not user:
        return
    logs = []
    _order_tenant = o.get("tenant") or tenant_service.DEFAULT_TENANT
    for it in o.get("items", []):
        pv = float(it.get("points_value") or 0)
        if pv <= 0:
            continue
        qty = int(it.get("quantity") or 1)
        total_points = round(pv * qty, 2)
        logs.append({
            "log_id": gen_id("pts_"),
            "user_id": user["user_id"],
            "user_name": user.get("name"),
            "user_email": user.get("email"),
            "user_external_id": user.get("external_id"),
            "order_id": order_id,
            "product_id": it.get("product_id"),
            "product_name": it.get("name"),
            "quantity": qty,
            "points_per_unit": pv,
            "points_total": total_points,
            "registered_at": now_iso(),
            "applied_externally": False,
            "tenant": _order_tenant,
        })
    if logs:
        await db.points_log.insert_many(logs)

        # Iter 37: Pontos espelhados para o sponsor direto (1a geracao) se ele for Equipe 1.
        # Cada produto comprado pelo cliente final tambem gera os mesmos pontos no sponsor
        # de Equipe 1, para ser enviado a Maxx no nome do leader.
        sponsor_id = user.get("sponsor_id")
        if sponsor_id:
            sponsor = await db.users.find_one({"user_id": sponsor_id}, {"_id": 0, "password_hash": 0})
            if sponsor and sponsor.get("network_type") == NETWORK_1:
                mirrored = []
                for it in o.get("items", []):
                    pv = float(it.get("points_value") or 0)
                    if pv <= 0:
                        continue
                    qty = int(it.get("quantity") or 1)
                    total_points = round(pv * qty, 2)
                    mirrored.append({
                        "log_id": gen_id("pts_"),
                        "user_id": sponsor["user_id"],
                        "user_name": sponsor.get("name"),
                        "user_email": sponsor.get("email"),
                        "user_external_id": sponsor.get("external_id"),
                        "order_id": order_id,
                        "product_id": it.get("product_id"),
                        "product_name": it.get("name"),
                        "quantity": qty,
                        "points_per_unit": pv,
                        "points_total": total_points,
                        "registered_at": now_iso(),
                        "applied_externally": False,
                        # Marca a origem para auditoria
                        "source": "team1_indicated",
                        "indicated_user_id": user["user_id"],
                        "indicated_user_name": user.get("name"),
                        "tenant": _order_tenant,
                    })
                if mirrored:
                    await db.points_log.insert_many(mirrored)
                    logs = logs + mirrored  # consolida para envio a Maxx

        # Realtime sync para Maxx (best-effort, nao bloqueia)
        # Iter 53: respeita `skip_maxx_sync` no pedido (PDV admin).
        if o.get("skip_maxx_sync"):
            return
        try:
            await maxx_service.trigger_realtime(db, [l["log_id"] for l in logs])
        except Exception as e:
            logger.warning(f"trigger_realtime maxx falhou: {e}")

@app.post("/api/integrations/igvd/voucher/sandbox")
async def igvd_voucher_sandbox(request: Request):
    """Iter 48: endpoint de SANDBOX para a IGVD validar conexao sem aplicar
    nada de verdade. Valida a mesma `x-Api-Key`, faz parsing do payload e
    devolve um JSON simulado seguindo o contrato. NAO grava em `igvd_vouchers`
    nem altera saldo de usuario."""
    db = request.app.db
    cfg = await igvd_service.get_config(db)
    expected = (cfg.get("igvd_voucher_secret") or "").strip()
    received = (request.headers.get("x-api-key") or request.headers.get("x-Api-Key") or "").strip()
    if not expected or not received or received != expected:
        raise HTTPException(status_code=401, detail="x-Api-Key invalida ou ausente")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON invalido")
    voucher = payload.get("voucher") or {}
    lic = payload.get("licenciado") or {}
    code = (voucher.get("code") or "").strip()
    if not code:
        raise HTTPException(status_code=400, detail="voucher.code obrigatorio")
    amount_cents = int(voucher.get("amount_cents") or 0)
    if amount_cents <= 0 and not voucher.get("amount_brl"):
        raise HTTPException(status_code=400, detail="voucher.amount_cents ou voucher.amount_brl obrigatorio")
    return {
        "success": True,
        "sandbox": True,
        "user_id": None,
        "voucher_code": code,
        "credited_amount_cents": amount_cents,
        "status": "simulated",
        "message": "Conexao OK. Payload aceito (sandbox: nada foi gravado).",
        "echo": {
            "adesao_id": payload.get("adesao_id"),
            "licenciado_email": (lic.get("email") or "").lower(),
            "licenciado_cpf_digits": re.sub(r"\D", "", lic.get("cpf") or ""),
            "idempotency_key": request.headers.get("Idempotency-Key") or request.headers.get("idempotency-key"),
        },
    }


async def _post_igvd_order_created(db, order_id: str):
    """Iter 48f: replica os efeitos colaterais que um pedido pago normal tem
    (comissoes / cashback pro sponsor, pontos Maxx pro leader, fatura por email).
    Chamado apos criacao de pedido gerado pela integracao IGVD."""
    try:
        # 1. Comissoes para o sponsor (cashback pra Sheila quando Raquel compra)
        await _create_commissions_for_paid_order(db, order_id)
    except Exception as e:
        logger.warning(f"[IGVD] falha criando comissoes p/ {order_id}: {e}")
    try:
        # 2. Pontos (Maxx: sponsor Equipe 1 recebe pontos espelhados)
        await register_points_from_order(db, order_id)
    except Exception as e:
        logger.warning(f"[IGVD] falha registrando pontos p/ {order_id}: {e}")
    try:
        # 3. Fatura detalhada por email pro time de logistica
        order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
        order_user = await db.users.find_one({"user_id": order.get("user_id")}, {"_id": 0, "password_hash": 0}) if order else None
        if order and order_user:
            await _send_admin_invoice_if_configured(db, order, order_user)
    except Exception as e:
        logger.warning(f"[IGVD] falha enviando fatura p/ {order_id}: {e}")


@app.post("/api/integrations/igvd/voucher")
async def igvd_voucher_webhook(request: Request):
    """Iter 48: webhook publico chamado pela IGVD apos pagamento do kit de adesao.
    Recebe codigo voucher + valor + dados do licenciado. Aplica saldo voucher
    no user identificado por CPF/email; se ainda nao existe, fica pendente.
    Autenticacao: header x-Api-Key deve casar com settings.igvd_voucher_secret.
    Idempotencia: header Idempotency-Key (recomendado: `adesao-{adesao_id}-oxx`)
    OU voucher.code unico."""
    db = request.app.db
    cfg = await igvd_service.get_config(db)
    if not cfg.get("igvd_voucher_enabled"):
        raise HTTPException(status_code=503, detail="Webhook IGVD desativado")
    expected = (cfg.get("igvd_voucher_secret") or "").strip()
    received = (request.headers.get("x-api-key") or request.headers.get("x-Api-Key") or "").strip()
    if not expected or not received or received != expected:
        raise HTTPException(status_code=401, detail="x-Api-Key invalida ou ausente")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON invalido")
    idem = request.headers.get("Idempotency-Key") or request.headers.get("idempotency-key")
    try:
        out = await igvd_service.ingest_voucher(db, payload, idem)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Iter 48f: se um pedido acabou de ser criado, dispara efeitos colaterais
    # (comissoes/cashback pro sponsor, pontos Maxx, fatura detalhada por email)
    order_id = out.get("order_id") if isinstance(out, dict) else None
    if order_id and not out.get("duplicate"):
        await _post_igvd_order_created(db, order_id)
    return out


# ==================== IGVD USER LOOKUP (Iter 56) ====================

class IgvdUserLookupIn(BaseModel):
    email: str


async def _igvd_lookup_authz(request: Request):
    """Autenticacao compartilhada por produção e sandbox: x-Api-Key deve casar
    com settings.igvd_voucher_secret (mesma chave da integração já existente).
    """
    db = request.app.db
    cfg = await igvd_service.get_config(db)
    expected = (cfg.get("igvd_voucher_secret") or "").strip()
    received = (request.headers.get("x-api-key") or request.headers.get("x-Api-Key") or "").strip()
    if not expected or not received or received != expected:
        raise HTTPException(status_code=401, detail="x-Api-Key invalida ou ausente")
    return db


async def _log_igvd_lookup(db, endpoint: str, email: str, result: Dict, request: Request):
    """Log de auditoria (coleção igvd_lookup_logs)."""
    try:
        await db.igvd_lookup_logs.insert_one({
            "endpoint": endpoint,  # 'production' | 'sandbox'
            "email": (email or "").strip().lower(),
            "found": bool(result.get("found")),
            "matched_user_id": (result.get("user") or {}).get("user_id"),
            "matched_leader_id": (result.get("leader") or {}).get("user_id"),
            "sponsor_source": result.get("sponsor_source"),
            "ip": request.headers.get("x-forwarded-for") or (request.client.host if request.client else None),
            "user_agent": request.headers.get("user-agent") or "",
            "request_id": request.headers.get("x-request-id") or request.headers.get("Idempotency-Key"),
            "at": now_iso(),
        })
    except Exception as e:
        logger.warning(f"[IGVD-lookup] falha ao gravar log: {e}")


@app.post("/api/integrations/igvd/user-lookup/sandbox")
async def igvd_user_lookup_sandbox(request: Request, body: IgvdUserLookupIn):
    """Iter 56: SANDBOX — mesmo contrato do endpoint de produção, porém não
    consulta o banco de usuários reais. Devolve um payload simulado válido
    para a IGVD validar o contrato/autenticação sem efeitos colaterais.
    Autenticação: header `x-Api-Key` = `settings.igvd_voucher_secret`.
    """
    db = await _igvd_lookup_authz(request)
    email = (body.email or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="email inválido")
    result = {
        "found": True,
        "sandbox": True,
        "user": {"user_id": "5180", "name": "Usuário Simulado", "email": email, "network_type": "customer"},
        "leader": {"user_id": "4309", "name": "Líder Simulado", "email": "leader.sandbox@example.com", "network_type": "network_1"},
        "sponsor_source": "network_sponsor_id",
        "message": "Sandbox: nada foi consultado no banco. Contrato validado.",
    }
    await _log_igvd_lookup(db, "sandbox", email, result, request)
    return result


@app.post("/api/integrations/igvd/user-lookup")
async def igvd_user_lookup(request: Request, body: IgvdUserLookupIn):
    """Iter 56: PRODUÇÃO — dado o e-mail do licenciado, retorna:
      - user_id + nome/network_type
      - leader (patrocinador): user_id + nome/email/network_type
      - sponsor_source: qual campo do user apontou pro líder
    Autenticação: header `x-Api-Key` = `settings.igvd_voucher_secret`.
    Log de auditoria em `igvd_lookup_logs`.
    """
    db = await _igvd_lookup_authz(request)
    email = (body.email or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="email inválido")
    result = await igvd_service.lookup_user_by_email(db, email)
    await _log_igvd_lookup(db, "production", email, result, request)
    return result


@app.get("/api/admin/igvd/lookup-logs")
async def admin_igvd_lookup_logs(request: Request, page: int = 1, limit: int = 30, user: dict = Depends(require_admin())):
    """Painel admin: histórico de lookups (Iter 56)."""
    db = request.app.db
    total = await db.igvd_lookup_logs.count_documents({})
    items = await db.igvd_lookup_logs.find({}, {"_id": 0}).sort("at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"items": items, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit)}


# ==================== NETWORK SUPPRESSION (Iter 59) ====================

@app.post("/api/admin/network-suppression/upload")
async def admin_ns_upload(
    request: Request,
    file: UploadFile = File(...),
    reference_month: Optional[str] = Form(None),
    user: dict = Depends(require_admin()),
):
    """Sobe .xls/.xlsx de cancelados da Ozoxx e cria um lote em status=draft.
    NAO aplica nada — retorna preview para o admin conferir e confirmar depois.
    """
    db = request.app.db
    fname = (file.filename or "").lower()
    if not (fname.endswith(".xls") or fname.endswith(".xlsx")):
        raise HTTPException(status_code=400, detail="Arquivo deve ser .xls ou .xlsx")
    data = await file.read()
    if not data or len(data) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Arquivo vazio ou maior que 20 MB")
    try:
        result = await network_suppression_service.build_preview(
            db, data, file.filename or "planilha.xlsx", user, reference_month=reference_month,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        # Iter 66.5: log com stacktrace para diagnosticar em producao
        logger.exception(f"[network-suppression] falha ao processar upload: {e}")
        raise HTTPException(status_code=500, detail=f"Falha ao processar planilha: {type(e).__name__}: {e}")
    return result


@app.get("/api/admin/network-suppression/batches")
async def admin_ns_list_batches(request: Request, page: int = 1, limit: int = 30, user: dict = Depends(require_admin())):
    db = request.app.db
    return await network_suppression_service.list_batches(db, page=page, limit=limit)


@app.get("/api/admin/network-suppression/batches/{batch_id}")
async def admin_ns_get_batch(request: Request, batch_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    detail = await network_suppression_service.get_batch_detail(db, batch_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Lote nao encontrado")
    return detail


@app.post("/api/admin/network-suppression/batches/{batch_id}/apply")
async def admin_ns_apply(request: Request, batch_id: str, user: dict = Depends(require_super_admin())):
    db = request.app.db
    try:
        r = await network_suppression_service.apply_batch(db, batch_id, user)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, **r}


@app.post("/api/admin/network-suppression/batches/{batch_id}/revert")
async def admin_ns_revert(request: Request, batch_id: str, user: dict = Depends(require_super_admin())):
    db = request.app.db
    try:
        r = await network_suppression_service.revert_batch(db, batch_id, user)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, **r}


@app.delete("/api/admin/network-suppression/batches/{batch_id}")
async def admin_ns_delete_draft(request: Request, batch_id: str, user: dict = Depends(require_super_admin())):
    db = request.app.db
    try:
        ok = await network_suppression_service.delete_draft(db, batch_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Lote nao encontrado")
    return {"ok": True}


@app.get("/api/admin/igvd/vouchers")
async def admin_list_igvd_vouchers(request: Request, status: Optional[str] = None, page: int = 1, limit: int = 30, user: dict = Depends(require_admin())):
    db = request.app.db
    q = {}
    if status:
        q["status"] = status
    total = await db.igvd_vouchers.count_documents(q)
    items = await db.igvd_vouchers.find(q, {"_id": 0, "raw_payload": 0}).sort("received_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"items": items, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit)}


@app.post("/api/admin/igvd/vouchers/retry-pending")
async def admin_retry_igvd_pending(request: Request, user: dict = Depends(require_admin())):
    """Iter 48: reprocessa todos vouchers IGVD pendentes — util se admin acabou
    de cadastrar manualmente o user e quer aplicar agora."""
    db = request.app.db
    pending = await db.igvd_vouchers.find({"status": "pending"}, {"_id": 0}).to_list(500)
    applied = 0
    for v in pending:
        u = await igvd_service._find_user(db, v.get("licenciado_email") or "", v.get("licenciado_cpf_digits") or "")
        if not u:
            lic = {
                "email": v.get("licenciado_email"),
                "full_name": v.get("licenciado_name"),
                "cpf_digits": v.get("licenciado_cpf_digits"),
                "phone": v.get("licenciado_phone"),
                "birth_date": v.get("licenciado_birth_date"),
                "address": v.get("licenciado_address") or {},
            }
            u = await igvd_service._auto_create_user_from_igvd(db, lic)
        if u:
            res = await igvd_service._apply_voucher_to_user(db, v, u["user_id"])
            if res.get("status") == "applied" and res.get("order_id"):
                applied += 1
                await _post_igvd_order_created(db, res["order_id"])
    return {"scanned": len(pending), "applied": applied, "still_pending": len(pending) - applied}


class IgvdReprocessOrderBody(BaseModel):
    order_id: str


@app.post("/api/admin/igvd/reprocess-order")
async def admin_igvd_reprocess_order(request: Request, body: IgvdReprocessOrderBody, user: dict = Depends(require_admin())):
    """Iter 49: dispara os hooks pos-pagamento (comissoes/cashback, pontos Maxx, fatura)
    para um pedido IGVD antigo, identificado pelo `order_id` completo (ex: ord_10e6a477abcd)
    ou pelos ultimos 8 caracteres (ex: 10E6A477). Idempotente: comissoes ja existentes
    nao sao duplicadas; pontos usam log proprio; fatura sempre reenvia se configurada.
    """
    db = request.app.db
    raw = (body.order_id or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="order_id obrigatorio")
    # Remove '#' prefix e converte para lowercase
    q = raw.lstrip("#").strip()
    # Tenta match exato primeiro (case-insensitive)
    order = await db.orders.find_one({"order_id": q}, {"_id": 0})
    if not order:
        # Tenta suffix (o ID renderizado no UI e' last-8 uppercase).
        # Prefere IGVD orders na busca por suffix + ordena por created_at DESC
        # para determinismo em caso de colisao improvavel.
        order = await db.orders.find_one(
            {
                "order_id": {"$regex": f"{re.escape(q)}$", "$options": "i"},
                "igvd_voucher_code": {"$ne": None},
            },
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if not order:
            # fallback sem restringir a IGVD (para dar mensagem clara "nao e' IGVD")
            order = await db.orders.find_one(
                {"order_id": {"$regex": f"{re.escape(q)}$", "$options": "i"}},
                {"_id": 0},
                sort=[("created_at", -1)],
            )
    if not order:
        raise HTTPException(status_code=404, detail=f"Pedido nao encontrado (busca: {raw})")
    order_id = order["order_id"]
    if not order.get("igvd_voucher_code"):
        raise HTTPException(status_code=400, detail=f"Pedido {order_id} nao e' um pedido IGVD (sem igvd_voucher_code)")
    if order.get("payment_status") != "paid":
        raise HTTPException(status_code=400, detail=f"Pedido {order_id} nao esta pago (status={order.get('payment_status')})")
    # Estado antes do reprocess (para o UI mostrar o que foi feito)
    commissions_before = await db.commissions.count_documents({"order_id": order_id})
    points_before = await db.points_log.count_documents({"order_id": order_id})
    await _post_igvd_order_created(db, order_id)
    commissions_after = await db.commissions.count_documents({"order_id": order_id})
    points_after = await db.points_log.count_documents({"order_id": order_id})
    return {
        "success": True,
        "order_id": order_id,
        "short_id": order_id[-8:].upper(),
        "commissions_created": commissions_after - commissions_before,
        "commissions_total": commissions_after,
        "points_created": points_after - points_before,
        "points_total": points_after,
        "voucher_code": order.get("igvd_voucher_code"),
    }


# ==================== ADMIN MULTIPLIER CAMPAIGN (Iter 54) ====================

class MultiplierCampaignCfg(BaseModel):
    enabled: Optional[bool] = None
    value: Optional[float] = None
    started_at: Optional[str] = None  # ISO YYYY-MM-DD (marca o mes de arranque)
    goals: Optional[Dict[str, float]] = None  # {"YYYY-MM": R$}


@app.get("/api/admin/multiplier-campaign")
async def admin_multiplier_cfg(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    cfg = await multiplier_campaign._load_campaign_cfg(db)
    return cfg


@app.put("/api/admin/multiplier-campaign")
async def admin_update_multiplier_cfg(request: Request, body: MultiplierCampaignCfg, user: dict = Depends(require_admin())):
    db = request.app.db
    update: Dict = {}
    if body.enabled is not None:
        update["multiplier_campaign_enabled"] = bool(body.enabled)
    if body.value is not None:
        v = float(body.value)
        if v < 1.0 or v > 20.0:
            raise HTTPException(status_code=400, detail="Multiplicador deve estar entre 1.0 e 20.0")
        update["multiplier_campaign_value"] = round(v, 3)
    if body.started_at is not None:
        # aceita YYYY-MM-DD; se veio vazio, limpa
        s = (body.started_at or "").strip()
        if s and not re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            raise HTTPException(status_code=400, detail="started_at deve estar em formato YYYY-MM-DD")
        update["multiplier_campaign_started_at"] = s or None
    if body.goals is not None:
        clean: Dict[str, float] = {}
        for k, v in body.goals.items():
            if re.match(r"^\d{4}-\d{2}$", str(k)):
                try:
                    fv = float(v)
                    if fv > 0:
                        clean[k] = round(fv, 2)
                except (TypeError, ValueError):
                    pass
        update["multiplier_campaign_goals"] = clean
    if not update:
        raise HTTPException(status_code=400, detail="Nenhum campo enviado")
    await db.settings.update_one({"_id": "global"}, {"$set": update}, upsert=True)
    logger.info(f"Admin {user['user_id']} atualizou campanha multiplicador: {list(update.keys())}")
    return await multiplier_campaign._load_campaign_cfg(db)


@app.post("/api/admin/multiplier-campaign/reprocess")
async def admin_multiplier_reprocess(request: Request, month: Optional[str] = None, user: dict = Depends(require_admin())):
    db = request.app.db
    mk = month or multiplier_campaign.month_key()
    if not re.match(r"^\d{4}-\d{2}$", mk):
        raise HTTPException(status_code=400, detail="month deve ser YYYY-MM")
    res = await multiplier_campaign.evaluate_month(db, mk)
    logger.info(f"Admin {user['user_id']} reprocessou multiplicador mes {mk}: {res}")
    return res


@app.get("/api/admin/multiplier-campaign/stats")
async def admin_multiplier_stats(request: Request, month: Optional[str] = None, user: dict = Depends(require_admin())):
    db = request.app.db
    mk = month or multiplier_campaign.month_key()
    return await multiplier_campaign.admin_stats(db, mk)


@app.get("/api/admin/multiplier-campaign/users")
async def admin_multiplier_users(request: Request, month: Optional[str] = None, filter: str = "all", search: Optional[str] = None, limit: int = 200, user: dict = Depends(require_admin())):
    db = request.app.db
    mk = month or multiplier_campaign.month_key()
    rows = await multiplier_campaign.admin_list_users(db, mk, filter, search, limit)
    return {"month": mk, "filter": filter, "users": rows}


@app.get("/api/users/me/multiplier")
async def my_multiplier(request: Request, user: dict = Depends(get_current_user)):
    db = request.app.db
    return await multiplier_campaign.user_snapshot(db, user["user_id"])



@app.post("/api/payments/webhook/mercadopago")
async def mp_webhook(request: Request):
    """Webhook MercadoPago: valida assinatura, busca payment, marca pedido como pago."""
    db = request.app.db
    raw = await request.body()
    x_signature = request.headers.get("x-signature")
    x_request_id = request.headers.get("x-request-id")
    try:
        body = await request.json()
    except Exception:
        body = {}
    data_id = (body.get("data") or {}).get("id") or request.query_params.get("data.id") or request.query_params.get("id")

    valid = await payments_service.verify_webhook_signature(db, raw, x_signature, x_request_id, str(data_id) if data_id else None)
    log_entry = {
        "log_id": gen_id("mphook_"),
        "received_at": now_iso(),
        "type": body.get("type") or body.get("topic") or request.query_params.get("topic"),
        "data_id": data_id,
        "valid_signature": valid,
        "raw_body": body,
        "query": dict(request.query_params),
    }
    if not valid:
        log_entry["error"] = "invalid_signature"
        await db.payment_webhook_logs.insert_one(log_entry)
        try:
            await ipag_service.record_payment_log(
                db=db,
                provider="mercadopago",
                direction="incoming",
                action="webhook_invalid_signature",
                data_id=str(data_id) if data_id else None,
                environment="production",
                endpoint="/api/payments/webhook/mercadopago",
                method="POST",
                status_code=401,
                success=False,
                request_payload={"body": body, "query": dict(request.query_params)},
                response_payload=log_entry,
                headers_received={k: v for k, v in request.headers.items() if k.lower().startswith(("x-", "content-"))},
                error_message="Invalid signature",
            )
        except Exception:
            pass
        raise HTTPException(status_code=401, detail="Invalid signature")

    notif_type = body.get("type") or body.get("topic") or request.query_params.get("topic")
    if notif_type == "payment" and data_id:
        details = await payments_service.get_payment_details(db, str(data_id))
        log_entry["payment_details"] = {
            "id": details.get("id") if details else None,
            "status": details.get("status") if details else None,
            "external_reference": details.get("external_reference") if details else None,
        }
        if details:
            order_id = details.get("external_reference")
            status_mp = details.get("status")
            # Iter 66.3 (Convenio): faturamento consolidado da empresa
            if order_id and order_id.startswith("billing:") and status_mp == "approved":
                billing_id = order_id.split(":", 1)[1]
                await db.company_billings.update_one(
                    {"billing_id": billing_id},
                    {"$set": {"status": "paid", "paid_at": now_iso(), "mp_payment_id": str(details.get("id"))}},
                )
                await db.payroll_charges.update_many(
                    {"billing_id": billing_id},
                    {"$set": {"status": "paid", "paid_at": now_iso()}},
                )
                log_entry["action"] = "billing_marked_paid"
            elif order_id and status_mp == "approved":
                await mark_order_paid(db, order_id, payment_id=str(details.get("id")), source="mercadopago")
                log_entry["action"] = "marked_paid"
            elif order_id and status_mp in ("rejected", "cancelled"):
                await db.orders.update_one({"order_id": order_id}, {"$set": {"payment_status": status_mp}})
                log_entry["action"] = f"set_{status_mp}"

    await db.payment_webhook_logs.insert_one(log_entry)
    try:
        mp_order_ref = None
        if "payment_details" in log_entry and isinstance(log_entry["payment_details"], dict):
            mp_order_ref = log_entry["payment_details"].get("external_reference")
        await ipag_service.record_payment_log(
            db=db,
            provider="mercadopago",
            direction="incoming",
            action=f"webhook_{notif_type or 'notification'}",
            order_id=mp_order_ref,
            data_id=str(data_id) if data_id else None,
            environment="production",
            endpoint="/api/payments/webhook/mercadopago",
            method="POST",
            status_code=200,
            success=True,
            request_payload={"body": body, "query": dict(request.query_params)},
            response_payload=log_entry,
            headers_received={k: v for k, v in request.headers.items() if k.lower().startswith(("x-", "content-"))},
        )
    except Exception as e:
        logger.warning(f"Erro ao salvar payment_log MP webhook: {e}")
    return {"received": True}


@app.api_route("/api/payments/webhook/ipag", methods=["GET", "POST"])
async def ipag_webhook(request: Request):
    """Webhook / Callback iPag: processa notificacao de alteracao de status de pagamento."""
    db = request.app.db
    body = {}
    content_type = request.headers.get("content-type", "").lower()
    if "application/json" in content_type:
        try:
            body = await request.json()
        except Exception:
            body = {}
    elif "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
        try:
            form = await request.form()
            body = dict(form)
        except Exception:
            body = {}
    else:
        try:
            body = await request.json()
        except Exception:
            try:
                form = await request.form()
                body = dict(form)
            except Exception:
                body = {}

    query_params = dict(request.query_params)
    payload = {**query_params, **body}

    header_event = request.headers.get("x-ipag-event") or request.headers.get("x-event") or ""

    data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    attr_obj = payload.get("attributes") if isinstance(payload.get("attributes"), dict) else {}
    trans_obj = payload.get("transaction") if isinstance(payload.get("transaction"), dict) else {}
    trans_attr = trans_obj.get("attributes") if isinstance(trans_obj.get("attributes"), dict) else {}

    order_id = (
        payload.get("order_id")
        or payload.get("external_code")
        or payload.get("reference")
        or payload.get("custom_id")
        or data_obj.get("order_id")
        or data_obj.get("external_code")
        or attr_obj.get("order_id")
        or attr_obj.get("external_code")
        or trans_obj.get("order_id")
        or trans_obj.get("external_code")
        or trans_attr.get("order_id")
        or trans_attr.get("external_code")
        or query_params.get("order_id")
    )

    trans_id = (
        payload.get("id")
        or payload.get("transaction_id")
        or payload.get("uuid")
        or trans_obj.get("id")
        or trans_attr.get("id")
        or trans_attr.get("uuid")
        or data_obj.get("id")
        or attr_obj.get("uuid")
        or attr_obj.get("id")
    )

    event_type = str(
        header_event
        or payload.get("event")
        or payload.get("event_name")
        or payload.get("type")
        or payload.get("action")
        or trans_obj.get("event")
        or ""
    ).strip()

    status_raw = (
        trans_attr.get("status")
        or trans_obj.get("status")
        or attr_obj.get("status")
        or data_obj.get("status")
        or payload.get("status")
        or payload.get("status_code")
    )

    gateway_obj = (
        trans_attr.get("gateway")
        or trans_obj.get("gateway")
        or attr_obj.get("gateway")
        or payload.get("gateway")
    )

    # Se não temos order_id no payload, busca pedido pelo payment_id ou transaction_id
    if not order_id and trans_id:
        existing_order = await db.orders.find_one({
            "$or": [
                {"payment_id": str(trans_id)},
                {"ipag_payment_id": str(trans_id)},
                {"transaction_id": str(trans_id)},
            ]
        })
        if existing_order:
            order_id = existing_order.get("order_id")

    log_entry = {
        "log_id": gen_id("ipaghook_"),
        "received_at": now_iso(),
        "provider": "ipag",
        "data_id": trans_id,
        "order_id": order_id,
        "event_type": event_type,
        "status_raw": status_raw,
        "raw_body": body,
        "query": query_params,
        "headers": {k: v for k, v in request.headers.items() if k.lower().startswith("x-")},
    }

    # Avaliação rigorosa e resiliente do status pago
    is_paid = ipag_service.is_ipag_status_paid(status_raw, event_name=event_type, gateway_obj=gateway_obj)

    # Se ainda não detectou como pago e temos order_id ou trans_id, consulta o iPag ativamente
    if not is_paid and order_id:
        target_order = await db.orders.find_one({"order_id": str(order_id)})
        if target_order and target_order.get("payment_status") == "pending":
            consult_res = await ipag_service.consult_ipag_order_payment(db, {
                "order_id": str(order_id),
                "payment_id": str(trans_id or target_order.get("payment_id") or "")
            })
            if consult_res.get("is_paid"):
                is_paid = True
                if not trans_id and consult_res.get("payment_id"):
                    trans_id = consult_res.get("payment_id")

    if order_id and is_paid:
        await mark_order_paid(db, str(order_id), payment_id=str(trans_id) if trans_id else None, source="ipag")
        log_entry["action"] = "marked_paid"
    elif order_id:
        # Verifica se foi cancelado/rejeitado
        status_text = str(status_raw).lower()
        if (
            any(rej in status_text for rej in ["denied", "canceled", "cancelled", "recusad", "falh"])
            or "failed" in event_type.lower()
            or "declined" in event_type.lower()
        ):
            await db.orders.update_one({"order_id": str(order_id)}, {"$set": {"payment_status": "rejected"}})
            log_entry["action"] = "marked_rejected"

    await db.payment_webhook_logs.insert_one(log_entry)
    try:
        ipag_env = await ipag_service.get_ipag_environment(db)
        await ipag_service.record_payment_log(
            db=db,
            provider="ipag",
            direction="incoming",
            action=f"webhook_{event_type or 'notification'}",
            order_id=str(order_id) if order_id else None,
            data_id=str(trans_id) if trans_id else None,
            environment=ipag_env,
            endpoint="/api/payments/webhook/ipag",
            method=request.method,
            status_code=200,
            success=is_paid or log_entry.get("action") == "marked_paid",
            request_payload=payload,
            response_payload={
                "status": "ok",
                "order_id": order_id,
                "is_paid": is_paid,
                "event": event_type,
                "action": log_entry.get("action"),
            },
            headers_received={k: v for k, v in request.headers.items() if k.lower().startswith(("x-", "content-"))},
        )
    except Exception as e:
        logger.warning(f"Erro ao salvar payment_log iPag webhook: {e}")
    return {"status": "ok", "order_id": order_id, "is_paid": is_paid, "event": event_type}

# ==================== SETTINGS (ADMIN) ====================

@app.get("/api/admin/settings")
async def get_admin_settings(request: Request, user: dict = Depends(require_super_admin())):
    return await get_settings(request.app.db)

@app.put("/api/admin/settings")
async def update_admin_settings(request: Request, user: dict = Depends(require_super_admin())):
    db = request.app.db
    body = await request.json()
    allowed_keys = {
        "affiliate_commission_rate",
        "network1_generations", "network2_generations",
        "propaganda_threshold_referrals", "propaganda_threshold_period_days",
        "withdrawal_enabled", "withdrawal_min_amount", "withdrawal_release_days",
        "company_name", "company_cnpj", "company_address", "company_city",
        "company_state", "company_zip", "company_phone", "company_email",
        "invoice_prefix",
        "email_enabled", "resend_api_key", "email_from", "email_admin_recipients",
        "order_invoice_email_to",
        "email_trigger_order_created", "email_trigger_order_paid",
        "email_trigger_order_shipped", "email_trigger_order_delivered",
        "email_trigger_commission_earned", "email_trigger_admin_new_candidate",
        "email_trigger_admin_new_order", "email_trigger_welcome",
        # Iter 48: integracao IGVD (voucher de adesao)
        "igvd_voucher_enabled", "igvd_voucher_secret",
        "igvd_kit_items",  # Iter 48b: [{product_id, quantity}] — Kit de Adesao gerado no cadastro
        "payroll_terms_text",
        # D4Sign Integração
        "d4sign_enabled", "d4sign_token_api", "d4sign_crypt_key",
        "d4sign_safe_uuid", "d4sign_folder_uuid", "d4sign_environment",
        "d4sign_oxx_signer_name", "d4sign_oxx_signer_email",
        # WhatsApp de Vendas
        "whatsapp_enabled", "whatsapp_number", "whatsapp_message_template",
        # Baixa automatica de pedidos pendentes
        "pending_order_auto_writeoff_enabled",
        "pending_order_auto_writeoff_value",
        "pending_order_auto_writeoff_unit",
        "pending_order_auto_writeoff_hours",
    }
    update = {k: v for k, v in body.items() if k in allowed_keys}
    # Sincroniza pending_order_auto_writeoff_hours quando value/unit forem atualizados
    if "pending_order_auto_writeoff_value" in update or "pending_order_auto_writeoff_unit" in update:
        cur_s = await get_settings(db)
        w_unit = str(update.get("pending_order_auto_writeoff_unit") or cur_s.get("pending_order_auto_writeoff_unit") or "hours").lower()
        if w_unit not in ("hours", "days"):
            w_unit = "hours"
        try:
            w_val = max(1.0, float(update.get("pending_order_auto_writeoff_value") or cur_s.get("pending_order_auto_writeoff_value") or 72))
        except Exception:
            w_val = 72.0
        update["pending_order_auto_writeoff_unit"] = w_unit
        update["pending_order_auto_writeoff_value"] = int(w_val) if w_val.is_integer() else w_val
        update["pending_order_auto_writeoff_hours"] = round(w_val * 24.0, 2) if w_unit == "days" else round(w_val, 2)
    # Sanitizar generations (garantir lista de 6 floats)
    for key in ("network1_generations", "network2_generations"):
        if key in update:
            arr = update[key]
            if not isinstance(arr, list):
                raise HTTPException(status_code=400, detail=f"{key} deve ser uma lista")
            arr = [float(x or 0) for x in arr[:6]]
            while len(arr) < 6:
                arr.append(0.0)
            update[key] = arr
    # Iter 48b: sanitiza igvd_kit_items -> [{product_id: str, quantity: int, unit_price?: float}]
    # Iter 52: `unit_price` opcional para override do preco base do produto (importante
    # porque o preco cheio da vitrine nem sempre e' o pago pela IGVD, e o cashback
    # calculado sobre o total deve refletir o valor real da adesao).
    if "igvd_kit_items" in update:
        raw = update["igvd_kit_items"]
        if not isinstance(raw, list):
            raise HTTPException(status_code=400, detail="igvd_kit_items deve ser lista")
        clean = []
        for it in raw[:50]:
            pid = str((it or {}).get("product_id") or "").strip()
            qty = int((it or {}).get("quantity") or 0)
            if pid and qty > 0:
                item: Dict = {"product_id": pid, "quantity": qty}
                raw_price = (it or {}).get("unit_price")
                if raw_price is not None and str(raw_price).strip() != "":
                    try:
                        up = float(raw_price)
                        if up >= 0:
                            item["unit_price"] = round(up, 2)
                    except (TypeError, ValueError):
                        pass
                clean.append(item)
        update["igvd_kit_items"] = clean
    update["updated_at"] = now_iso()
    await db.settings.update_one({"_id": "global"}, {"$set": update}, upsert=True)
    return await get_settings(db)

# ==================== MY NETWORK (USER) ====================

@app.get("/api/users/me/network")
async def my_network(request: Request, start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(get_current_user)):
    """Retorna a rede MMN do usuario (ate 6 geracoes abaixo) com stats.
    Iter 49: aceita filtro de periodo `start`/`end` (YYYY-MM-DD) — filtra
    comissoes recebidas (por `created_at`) e pedidos dos downlines (por `created_at`).
    A lista de membros nao e' filtrada (mostra sempre toda a arvore)."""
    db = request.app.db
    settings = await get_settings(db)
    network_type = user.get("network_type", NETWORK_CUSTOMER)
    gens_pct = settings.get(f"{'network1' if network_type == NETWORK_1 else 'network2'}_generations", []) if network_type in (NETWORK_1, NETWORK_2) else []

    # Iter 49: filtro de periodo aplicavel a commissions.created_at e orders.created_at
    date_range: Dict = {}
    if start:
        date_range["$gte"] = start + "T00:00:00"
    if end:
        date_range["$lte"] = end + "T23:59:59"

    # Se usuario esta no programa ou em rede MMN, promove qualquer comissao pendente de inscricao
    if user.get("referral_program_active") or network_type in (NETWORK_1, NETWORK_2):
        await db.commissions.update_many(
            {"user_id": user["user_id"], "status": "pending_enrollment"},
            {"$set": {"status": "pending", "promoted_on_enrollment_at": now_iso()}},
        )

    generations = []
    if network_type in (NETWORK_1, NETWORK_2):
        current_ids = [user["user_id"]]
        seen = {user["user_id"]}
        for gen in range(1, 7):
            # Iter 31: BFS unificado via sponsor_id OU network_sponsor_id (dedup por user_id).
            # Reflete a nova regra de comissao MMN que sobe por ambas as cadeias.
            level_users = await db.users.find(
                {"$or": [
                    {"sponsor_id": {"$in": current_ids}},
                    {"network_sponsor_id": {"$in": current_ids}},
                ], "user_id": {"$nin": list(seen)}},
                {"_id": 0, "password_hash": 0}
            ).to_list(2000)
            level_user_ids = [u["user_id"] for u in level_users]

            # Auto-healing: garante que pedidos pagos destes membros tenham comissoes geradas para este lider
            if level_user_ids:
                paid_orders_cursor = db.orders.find(
                    {"user_id": {"$in": level_user_ids}, "payment_status": "paid"},
                    {"_id": 0}
                ).limit(200)
                async for po in paid_orders_cursor:
                    poid = po.get("order_id")
                    if not poid:
                        continue
                    has_comm = await db.commissions.find_one(
                        {"user_id": user["user_id"], "order_id": poid}
                    )
                    if not has_comm:
                        cust = await db.users.find_one({"user_id": po.get("user_id")}, {"_id": 0})
                        if cust:
                            computed = await compute_order_commissions(db, po, cust, settings, mark_retroactive=True)
                            for c in computed:
                                if c["user_id"] == user["user_id"]:
                                    ex = await db.commissions.find_one({
                                        "order_id": c["order_id"],
                                        "user_id": c["user_id"],
                                        "type": c.get("type"),
                                        "generation": c.get("generation"),
                                    })
                                    if not ex:
                                        try:
                                            await db.commissions.insert_one(c)
                                        except Exception as _e:
                                            logger.warning(f"my_network auto-heal insert error: {_e}")

            # Stats de comissao da geracao (com filtro de periodo)
            comm_match: Dict = {
                "user_id": user["user_id"],
                "$or": [
                    {"generation": gen, "network_type": network_type},
                    {"customer_id": {"$in": level_user_ids}} if gen == 1 else {"generation": gen},
                ],
                "status": {"$in": ["paid", "pending", "paid_out", "pending_enrollment"]},
            }
            if date_range:
                comm_match["created_at"] = date_range
            comm_agg = await db.commissions.aggregate([
                {"$match": comm_match},
                {"$group": {"_id": "$status", "total": {"$sum": "$amount"}, "count": {"$sum": 1}}}
            ]).to_list(10)
            stats = {"pending": 0, "paid": 0, "paid_out": 0, "pending_enrollment": 0, "count": 0}
            for s in comm_agg:
                stats[s["_id"] or "pending"] = round(s["total"], 2)
                stats["count"] += s["count"]

            # Comissoes por membro (para exibir nominalmente com transparencia)
            per_member_commissions: Dict[str, float] = {}
            if level_user_ids:
                mcomm_agg = await db.commissions.aggregate([
                    {"$match": comm_match},
                    {"$group": {"_id": "$customer_id", "total": {"$sum": "$amount"}}}
                ]).to_list(len(level_user_ids) + 10)
                for mc in mcomm_agg:
                    if mc.get("_id"):
                        per_member_commissions[mc["_id"]] = round(mc.get("total") or 0.0, 2)

            # Iter 49: valor total das compras (soma orders pagos) desta geracao no periodo
            # Iter 50: agrega POR MEMBRO para permitir ordenacao e Top-3.
            purchases_total = 0.0
            purchases_count = 0
            per_member_purchases: Dict[str, Dict] = {}
            if level_user_ids:
                orders_match: Dict = {"user_id": {"$in": level_user_ids}, "payment_status": "paid"}
                if date_range:
                    orders_match["created_at"] = date_range
                pur_agg = await db.orders.aggregate([
                    {"$match": orders_match},
                    {"$group": {"_id": "$user_id", "total": {"$sum": "$total"}, "count": {"$sum": 1}}}
                ]).to_list(len(level_user_ids))
                for r in pur_agg:
                    per_member_purchases[r["_id"]] = {"total": round(r.get("total") or 0, 2), "count": r.get("count") or 0}
                    purchases_total += r.get("total") or 0
                    purchases_count += r.get("count") or 0
                purchases_total = round(purchases_total, 2)

            # Lista resumida dos membros para exibir nominalmente (ordenada por compras DESC)
            members_list = [
                {
                    "user_id": m.get("user_id"),
                    "name": m.get("name"),
                    "email": m.get("email"),
                    "external_id": m.get("external_id"),
                    "network_type": m.get("network_type") or NETWORK_CUSTOMER,
                    "created_at": m.get("created_at"),
                    "referral_program_active": bool(m.get("referral_program_active")),
                    "purchases_total": per_member_purchases.get(m.get("user_id"), {}).get("total", 0.0),
                    "purchases_count": per_member_purchases.get(m.get("user_id"), {}).get("count", 0),
                    "commission_total": per_member_commissions.get(m.get("user_id"), 0.0),
                    "generation": gen,
                }
                for m in level_users
            ]
            # Iter 50: ordena membros por purchases_total DESC (maiores compradores no topo).
            # Empates: quem tem count maior primeiro; depois nome A-Z.
            members_list.sort(key=lambda m: (-(m["purchases_total"] or 0), -(m["purchases_count"] or 0), (m.get("name") or "").lower()))
            # Iter 49: valor recebido = soma de todas as comissoes geradas (paid + pending + paid_out + pending_enrollment)
            received_total = round(
                stats.get("paid", 0) + stats.get("pending", 0) + stats.get("paid_out", 0) + stats.get("pending_enrollment", 0),
                2
            )
            generations.append({
                "generation": gen,
                "rate_pct": gens_pct[gen - 1] if gen - 1 < len(gens_pct) else 0,
                "members_count": len(level_users),
                "members": members_list,
                "pending": stats.get("pending", 0),
                "paid": stats.get("paid", 0),
                "paid_out": stats.get("paid_out", 0),
                "received_total": received_total,
                "purchases_total": purchases_total,
                "purchases_count": purchases_count,
                "total_commissions": stats.get("count", 0),
            })
            current_ids = level_user_ids
            seen.update(level_user_ids)
            if not current_ids:
                # Sem mais descendentes - preencher zeros ate 6
                for g in range(gen + 1, 7):
                    generations.append({
                        "generation": g, "rate_pct": gens_pct[g - 1] if g - 1 < len(gens_pct) else 0,
                        "members_count": 0, "members": [], "pending": 0, "paid": 0, "paid_out": 0,
                        "received_total": 0, "purchases_total": 0, "purchases_count": 0,
                        "total_commissions": 0,
                    })
                break

    # Totais gerais do usuario (afiliado + MMN) - com filtro de periodo
    totals_match: Dict = {"user_id": user["user_id"]}
    if date_range:
        totals_match["created_at"] = date_range
    totals_agg = await db.commissions.aggregate([
        {"$match": totals_match},
        {"$group": {"_id": "$status", "total": {"$sum": "$amount"}}}
    ]).to_list(10)
    totals = {"pending": 0, "paid": 0, "paid_out": 0, "cancelled": 0}
    for s in totals_agg:
        totals[s["_id"] or "pending"] = round(s["total"], 2)

    # Iter 35: separar por origem (afiliado / Equipe 1 / Equipe 2) - com filtro de periodo
    src_match: Dict = {"user_id": user["user_id"]}
    if date_range:
        src_match["created_at"] = date_range
    by_source_agg = await db.commissions.aggregate([
        {"$match": src_match},
        {"$group": {
            "_id": {"type": "$type", "network_type": "$network_type", "status": "$status"},
            "total": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
    ]).to_list(50)
    by_source = {
        "affiliate": {"pending": 0, "paid": 0, "paid_out": 0, "count": 0},
        "network_1": {"pending": 0, "paid": 0, "paid_out": 0, "count": 0},
        "network_2": {"pending": 0, "paid": 0, "paid_out": 0, "count": 0},
    }
    for s in by_source_agg:
        key = "affiliate" if s["_id"].get("type") == "affiliate" else (s["_id"].get("network_type") or "network_1")
        if key not in by_source:
            by_source[key] = {"pending": 0, "paid": 0, "paid_out": 0, "count": 0}
        st = s["_id"].get("status") or "pending"
        if st in ("pending", "paid", "paid_out"):
            by_source[key][st] = round(by_source[key].get(st, 0) + (s["total"] or 0), 2)
        by_source[key]["count"] += s["count"]

    # Iter 42n: "Indicacoes diretas" = cashback gerado por pedidos feitos no link
    # de indicacao DO USER (orders.sponsor_id == user_id), independente do type
    # da comissao. Substitui o card "affiliate" do front (que so funcionava quando
    # affiliate_commission_rate > 0). Tambem expoe o agg separado para outros usos.
    # Iter 49: filtro de periodo tambem se aplica aqui (orders.created_at).
    ref_orders_match: Dict = {"sponsor_id": user["user_id"]}
    if date_range:
        ref_orders_match["created_at"] = date_range
    ref_order_ids = await db.orders.distinct("order_id", ref_orders_match)
    ref_sales = {"pending": 0, "paid": 0, "count": 0, "orders_count": len(ref_order_ids)}
    if ref_order_ids:
        rs_agg = await db.commissions.aggregate([
            {"$match": {"user_id": user["user_id"], "order_id": {"$in": ref_order_ids}}},
            {"$group": {"_id": "$status", "total": {"$sum": "$amount"}, "count": {"$sum": 1}}},
        ]).to_list(10)
        for s in rs_agg:
            st = s["_id"] or "pending"
            if st in ("pending", "paid"):
                ref_sales[st] = round(s["total"] or 0, 2)
            ref_sales["count"] += s["count"]
    # Sobrescreve "affiliate" no by_source para o card "Indicacoes Diretas" mostrar
    # cashback de pedidos via link (visao mais util do que comissoes type=affiliate
    # quando o rate de afiliado e' 0).
    by_source["affiliate"] = {
        "pending": ref_sales["pending"],
        "paid": ref_sales["paid"],
        "count": ref_sales["count"],
        "orders_count": ref_sales["orders_count"],
    }

    # Iter 50: Top 3 compradores da rede no periodo (agregado global de todas as geracoes).
    # Cada membro ja tem `purchases_total` calculado por geracao — coletamos e ordenamos.
    all_buyers = []
    for g in generations:
        for m in (g.get("members") or []):
            if (m.get("purchases_total") or 0) > 0:
                all_buyers.append(m)
    all_buyers.sort(key=lambda m: (-(m.get("purchases_total") or 0), -(m.get("purchases_count") or 0)))
    top_buyers = all_buyers[:3]

    # Iter 51: saldo total disponivel na conta (cashback acumulado disponível, ainda nao enviado
    # para o cartao, deduzido do que foi usado em compras). E' INDEPENDENTE do filtro de periodo.
    cb_summary = await get_user_available_cashback(db, user["user_id"])
    account_balance = cb_summary["available_balance"]

    return {
        "network_type": network_type,
        "referral_code": user.get("referral_code"),
        "generations": generations,
        "totals": totals,
        "by_source": by_source,
        "top_buyers": top_buyers,
        "account_balance": account_balance,
        "commission_rate_affiliate": settings["affiliate_commission_rate"],
        "period": {"start": start, "end": end},
    }

# ==================== ADMIN: USERS BY NETWORK ====================

@app.get("/api/admin/users-by-network")
async def admin_users_by_network(request: Request, network_type: str, search: Optional[str] = None, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    if network_type not in (NETWORK_CUSTOMER, NETWORK_1, NETWORK_2):
        raise HTTPException(status_code=400, detail="network_type invalido")
    # Iter 68: filtra por networks[] (multi-rede) com fallback para network_type (legado)
    q = {"$or": [{"networks": network_type}, {"network_type": network_type}]}
    if search:
        q["$and"] = [{"$or": [{"name": {"$regex": search, "$options": "i"}}, {"email": {"$regex": search, "$options": "i"}}, {"external_id": search}]}]
    total = await db.users.count_documents(q)
    users = await db.users.find(q, {"_id": 0, "password_hash": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"users": users, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit), "limit": limit}


# Iter 68: Topo da Rede (lider global por rede)
@app.get("/api/admin/network-top-leaders")
async def get_network_top_leaders(request: Request, user: dict = Depends(require_admin())):
    """Retorna o usuario topo de cada rede (Rede 1, Rede 2)."""
    db = request.app.db
    doc = await db.platform_settings.find_one({"key": "network_top_leaders"}, {"_id": 0})
    leaders = (doc or {}).get("value") or {}
    # Rede 1 (Corporativa) não usa topo - remove se existir (legado)
    if leaders.get("network_1"):
        leaders.pop("network_1", None)
        await db.platform_settings.update_one(
            {"key": "network_top_leaders"},
            {"$set": {"value": leaders, "updated_at": now_iso()}},
            upsert=True,
        )
    # enriquece com dados basicos do usuario
    resolved = {}
    for net, uid in leaders.items():
        if not uid:
            continue
        u = await db.users.find_one({"user_id": uid}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "external_id": 1, "referral_code": 1})
        resolved[net] = u
    return {"leaders": leaders, "resolved": resolved, "updated_at": (doc or {}).get("updated_at"), "updated_by": (doc or {}).get("updated_by")}


@app.put("/api/admin/network-top-leaders")
async def set_network_top_leader(request: Request, user: dict = Depends(require_admin())):
    """Define o usuario topo de uma rede.

    Body: { network: 'network_1'|'network_2', user_id: str|null }
    """
    db = request.app.db
    body = await request.json() or {}
    network = (body.get("network") or "").strip()
    target_user_id = body.get("user_id")
    if network not in (NETWORK_2,):
        raise HTTPException(status_code=400, detail="Topo de rede aplica-se apenas a Rede 2 (Propagandistas). Rede 1 (Corporativa) não usa topo.")
    if target_user_id:
        target = await db.users.find_one({"user_id": target_user_id}, {"_id": 0, "user_id": 1, "networks": 1, "network_type": 1})
        if not target:
            raise HTTPException(status_code=404, detail="Usuario nao encontrado")
        # Garante que ele esta na rede escolhida
        target_nets = _user_networks(target)
        if network not in target_nets:
            # Adiciona automaticamente
            new_nets = target_nets + [network]
            await db.users.update_one({"user_id": target_user_id}, {"$set": {"networks": new_nets}})
    # Salva no platform_settings
    existing = await db.platform_settings.find_one({"key": "network_top_leaders"}, {"_id": 0})
    leaders = (existing or {}).get("value") or {}
    if target_user_id:
        leaders[network] = target_user_id
    else:
        leaders.pop(network, None)
    await db.platform_settings.update_one(
        {"key": "network_top_leaders"},
        {"$set": {"value": leaders, "updated_at": now_iso(), "updated_by": user.get("email") or user.get("user_id")}},
        upsert=True,
    )
    return {"ok": True, "leaders": leaders}

@app.get("/api/admin/users/{user_id}/tree")
async def admin_user_tree(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Retorna ate 6 geracoes abaixo do usuario, respeitando sua rede."""
    db = request.app.db
    root = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not root:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    network_type = root.get("network_type", NETWORK_CUSTOMER)
    generations = []
    current_ids = [user_id]
    for gen in range(1, 7):
        level = await db.users.find(
            {"network_sponsor_id": {"$in": current_ids}, "network_type": network_type},
            {"_id": 0, "password_hash": 0}
        ).to_list(2000)
        generations.append({"generation": gen, "users": level})
        current_ids = [u["user_id"] for u in level]
        if not current_ids:
            break
    return {"root": root, "generations": generations}

# ==================== ADMIN: PROMOTE TO PROPAGANDISTA (NETWORK_2) ====================

@app.post("/api/admin/users/{user_id}/promote-to-propagandista")
async def promote_to_propagandista(request: Request, user_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if target.get("role") == "company_admin" or target.get("company_admin_of") or target.get("company_id"):
        raise HTTPException(status_code=400, detail="Responsaveis por empresa conveniada nao podem ser promovidos a Propagandista")
    # network_sponsor_id = sponsor_id atual (se existir E for da rede ou for outro Propagandista)
    network_sponsor_id = None
    if target.get("sponsor_id"):
        sp = await db.users.find_one({"user_id": target["sponsor_id"]}, {"_id": 0})
        if sp and (sp.get("network_type") == NETWORK_2 or "network_2" in (sp.get("networks") or [])):
            network_sponsor_id = sp["user_id"]
    current_nets = target.get("networks") or []
    nets = list(set(current_nets + [NETWORK_2]))
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "network_type": NETWORK_2,
            "networks": nets,
            "role": "propagandista",
            "is_propagandista": True,
            "network_sponsor_id": network_sponsor_id,
            "promoted_at": now_iso(),
        }},
    )
    return await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})

@app.post("/api/admin/users/{user_id}/revoke-network")
async def revoke_network(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Reverte status de Propagandista."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    current_nets = target.get("networks") or []
    nets = [n for n in current_nets if n != NETWORK_2]
    upd = {
        "network_type": nets[0] if nets else NETWORK_CUSTOMER,
        "networks": nets,
        "network_sponsor_id": None,
        "revoked_at": now_iso(),
        "is_propagandista": False,
    }
    if target.get("role") == "propagandista":
        upd["role"] = "customer"
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": upd},
    )
    return {"message": "Status de Propagandista revogado com sucesso"}

# ==================== ADMIN: CANDIDATES "EM ALTA" PARA PROPAGANDISTA ====================

@app.get("/api/admin/propaganda-candidates")
async def propaganda_candidates(request: Request, user: dict = Depends(require_admin())):
    """Lista clientes (network_type=customer) com volume de indicacoes acima do threshold configurado."""
    db = request.app.db
    settings = await get_settings(db)
    threshold = settings.get("propaganda_threshold_referrals", 5)
    days = settings.get("propaganda_threshold_period_days", 30)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    # Contar indicados criados na janela por sponsor_id
    pipeline = [
        {"$match": {"created_at": {"$gte": since}, "sponsor_id": {"$ne": None}}},
        {"$group": {"_id": "$sponsor_id", "count": {"$sum": 1}}},
        {"$match": {"count": {"$gte": threshold}}},
        {"$sort": {"count": -1}},
        {"$limit": 100},
    ]
    agg = await db.users.aggregate(pipeline).to_list(100)
    candidate_ids = [a["_id"] for a in agg]
    candidates = await db.users.find(
        {"user_id": {"$in": candidate_ids}, "network_type": NETWORK_CUSTOMER},
        {"_id": 0, "password_hash": 0}
    ).to_list(100)
    # Enriquecer com count
    counts = {a["_id"]: a["count"] for a in agg}
    for c in candidates:
        c["referrals_in_period"] = counts.get(c["user_id"], 0)
    candidates.sort(key=lambda x: x["referrals_in_period"], reverse=True)
    return {"candidates": candidates, "threshold": threshold, "period_days": days}

# ==================== ADMIN: IMPORT NETWORK 1 (EXCEL/CSV) ====================

class Network1ImportRow(BaseModel):
    external_id: str
    name: str
    email: EmailStr
    leader_external_id: Optional[str] = None
    phone: Optional[str] = None
    cpf: Optional[str] = None

class Network1ImportPayload(BaseModel):
    rows: List[Network1ImportRow]
    default_password: Optional[str] = "oxx@pharma"


def _clean_cpf(cpf: Optional[str]) -> Optional[str]:
    """Normaliza CPF removendo tudo que nao for digito."""
    if not cpf:
        return None
    digits = "".join(ch for ch in str(cpf) if ch.isdigit())
    return digits or None


def _clean_phone(phone: Optional[str]) -> Optional[str]:
    """Normaliza telefone para apenas digitos. Remove DDI 55 quando presente."""
    if not phone:
        return None
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if not digits:
        return None
    # Remove DDI 55 do BR para normalizar (ex: 5511999999999 -> 11999999999)
    if len(digits) > 11 and digits.startswith("55"):
        digits = digits[2:]
    return digits or None


async def find_existing_user_for_sync(db, external_id: Optional[str], email: Optional[str], cpf: Optional[str]) -> Optional[Dict]:
    """Prioriza match por external_id (ja vinculado) -> CPF normalizado -> email.
    Isso permite vincular automaticamente usuarios que se cadastraram antes da integracao Maxx.
    """
    if external_id:
        doc = await db.users.find_one({"external_id": external_id})
        if doc:
            return doc
    clean = _clean_cpf(cpf)
    if clean:
        # Match tentando variar formato: digits puros OU com mascara
        doc = await db.users.find_one({"$or": [{"cpf": clean}, {"cpf_digits": clean}]})
        if doc:
            return doc
        # Fallback: varre docs que contenham os digitos (usuarios antigos podem ter CPF com mascara)
        import re
        doc = await db.users.find_one({"cpf": {"$regex": re.escape(clean)}})
        if doc:
            return doc
    if email:
        return await db.users.find_one({"email": str(email).lower()})
    return None

async def resolve_leader_links(db, rows, id_map: dict) -> dict:
    """Resolve leader_external_id -> network_sponsor_id para os usuarios processados
    e tambem para qualquer usuario ja persistido com leader_external_id pendente.

    Retorna stats: {sponsors_mapped, sponsors_pending, leader_external_persisted}.

    Cada `row` deve ter atributos `external_id` e `leader_external_id` (Pydantic ou dict-like).
    `id_map` mapeia external_id -> user_id (usuario sendo sincronizado neste batch).
    """
    sponsors_mapped = 0
    sponsors_pending = 0
    persisted = 0

    def _attr(r, name):
        if isinstance(r, dict):
            return r.get(name)
        return getattr(r, name, None)

    # Passo A: persistir leader_external_id em CADA usuario processado (mesmo sem resolver),
    # para podermos resolve-lo depois quando o lider for importado.
    for row in rows:
        ext_id = _attr(row, "external_id")
        leader_ext = _attr(row, "leader_external_id")
        uid = id_map.get(ext_id)
        if not uid:
            continue
        # Sempre persistir o leader_external_id (mesmo se vazio: limpa link antigo)
        await db.users.update_one(
            {"user_id": uid},
            {"$set": {"leader_external_id": leader_ext or None}},
        )
        persisted += 1

    # Passo B: tentar resolver para os usuarios deste batch
    for row in rows:
        ext_id = _attr(row, "external_id")
        leader_ext = _attr(row, "leader_external_id")
        uid = id_map.get(ext_id)
        if not uid or not leader_ext:
            continue
        leader_uid = id_map.get(leader_ext)
        if not leader_uid:
            leader_doc = await db.users.find_one({"external_id": leader_ext}, {"_id": 0, "user_id": 1})
            if leader_doc:
                leader_uid = leader_doc["user_id"]
        if leader_uid:
            await db.users.update_one(
                {"user_id": uid},
                {"$set": {"network_sponsor_id": leader_uid}},
            )
            sponsors_mapped += 1
        else:
            sponsors_pending += 1

    # Passo C: para CADA novo external_id criado/atualizado neste batch,
    # tentar resolver outros usuarios na base que estavam aguardando este lider.
    for ext_id, uid in id_map.items():
        if not ext_id:
            continue
        result = await db.users.update_many(
            {
                "leader_external_id": ext_id,
                "$or": [
                    {"network_sponsor_id": None},
                    {"network_sponsor_id": {"$exists": False}},
                    {"network_sponsor_id": ""},
                ],
            },
            {"$set": {"network_sponsor_id": uid}},
        )
        sponsors_mapped += (result.modified_count or 0)

    return {
        "sponsors_mapped": sponsors_mapped,
        "sponsors_pending": sponsors_pending,
        "leader_external_persisted": persisted,
    }


@app.post("/api/admin/network/resolve-pending-leaders")
async def admin_resolve_pending_leaders_preview(request: Request, user: dict = Depends(require_admin())):
    """Iter 42o: PREVIEW da varredura na rede. NAO modifica nada — apenas retorna a lista
    de usuarios com leader_external_id pendente, separando os que JA podem ser resolvidos
    (line tem leader_uid encontrado) dos que ainda nao tem lider na base.

    Endpoint mantido com este path por compatibilidade — apenas em modo preview.
    Para aplicar, use /apply com a lista de user_ids selecionados.
    """
    db = request.app.db
    q = {
        "leader_external_id": {"$nin": [None, ""], "$exists": True},
        "$or": [
            {"network_sponsor_id": None},
            {"network_sponsor_id": {"$exists": False}},
            {"network_sponsor_id": ""},
        ],
    }
    resolvable = []
    unresolvable = []
    scanned = 0
    async for u in db.users.find(q, {"_id": 0, "user_id": 1, "name": 1, "email": 1,
                                       "leader_external_id": 1, "external_id": 1, "network_type": 1}):
        scanned += 1
        leader_ext = u.get("leader_external_id")
        leader_doc = await db.users.find_one(
            {"external_id": leader_ext},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "external_id": 1},
        ) if leader_ext else None
        row = {
            "user_id": u["user_id"],
            "name": u.get("name") or u.get("email"),
            "email": u.get("email"),
            "external_id": u.get("external_id"),
            "network_type": u.get("network_type"),
            "leader_external_id": leader_ext,
            "leader": leader_doc,
        }
        if leader_doc:
            resolvable.append(row)
        else:
            unresolvable.append(row)

    return {
        "scanned": scanned,
        "resolvable_count": len(resolvable),
        "unresolvable_count": len(unresolvable),
        "resolvable": resolvable,
        "unresolvable": unresolvable[:100],  # limita amostra
    }


class _ResolveLeadersApply(BaseModel):
    user_ids: List[str]


@app.post("/api/admin/network/resolve-pending-leaders/apply")
async def admin_resolve_pending_leaders_apply(request: Request, data: _ResolveLeadersApply, user: dict = Depends(require_admin())):
    """Aplica vinculo network_sponsor_id apenas nos user_ids selecionados.
    Verifica novamente se o lider existe na base antes de aplicar (proteção contra
    deletes concorrentes entre preview e apply).
    """
    db = request.app.db
    if not data.user_ids:
        return {"resolved": 0, "skipped": 0, "details": []}

    resolved = 0
    skipped = 0
    details = []
    for uid in data.user_ids:
        u = await db.users.find_one(
            {"user_id": uid},
            {"_id": 0, "user_id": 1, "name": 1, "leader_external_id": 1, "network_sponsor_id": 1},
        )
        if not u or not u.get("leader_external_id"):
            skipped += 1
            details.append({"user_id": uid, "status": "skipped", "reason": "sem leader_external_id"})
            continue
        if u.get("network_sponsor_id"):
            skipped += 1
            details.append({"user_id": uid, "status": "skipped", "reason": "ja vinculado"})
            continue
        leader_doc = await db.users.find_one(
            {"external_id": u["leader_external_id"]},
            {"_id": 0, "user_id": 1, "name": 1},
        )
        if not leader_doc:
            skipped += 1
            details.append({"user_id": uid, "status": "skipped", "reason": "lider nao encontrado"})
            continue
        await db.users.update_one(
            {"user_id": uid},
            {"$set": {"network_sponsor_id": leader_doc["user_id"]}},
        )
        resolved += 1
        details.append({
            "user_id": uid, "status": "resolved",
            "leader_user_id": leader_doc["user_id"],
            "leader_name": leader_doc.get("name"),
        })

    return {"resolved": resolved, "skipped": skipped, "details": details}





@app.post("/api/admin/network1/import")
async def import_network1(request: Request, data: Network1ImportPayload, user: dict = Depends(require_admin())):
    """Importa/atualiza usuarios da Rede 1 a partir de uma lista (vinda de upload Excel/CSV).

    Passo 1: upsert de todos os usuarios (sem network_sponsor_id ainda).
    Passo 2: mapeia external_id -> user_id e define network_sponsor_id.
    """
    db = request.app.db
    default_password = data.default_password or "oxx@pharma"
    pw_hash = hash_pw(default_password)

    # Passo 1: upsert usuarios
    stats = {"created": 0, "updated": 0, "linked_by_cpf": 0, "total": len(data.rows), "errors": []}
    id_map = {}  # external_id -> user_id
    for row in data.rows:
        try:
            existing = await find_existing_user_for_sync(db, row.external_id, str(row.email), row.cpf)
            if existing:
                match_cpf = _clean_cpf(row.cpf)
                existing_ext = existing.get("external_id")
                linked_by_cpf_flag = bool(match_cpf and not existing_ext and match_cpf == _clean_cpf(existing.get("cpf")))
                update_fields = {
                    "external_id": row.external_id,
                    "name": row.name,
                    "phone": row.phone,
                    "network_type": NETWORK_1,
                    "leader_external_id": row.leader_external_id or None,
                }
                if row.cpf:
                    update_fields["cpf"] = row.cpf
                    if match_cpf:
                        update_fields["cpf_digits"] = match_cpf
                # Atualiza email SOMENTE se o existente nao tem email (ou se eh o mesmo) - evita sobrescrever login do usuario
                if not existing.get("email") or existing.get("email") == str(row.email).lower():
                    update_fields["email"] = str(row.email).lower()
                await db.users.update_one(
                    {"user_id": existing["user_id"]},
                    {"$set": update_fields},
                )
                id_map[row.external_id] = existing["user_id"]
                stats["updated"] += 1
                if linked_by_cpf_flag:
                    stats["linked_by_cpf"] += 1
            else:
                uid = gen_id("user_")
                cpf_clean = _clean_cpf(row.cpf)
                await db.users.insert_one({
                    "user_id": uid, "email": row.email.lower(),
                    "password_hash": pw_hash, "name": row.name,
                    "phone": row.phone, "role": "customer", "access_level": 99,
                    "status": "active", "addresses": [],
                    "sponsor_id": None, "sponsor_code": None,
                    "network_type": NETWORK_1,
                    "network_sponsor_id": None,
                    "external_id": row.external_id,
                    "leader_external_id": row.leader_external_id or None,
                    "cpf": row.cpf or None,
                    "cpf_digits": cpf_clean,
                    "must_set_password": True,
                    "referral_program_active": False,
                    "created_at": now_iso(),
                })
                id_map[row.external_id] = uid
                stats["created"] += 1
        except Exception as e:
            stats["errors"].append({"external_id": row.external_id, "error": str(e)})

    # Passo 2: resolver lideres (helper centralizado)
    link_stats = await resolve_leader_links(db, data.rows, id_map)
    stats.update(link_stats)
    return stats

# ==================== ADMIN: COMMISSIONS REPORT (BENEFIT CARD) ====================

async def _build_referral_sales_summary(db, match: dict) -> list:
    """Iter 42m: Agrega cashbacks por geracao filtrando apenas comissoes cujo
    pedido (order.sponsor_id != None) foi feito via link de indicacao.

    Resultado paralelo ao summary_by_generation — NAO substitui Equipe 1/2,
    apenas marca quais foram originados em compras via link. Usado pelo frontend
    para mostrar a 4a categoria "Compras por Indicacao" no grafico.

    Retorna: [{generation, total_amount, count, beneficiaries_count, orders_count}]
    """
    referral_order_ids = await db.orders.distinct("order_id", {"sponsor_id": {"$ne": None}})
    if not referral_order_ids:
        return []
    full_match = dict(match)
    full_match["order_id"] = {"$in": referral_order_ids}
    pipe = [
        {"$match": full_match},
        {"$group": {
            "_id": "$generation",
            "total_amount": {"$sum": "$amount"},
            "count": {"$sum": 1},
            "beneficiaries": {"$addToSet": "$user_id"},
            "orders": {"$addToSet": "$order_id"},
        }},
        {"$sort": {"_id": 1}},
    ]
    rows = await db.commissions.aggregate(pipe).to_list(20)
    return [{
        "generation": r["_id"] or 0,
        "total_amount": round(r.get("total_amount") or 0, 2),
        "count": r.get("count") or 0,
        "beneficiaries_count": len(r.get("beneficiaries") or []),
        "orders_count": len(r.get("orders") or []),
    } for r in rows]



@app.get("/api/admin/commissions-by-generation")
async def admin_commissions_by_generation(request: Request, status: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, tenant: Optional[str] = None, page: int = 1, limit: int = 20, user: dict = Depends(require_admin())):
    """Iter 39: Relatorio visual por geracao. Iter 43: filtro por tenant.

    Retorna:
      - summary_by_generation: [{generation, label, network_type, total_amount, count, avg_rate_pct, beneficiaries}]
      - recent_orders: ultimos 30 pedidos com a cadeia completa de comissoes geradas
        (para validar visualmente se cada geracao recebeu o %% correto)
      - totals: {total_amount, total_count, orders_with_commission}
    """
    db = request.app.db
    # Iter 42k: ajustes manuais (admin_adjustment) nao aparecem no relatorio por geracao
    match = {"type": {"$ne": "admin_adjustment"}}
    if status:
        match["status"] = status
    if start:
        match.setdefault("created_at", {})["$gte"] = start
    if end:
        match.setdefault("created_at", {})["$lte"] = end
    # Iter 43: filtro por tenant (param ou header)
    selected_tenant = (tenant or request.headers.get("x-tenant") or "").strip().lower() or None
    if selected_tenant in {"oxxpharma", "pharmakon"}:
        match["tenant"] = selected_tenant

    # Agrega por (generation, type, network_type)
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": {
                "generation": "$generation",
                "type": "$type",
                "network_type": "$network_type",
            },
            "total_amount": {"$sum": "$amount"},
            "count": {"$sum": 1},
            "avg_rate": {"$avg": "$rate"},
            "beneficiaries": {"$addToSet": "$user_id"},
        }},
        {"$sort": {"_id.generation": 1, "_id.network_type": 1}},
    ]
    agg = await db.commissions.aggregate(pipeline).to_list(100)
    summary = []
    total_amount_all = 0.0
    total_count_all = 0
    for a in agg:
        gen = a["_id"].get("generation", 0)
        typ = a["_id"].get("type")
        net = a["_id"].get("network_type")
        if typ == "affiliate":
            label = "Afiliado Direto (cliente indicador)"
        else:
            net_label = "Equipe 1" if net == "network_1" else ("Equipe 2" if net == "network_2" else (net or "—"))
            label = f"{gen}ª geração · {net_label}"
        amt = round(a["total_amount"] or 0, 2)
        total_amount_all += amt
        total_count_all += a["count"]
        summary.append({
            "generation": gen,
            "type": typ,
            "network_type": net,
            "label": label,
            "total_amount": amt,
            "count": a["count"],
            "avg_rate_pct": round((a["avg_rate"] or 0) * 100, 3),
            "beneficiaries_count": len(a.get("beneficiaries") or []),
        })

    # Iter 41: pagina os pedidos com comissao
    recent_order_ids = await db.commissions.distinct("order_id", match)
    total_orders = len(recent_order_ids)
    skip = max(0, (page - 1) * limit)
    if recent_order_ids:
        orders = await db.orders.find(
            {"order_id": {"$in": recent_order_ids}},
            {"_id": 0, "order_id": 1, "user_id": 1, "subtotal": 1, "total": 1,
             "created_at": 1, "payment_status": 1, "order_number": 1, "invoice_number": 1}
        ).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    else:
        orders = []

    # Para cada pedido, busca todas as comissoes + hidrata usuarios
    order_ids = [o["order_id"] for o in orders]
    comms_cursor = db.commissions.find(
        {"order_id": {"$in": order_ids}, **match},
        {"_id": 0}
    ).sort("generation", 1)
    comms_list = await comms_cursor.to_list(5000)
    # Hidrata nomes/emails
    user_ids = list({c.get("user_id") for c in comms_list if c.get("user_id")} |
                    {o.get("user_id") for o in orders if o.get("user_id")})
    users_map = {}
    if user_ids:
        for u in await db.users.find({"user_id": {"$in": user_ids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "network_type": 1, "referral_code": 1}).to_list(len(user_ids)):
            users_map[u["user_id"]] = u

    recent_orders = []
    for o in orders:
        chain = [c for c in comms_list if c["order_id"] == o["order_id"]]
        # Ordena: afiliado (gen 0, type=affiliate) primeiro, depois demais por geracao
        chain.sort(key=lambda c: (
            0 if (c.get("type") == "affiliate") else (c.get("generation") or 99),
            c.get("generation") or 99,
            c.get("network_type") or "",
        ))
        chain_rows = []
        total_chain = 0.0
        for c in chain:
            u = users_map.get(c.get("user_id")) or {}
            amt = round(c.get("amount") or 0, 2)
            total_chain += amt
            chain_rows.append({
                "commission_id": c.get("commission_id"),
                "generation": c.get("generation"),
                "type": c.get("type"),
                "network_type": c.get("network_type"),
                "beneficiary_id": c.get("user_id"),
                "beneficiary_name": u.get("name") or "—",
                "beneficiary_email": u.get("email"),
                "beneficiary_network": u.get("network_type"),
                "amount": amt,
                "rate_pct": round((c.get("rate") or 0) * 100, 3),
                "status": c.get("status"),
                "retroactive": bool(c.get("retroactive")),
                "program_active_at_creation": c.get("program_active_at_creation"),
                "beneficiary_enrolled_now": bool(u.get("referral_program_active")),
            })
        customer = users_map.get(o.get("user_id")) or {}
        recent_orders.append({
            "order_id": o.get("order_id"),
            "order_number": o.get("order_number"),
            "invoice_number": o.get("invoice_number"),
            "created_at": o.get("created_at"),
            "payment_status": o.get("payment_status"),
            "subtotal": round(o.get("subtotal") or 0, 2),
            "total": round(o.get("total") or 0, 2),
            "customer_id": o.get("user_id"),
            "customer_name": customer.get("name") or "—",
            "customer_email": customer.get("email"),
            "commission_total": round(total_chain, 2),
            "chain": chain_rows,
        })

    return {
        "summary_by_generation": summary,
        "referral_sales_by_generation": await _build_referral_sales_summary(db, match),
        "totals": {
            "total_amount": round(total_amount_all, 2),
            "total_count": total_count_all,
            "orders_with_commission": total_orders,
        },
        "recent_orders": recent_orders,
        "page": page,
        "limit": limit,
        "total_orders": total_orders,
        "pages": max(1, (total_orders + limit - 1) // limit),
        "filter": {"status": status, "start": start, "end": end},
    }


@app.get("/api/admin/commissions-report")
async def admin_commissions_report(request: Request, status: str = "paid", start: Optional[str] = None, end: Optional[str] = None, tenant: Optional[str] = None, user: dict = Depends(require_admin())):
    """Relatorio agregado por usuario para envio a empresa de cartao de beneficios.
    Inclui breakdown por origem (Iter 35): Indicacao (afiliado), Equipe 1, Equipe 2.
    Iter 43: filtro por tenant.
    """
    db = request.app.db
    match = {"status": status}
    if start:
        match.setdefault("created_at", {})["$gte"] = start
    if end:
        match.setdefault("created_at", {})["$lte"] = end
    match.update(tenant_service.get_admin_tenant_filter(request, tenant))
    # Agrupa por (user_id, origem) onde origem = (type + network_type)
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": {
                "user_id": "$user_id",
                "type": "$type",
                "network_type": "$network_type",
            },
            "total": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
    ]
    agg = await db.commissions.aggregate(pipeline).to_list(20000)

    # Combina por user_id em uma estrutura final
    by_user = {}
    for a in agg:
        uid = a["_id"]["user_id"]
        if not uid:
            continue
        row = by_user.setdefault(uid, {
            "user_id": uid, "amount": 0.0, "commissions_count": 0,
            "by_source": {
                "affiliate": {"amount": 0.0, "count": 0},
                "network_1": {"amount": 0.0, "count": 0},
                "network_2": {"amount": 0.0, "count": 0},
            },
        })
        amt = round(a["total"] or 0, 2)
        cnt = a["count"]
        row["amount"] = round(row["amount"] + amt, 2)
        row["commissions_count"] += cnt
        if a["_id"].get("type") == "affiliate":
            row["by_source"]["affiliate"]["amount"] = round(row["by_source"]["affiliate"]["amount"] + amt, 2)
            row["by_source"]["affiliate"]["count"] += cnt
        else:
            net = a["_id"].get("network_type") or "network_1"
            if net not in row["by_source"]:
                row["by_source"][net] = {"amount": 0.0, "count": 0}
            row["by_source"][net]["amount"] = round(row["by_source"][net]["amount"] + amt, 2)
            row["by_source"][net]["count"] += cnt

    # Hidrata dados dos usuarios
    uids = list(by_user.keys())
    users = await db.users.find({"user_id": {"$in": uids}}, {"_id": 0, "password_hash": 0}).to_list(len(uids))
    umap = {u["user_id"]: u for u in users}
    rows = []
    for uid, r in by_user.items():
        u = umap.get(uid, {})
        bs = r["by_source"]
        rows.append({
            "user_id": uid,
            "cpf": u.get("cpf"),
            "name": u.get("name"),
            "email": u.get("email"),
            "pix_key": u.get("pix_key"),
            "amount": r["amount"],
            "commissions_count": r["commissions_count"],
            "amount_affiliate": bs["affiliate"]["amount"],
            "count_affiliate": bs["affiliate"]["count"],
            "amount_network_1": bs["network_1"]["amount"],
            "count_network_1": bs["network_1"]["count"],
            "amount_network_2": bs["network_2"]["amount"],
            "count_network_2": bs["network_2"]["count"],
        })
    rows.sort(key=lambda r: -r["amount"])

    # Totais agregados (KPIs do relatorio)
    totals = {
        "total": round(sum(r["amount"] for r in rows), 2),
        "by_source": {
            "affiliate": round(sum(r["amount_affiliate"] for r in rows), 2),
            "network_1": round(sum(r["amount_network_1"] for r in rows), 2),
            "network_2": round(sum(r["amount_network_2"] for r in rows), 2),
        },
        "users_count": len(rows),
        "commissions_count": sum(r["commissions_count"] for r in rows),
    }
    return {"rows": rows, "status": status, "period": {"start": start, "end": end}, "totals": totals}


_COMMISSIONS_COLS = [
    {"key": "user_id", "label": "user_id", "width": 22},
    {"key": "cpf", "label": "CPF", "width": 16},
    {"key": "name", "label": "Nome", "width": 28},
    {"key": "email", "label": "Email", "width": 30},
    {"key": "pix_key", "label": "Chave PIX", "width": 24},
    {"key": "amount", "label": "Valor total (R$)", "type": "money", "width": 16},
    {"key": "amount_affiliate", "label": "Indicação (R$)", "type": "money", "width": 16},
    {"key": "amount_network_1", "label": "Equipe 1 (R$)", "type": "money", "width": 14},
    {"key": "amount_network_2", "label": "Equipe 2 (R$)", "type": "money", "width": 14},
    {"key": "commissions_count", "label": "Qtd. comissões", "type": "int", "width": 14},
]


async def _commissions_rows(db, status: str, start: Optional[str], end: Optional[str]):
    """Linhas para export, agora incluindo amount_affiliate, amount_network_1, amount_network_2."""
    match = {"status": status}
    if start:
        match.setdefault("created_at", {})["$gte"] = start
    if end:
        match.setdefault("created_at", {})["$lte"] = end
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": {"user_id": "$user_id", "type": "$type", "network_type": "$network_type"},
            "total": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
    ]
    agg = await db.commissions.aggregate(pipeline).to_list(20000)
    by_user = {}
    for a in agg:
        uid = a["_id"]["user_id"]
        if not uid:
            continue
        row = by_user.setdefault(uid, {
            "user_id": uid, "amount": 0.0, "commissions_count": 0,
            "amount_affiliate": 0.0, "amount_network_1": 0.0, "amount_network_2": 0.0,
        })
        amt = round(a["total"] or 0, 2)
        row["amount"] = round(row["amount"] + amt, 2)
        row["commissions_count"] += a["count"]
        if a["_id"].get("type") == "affiliate":
            row["amount_affiliate"] = round(row["amount_affiliate"] + amt, 2)
        else:
            net = a["_id"].get("network_type") or "network_1"
            if net == "network_1":
                row["amount_network_1"] = round(row["amount_network_1"] + amt, 2)
            elif net == "network_2":
                row["amount_network_2"] = round(row["amount_network_2"] + amt, 2)
    uids = list(by_user.keys())
    users = await db.users.find({"user_id": {"$in": uids}}, {"_id": 0, "password_hash": 0}).to_list(len(uids))
    umap = {u["user_id"]: u for u in users}
    out = []
    for uid, r in by_user.items():
        u = umap.get(uid, {})
        out.append({
            "user_id": uid,
            "cpf": u.get("cpf"),
            "name": u.get("name"),
            "email": u.get("email"),
            "pix_key": u.get("pix_key"),
            "amount": r["amount"],
            "amount_affiliate": r["amount_affiliate"],
            "amount_network_1": r["amount_network_1"],
            "amount_network_2": r["amount_network_2"],
            "commissions_count": r["commissions_count"],
        })
    out.sort(key=lambda x: -x["amount"])
    return out


@app.get("/api/admin/commissions-report/export.csv")
async def admin_commissions_report_csv(request: Request, status: str = "paid", start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(require_admin())):
    import export_utils
    rows = await _commissions_rows(request.app.db, status, start, end)
    return export_utils.csv_response(export_utils.make_csv(rows, _COMMISSIONS_COLS), f"comissoes-{status}.csv")


@app.get("/api/admin/commissions-report/export.xlsx")
async def admin_commissions_report_xlsx(request: Request, status: str = "paid", start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(require_admin())):
    import export_utils
    rows = await _commissions_rows(request.app.db, status, start, end)
    return export_utils.xlsx_response(export_utils.make_xlsx(rows, _COMMISSIONS_COLS, sheet_name="Comissoes"), f"comissoes-{status}.xlsx")

# ==================== INVOICES (FATURAMENTO INTERNO) ====================

async def issue_invoice(db, order: dict):
    """Incrementa contador de notas e retorna {number, issued_at}. Nao persiste no order aqui."""
    settings = await get_settings(db)
    prefix = settings.get("invoice_prefix") or "OXX"
    # Atomico: incrementar contador
    result = await db.settings.find_one_and_update(
        {"_id": "global"},
        {"$inc": {"invoice_counter": 1}},
        return_document=True,
        upsert=True,
    )
    counter = (result or {}).get("invoice_counter", 1)
    number = f"{prefix}-{str(counter).zfill(6)}"
    return {"number": number, "issued_at": now_iso(), "counter": counter}

async def build_invoice_data(db, order: dict):
    """Monta o objeto completo de nota (empresa + pedido) para exibicao/impressao."""
    settings = await get_settings(db)
    company = {
        "name": settings.get("company_name"),
        "cnpj": settings.get("company_cnpj"),
        "address": settings.get("company_address"),
        "city": settings.get("company_city"),
        "state": settings.get("company_state"),
        "zip": settings.get("company_zip"),
        "phone": settings.get("company_phone"),
        "email": settings.get("company_email"),
    }
    # Busca CPF do usuario se existir
    buyer = await db.users.find_one({"user_id": order.get("user_id")}, {"_id": 0, "password_hash": 0}) or {}

    # Iter 68: enriquece itens de kit e SKU para exibicao completa na fatura/separacao
    order_doc = dict(order)
    items = list(order_doc.get("items") or [])
    prod_ids = [it.get("product_id") for it in items if it.get("product_id")]
    if prod_ids:
        cur = db.products.find({"product_id": {"$in": prod_ids}}, {"_id": 0, "product_id": 1, "sku": 1, "ean": 1, "is_kit": 1, "kit_items": 1})
        p_map = {}
        async for p in cur:
            p_map[p["product_id"]] = p
        enriched_items = []
        for it in items:
            it_c = dict(it)
            p = p_map.get(it_c.get("product_id")) or {}
            if not it_c.get("sku") and p.get("sku"):
                it_c["sku"] = p["sku"]
            if not it_c.get("ean") and p.get("ean"):
                it_c["ean"] = p["ean"]
            if it_c.get("is_kit") is None and p.get("is_kit"):
                it_c["is_kit"] = bool(p.get("is_kit"))
                it_c["kit_items"] = p.get("kit_items") or []
            elif it_c.get("is_kit") and not it_c.get("kit_items") and p.get("kit_items"):
                it_c["kit_items"] = p.get("kit_items") or []
            enriched_items.append(it_c)
        order_doc["items"] = enriched_items

    return {
        "invoice_number": order.get("invoice_number"),
        "invoice_issued_at": order.get("invoice_issued_at"),
        "order": order_doc,
        "company": company,
        "buyer": {
            "name": order.get("customer_name") or buyer.get("name"),
            "email": order.get("customer_email") or buyer.get("email"),
            "cpf": buyer.get("cpf"),
            "phone": buyer.get("phone"),
        },
    }

@app.get("/api/orders/{order_id}/invoice")
async def get_invoice(request: Request, order_id: str, user: dict = Depends(get_current_user)):
    """Usuario/admin consulta dados da nota do pedido."""
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    is_admin = user.get("role") == "admin" or user.get("access_level", 99) <= 1
    if not is_admin and o.get("user_id") != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")
    if not o.get("invoice_number"):
        raise HTTPException(status_code=404, detail="Nota ainda nao emitida. Pedido precisa estar pago.")
    return await build_invoice_data(db, o)

@app.post("/api/admin/orders/{order_id}/issue-invoice")
async def admin_issue_invoice(request: Request, order_id: str, user: dict = Depends(require_admin())):
    """Admin emite manualmente (caso pedido ja esteja pago sem nota, ou precise re-emitir)."""
    db = request.app.db
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not o:
        raise HTTPException(status_code=404, detail="Pedido nao encontrado")
    if o.get("order_status") not in ("paid", "shipped", "delivered"):
        raise HTTPException(status_code=400, detail="Pedido precisa estar pago para emitir nota")
    if o.get("invoice_number"):
        raise HTTPException(status_code=400, detail=f"Nota ja emitida: {o['invoice_number']}")
    inv = await issue_invoice(db, o)
    await db.orders.update_one(
        {"order_id": order_id},
        {"$set": {"invoice_number": inv["number"], "invoice_issued_at": inv["issued_at"]}},
    )
    o = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    return await build_invoice_data(db, o)

@app.get("/api/admin/invoices")
async def admin_list_invoices(request: Request, search: Optional[str] = None, tenant: Optional[str] = None, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    """Lista pedidos com nota emitida (faturamento interno). Iter 43: filtro por tenant."""
    db = request.app.db
    q = {"invoice_number": {"$ne": None}}
    q.update(tenant_service.get_admin_tenant_filter(request, tenant))
    if search:
        q["$or"] = [
            {"invoice_number": {"$regex": search, "$options": "i"}},
            {"customer_name": {"$regex": search, "$options": "i"}},
            {"customer_email": {"$regex": search, "$options": "i"}},
        ]
    total = await db.orders.count_documents(q)
    orders = await db.orders.find(q, {"_id": 0}).sort("invoice_issued_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    # Agregado faturado
    agg_match = {"invoice_number": {"$ne": None}}
    agg_match.update(tenant_service.get_admin_tenant_filter(request, tenant))
    agg = await db.orders.aggregate([
        {"$match": agg_match},
        {"$group": {"_id": None, "total": {"$sum": "$total"}, "subtotal": {"$sum": "$subtotal"}}},
    ]).to_list(1)
    totals = {"total": round((agg[0]["total"] if agg else 0), 2), "subtotal": round((agg[0]["subtotal"] if agg else 0), 2), "count": total}
    return {"invoices": orders, "total": total, "page": page, "pages": max(1, (total + limit - 1) // limit), "totals": totals}


_INVOICE_COLS = [
    {"key": "invoice_number", "label": "Nº Nota", "width": 16},
    {"key": "invoice_issued_at", "label": "Emitida em", "width": 22},
    {"key": "order_id", "label": "Pedido", "width": 22},
    {"key": "customer_name", "label": "Cliente", "width": 28},
    {"key": "customer_email", "label": "Email", "width": 30},
    {"key": "subtotal", "label": "Subtotal", "type": "money", "width": 14},
    {"key": "shipping_cost", "label": "Frete", "type": "money", "width": 12},
    {"key": "discount_amount", "label": "Desconto", "type": "money", "width": 12},
    {"key": "total", "label": "Total", "type": "money", "width": 14},
    {"key": "payment_method", "label": "Pagamento", "width": 14},
]


async def _invoices_rows(db, search: Optional[str]):
    q = {"invoice_number": {"$ne": None}}
    if search:
        q["$or"] = [
            {"invoice_number": {"$regex": search, "$options": "i"}},
            {"customer_name": {"$regex": search, "$options": "i"}},
            {"customer_email": {"$regex": search, "$options": "i"}},
        ]
    return await db.orders.find(q, {"_id": 0}).sort("invoice_issued_at", -1).to_list(10000)


@app.get("/api/admin/invoices/export.csv")
async def admin_invoices_export_csv(request: Request, search: Optional[str] = None, user: dict = Depends(require_admin())):
    import export_utils
    rows = await _invoices_rows(request.app.db, search)
    return export_utils.csv_response(export_utils.make_csv(rows, _INVOICE_COLS), "faturamento.csv")


@app.get("/api/admin/invoices/export.xlsx")
async def admin_invoices_export_xlsx(request: Request, search: Optional[str] = None, user: dict = Depends(require_admin())):
    import export_utils
    rows = await _invoices_rows(request.app.db, search)
    return export_utils.xlsx_response(export_utils.make_xlsx(rows, _INVOICE_COLS, sheet_name="Faturamento"), "faturamento.xlsx")

# ==================== WITHDRAWALS (SAQUES) ====================

async def compute_balance(db, user_id: str):
    """Calcula saldo disponivel, em quarentena, total pago, total sacado."""
    settings = await get_settings(db)
    release_days = int(settings.get("withdrawal_release_days") or 0)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=release_days)).isoformat()

    # Comissoes pagas (status=paid) ainda nao vinculadas a saque
    # Considerar quarentena: paid_at <= cutoff => available; > cutoff => quarentine
    available_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "paid", "withdrawal_id": {"$in": [None, ""]}, "paid_at": {"$lte": cutoff}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    quarantine_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "paid", "withdrawal_id": {"$in": [None, ""]}, "paid_at": {"$gt": cutoff}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    # Saques
    withdrawn_agg = await db.withdrawals.aggregate([
        {"$match": {"user_id": user_id, "status": "paid_out"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    reserved_agg = await db.withdrawals.aggregate([
        {"$match": {"user_id": user_id, "status": {"$in": ["pending", "approved"]}}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    pending_commissions_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "pending"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)

    return {
        "available": round((available_agg[0]["total"] if available_agg else 0), 2),
        "quarantine": round((quarantine_agg[0]["total"] if quarantine_agg else 0), 2),
        "pending_commissions": round((pending_commissions_agg[0]["total"] if pending_commissions_agg else 0), 2),
        "reserved_in_withdrawals": round((reserved_agg[0]["total"] if reserved_agg else 0), 2),
        "total_withdrawn": round((withdrawn_agg[0]["total"] if withdrawn_agg else 0), 2),
        "withdrawal_enabled": bool(settings.get("withdrawal_enabled")),
        "withdrawal_min_amount": float(settings.get("withdrawal_min_amount") or 0),
        "withdrawal_release_days": release_days,
    }

@app.get("/api/users/me/balance")
async def my_balance(request: Request, user: dict = Depends(get_current_user)):
    return await compute_balance(request.app.db, user["user_id"])

@app.post("/api/withdrawals")
async def create_withdrawal(request: Request, data: WithdrawalCreate, user: dict = Depends(get_current_user)):
    db = request.app.db
    settings = await get_settings(db)
    if not settings.get("withdrawal_enabled"):
        raise HTTPException(status_code=400, detail="Saques estao desativados no momento")

    min_amt = float(settings.get("withdrawal_min_amount") or 0)
    if data.amount < min_amt:
        raise HTTPException(status_code=400, detail=f"Valor minimo de saque: R$ {min_amt:.2f}")

    balance = await compute_balance(db, user["user_id"])
    if data.amount > balance["available"]:
        raise HTTPException(status_code=400, detail=f"Saldo disponivel insuficiente (R$ {balance['available']:.2f})")

    # Selecionar comissoes elegiveis (FIFO pelo paid_at) ate cobrir o valor
    release_days = int(settings.get("withdrawal_release_days") or 0)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=release_days)).isoformat()
    candidates = await db.commissions.find(
        {"user_id": user["user_id"], "status": "paid", "withdrawal_id": {"$in": [None, ""]}, "paid_at": {"$lte": cutoff}},
        {"_id": 0}
    ).sort("paid_at", 1).to_list(10000)
    selected = []
    accum = 0
    for c in candidates:
        if accum >= data.amount:
            break
        selected.append(c["commission_id"])
        accum += c["amount"]
    if accum < data.amount:
        raise HTTPException(status_code=400, detail=f"Saldo disponivel insuficiente (R$ {balance['available']:.2f})")

    wid = gen_id("wd_")
    withdrawal = {
        "withdrawal_id": wid,
        "user_id": user["user_id"],
        "user_name": user.get("name"),
        "user_email": user.get("email"),
        "amount": round(float(data.amount), 2),
        "selected_amount": round(accum, 2),
        "commission_ids": selected,
        "pix_key": data.pix_key,
        "pix_key_type": data.pix_key_type,
        "pix_name": data.pix_name,
        "pix_cpf": data.pix_cpf,
        "notes": data.notes,
        "status": "pending",  # pending -> approved -> paid_out; ou rejected
        "created_at": now_iso(),
        "decided_at": None,
        "decided_by": None,
        "admin_notes": None,
        "paid_at": None,
    }
    await db.withdrawals.insert_one(withdrawal)
    # Marca comissoes como reservadas via withdrawal_id
    await db.commissions.update_many(
        {"commission_id": {"$in": selected}},
        {"$set": {"withdrawal_id": wid}},
    )
    # Atualiza perfil do usuario com dados PIX (conveniencia)
    await db.users.update_one(
        {"user_id": user["user_id"]},
        {"$set": {
            "pix_key": data.pix_key, "pix_key_type": data.pix_key_type,
            "cpf": data.pix_cpf,
        }},
    )
    return await db.withdrawals.find_one({"withdrawal_id": wid}, {"_id": 0})

@app.get("/api/users/me/withdrawals")
async def my_withdrawals(request: Request, page: int = 1, limit: int = 20, user: dict = Depends(get_current_user)):
    db = request.app.db
    q = {"user_id": user["user_id"]}
    total = await db.withdrawals.count_documents(q)
    items = await db.withdrawals.find(q, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"withdrawals": items, "total": total, "page": page}

@app.post("/api/users/me/withdrawals/{wid}/cancel")
async def cancel_withdrawal(request: Request, wid: str, user: dict = Depends(get_current_user)):
    db = request.app.db
    w = await db.withdrawals.find_one({"withdrawal_id": wid}, {"_id": 0})
    if not w:
        raise HTTPException(status_code=404, detail="Solicitacao nao encontrada")
    if w["user_id"] != user["user_id"]:
        raise HTTPException(status_code=403, detail="Acesso negado")
    if w["status"] != "pending":
        raise HTTPException(status_code=400, detail="Apenas solicitacoes pendentes podem ser canceladas")
    await db.withdrawals.update_one({"withdrawal_id": wid}, {"$set": {"status": "cancelled", "decided_at": now_iso()}})
    await db.commissions.update_many({"withdrawal_id": wid}, {"$set": {"withdrawal_id": None}})
    return {"message": "Solicitacao cancelada"}

# === ADMIN WITHDRAWALS ===

@app.get("/api/admin/withdrawals")
async def admin_list_withdrawals(request: Request, status: Optional[str] = None, search: Optional[str] = None, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    q = {}
    if status:
        q["status"] = status
    if search:
        q["$or"] = [{"user_name": {"$regex": search, "$options": "i"}}, {"user_email": {"$regex": search, "$options": "i"}}, {"pix_cpf": search}]
    total = await db.withdrawals.count_documents(q)
    items = await db.withdrawals.find(q, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    # Agregados
    agg = await db.withdrawals.aggregate([{"$group": {"_id": "$status", "total": {"$sum": "$amount"}, "count": {"$sum": 1}}}]).to_list(10)
    summary = {s["_id"]: {"total": round(s["total"], 2), "count": s["count"]} for s in agg}
    return {"withdrawals": items, "total": total, "page": page, "summary": summary}

@app.put("/api/admin/withdrawals/{wid}/approve")
async def admin_approve_withdrawal(request: Request, wid: str, user: dict = Depends(require_admin())):
    db = request.app.db
    w = await db.withdrawals.find_one({"withdrawal_id": wid})
    if not w:
        raise HTTPException(status_code=404, detail="Nao encontrado")
    if w["status"] != "pending":
        raise HTTPException(status_code=400, detail="Status atual nao permite aprovacao")
    await db.withdrawals.update_one(
        {"withdrawal_id": wid},
        {"$set": {"status": "approved", "decided_at": now_iso(), "decided_by": user["user_id"]}},
    )
    return await db.withdrawals.find_one({"withdrawal_id": wid}, {"_id": 0})

@app.put("/api/admin/withdrawals/{wid}/reject")
async def admin_reject_withdrawal(request: Request, wid: str, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json()
    reason = (body or {}).get("reason", "")
    w = await db.withdrawals.find_one({"withdrawal_id": wid})
    if not w:
        raise HTTPException(status_code=404, detail="Nao encontrado")
    if w["status"] not in ("pending", "approved"):
        raise HTTPException(status_code=400, detail="Status atual nao permite rejeicao")
    await db.withdrawals.update_one(
        {"withdrawal_id": wid},
        {"$set": {"status": "rejected", "decided_at": now_iso(), "decided_by": user["user_id"], "admin_notes": reason}},
    )
    # Devolve comissoes
    await db.commissions.update_many({"withdrawal_id": wid}, {"$set": {"withdrawal_id": None}})
    return await db.withdrawals.find_one({"withdrawal_id": wid}, {"_id": 0})

@app.put("/api/admin/withdrawals/{wid}/mark-paid")
async def admin_mark_paid(request: Request, wid: str, user: dict = Depends(require_admin())):
    db = request.app.db
    w = await db.withdrawals.find_one({"withdrawal_id": wid})
    if not w:
        raise HTTPException(status_code=404, detail="Nao encontrado")
    if w["status"] not in ("approved", "pending"):
        raise HTTPException(status_code=400, detail="Status atual nao permite pagamento")
    now = now_iso()
    await db.withdrawals.update_one(
        {"withdrawal_id": wid},
        {"$set": {"status": "paid_out", "paid_at": now, "decided_by": user["user_id"], "decided_at": now}},
    )
    # Marcar comissoes vinculadas como paid_out
    await db.commissions.update_many(
        {"withdrawal_id": wid},
        {"$set": {"status": "paid_out", "paid_out_at": now}},
    )
    return await db.withdrawals.find_one({"withdrawal_id": wid}, {"_id": 0})

@app.get("/api/admin/withdrawals/export")
async def admin_export_withdrawals(request: Request, status: str = "approved", user: dict = Depends(require_admin())):
    """Exporta solicitacoes de saque (formato pronto para empresa de cartao de beneficios)."""
    db = request.app.db
    items = await db.withdrawals.find({"status": status}, {"_id": 0}).sort("created_at", -1).to_list(10000)
    rows = [{
        "withdrawal_id": w["withdrawal_id"],
        "cpf": w.get("pix_cpf"),
        "name": w.get("pix_name") or w.get("user_name"),
        "email": w.get("user_email"),
        "pix_key_type": w.get("pix_key_type"),
        "pix_key": w.get("pix_key"),
        "amount": w["amount"],
        "created_at": w["created_at"],
    } for w in items]
    return {"rows": rows, "status": status, "count": len(rows)}


def _withdrawals_rows(items):
    return [{
        "withdrawal_id": w["withdrawal_id"],
        "cpf": w.get("pix_cpf"),
        "name": w.get("pix_name") or w.get("user_name"),
        "email": w.get("user_email"),
        "pix_key_type": w.get("pix_key_type"),
        "pix_key": w.get("pix_key"),
        "amount": float(w.get("amount", 0) or 0),
        "created_at": w["created_at"],
    } for w in items]


@app.get("/api/admin/withdrawals/export.csv")
async def admin_export_withdrawals_csv(request: Request, status: str = "approved", user: dict = Depends(require_admin())):
    from fastapi.responses import Response as FastAPIResponse
    import io as _io
    import csv as _csv
    db = request.app.db
    items = await db.withdrawals.find({"status": status}, {"_id": 0}).sort("created_at", -1).to_list(10000)
    rows = _withdrawals_rows(items)
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(["withdrawal_id", "cpf", "name", "email", "pix_key_type", "pix_key", "amount", "created_at"])
    for r in rows:
        w.writerow([r["withdrawal_id"], r["cpf"], r["name"], r["email"], r["pix_key_type"], r["pix_key"], f"{r['amount']:.2f}", r["created_at"]])
    return FastAPIResponse(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="saques-{status}.csv"'},
    )


@app.get("/api/admin/withdrawals/export.xlsx")
async def admin_export_withdrawals_xlsx(request: Request, status: str = "approved", user: dict = Depends(require_admin())):
    from fastapi.responses import Response as FastAPIResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    import io as _io
    db = request.app.db
    items = await db.withdrawals.find({"status": status}, {"_id": 0}).sort("created_at", -1).to_list(10000)
    rows = _withdrawals_rows(items)

    wb = Workbook()
    ws = wb.active
    ws.title = "Saques"
    headers = ["ID", "CPF", "Nome", "Email", "Tipo Chave PIX", "Chave PIX", "Valor (R$)", "Criado em"]
    ws.append(headers)
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="E8731A")
    for col_i in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_i)
        c.font = head_font
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append([r["withdrawal_id"], r["cpf"], r["name"], r["email"], r["pix_key_type"], r["pix_key"], r["amount"], r["created_at"]])
    widths = [22, 16, 28, 30, 16, 30, 14, 22]
    for i, wd in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = wd

    buf = _io.BytesIO()
    wb.save(buf)
    return FastAPIResponse(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="saques-{status}.xlsx"'},
    )

# ==================== EMAIL TEMPLATES (ADMIN) ====================

class EmailTemplateIn(BaseModel):
    slug: str
    name: str
    subject: str
    body_html: str
    body_text: Optional[str] = ""
    active: bool = True

class EmailBroadcast(BaseModel):
    subject: str
    body_html: str
    body_text: Optional[str] = ""
    # target: "all" | "network_1" | "network_2" | "customer" | "admin" | "user_ids"
    target: str = "all"
    user_ids: Optional[List[str]] = None
    emails: Optional[List[EmailStr]] = None  # envio direto para emails especificos

class EmailTestIn(BaseModel):
    to: EmailStr
    subject: str = "Teste de envio - OxxPharma"
    body_html: str = "<p>Este e um teste de envio via Resend.</p>"

@app.get("/api/admin/email-templates")
async def list_email_templates(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    items = await db.email_templates.find({}, {"_id": 0}).sort("slug", 1).to_list(200)
    return {"templates": items}

@app.post("/api/admin/email-templates")
async def create_email_template(request: Request, data: EmailTemplateIn, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json()
    # Iter 43: aceita tenant opcional (None = template global, usado quando nao houver versao por tenant)
    tenant = (body.get("tenant") or "").strip().lower() or None
    # Slug+tenant deve ser unico (slug pode repetir entre tenants diferentes)
    existing = await db.email_templates.find_one({"slug": data.slug, "tenant": tenant})
    if existing:
        raise HTTPException(status_code=400, detail=f"slug '{data.slug}' ja existe para tenant '{tenant or 'global'}'")
    doc = {
        "template_id": gen_id("tpl_"),
        **data.model_dump(),
        "tenant": tenant,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    await db.email_templates.insert_one(doc)
    return await db.email_templates.find_one({"template_id": doc["template_id"]}, {"_id": 0})

@app.put("/api/admin/email-templates/{template_id}")
async def update_email_template(request: Request, template_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    body = await request.json()
    allowed = {"name", "subject", "body_html", "body_text", "active", "slug", "tenant"}
    update = {k: v for k, v in body.items() if k in allowed}
    if "tenant" in update:
        update["tenant"] = (update["tenant"] or "").strip().lower() or None
    update["updated_at"] = now_iso()
    await db.email_templates.update_one({"template_id": template_id}, {"$set": update})
    return await db.email_templates.find_one({"template_id": template_id}, {"_id": 0})

@app.delete("/api/admin/email-templates/{template_id}")
async def delete_email_template(request: Request, template_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    await db.email_templates.delete_one({"template_id": template_id})
    return {"message": "Removido"}

@app.post("/api/admin/email-templates/{template_id}/reset")
async def reset_email_template(request: Request, template_id: str, user: dict = Depends(require_admin())):
    """Restaura template padrao se for um gatilho default."""
    db = request.app.db
    doc = await db.email_templates.find_one({"template_id": template_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Template nao encontrado")
    default = next((t for t in email_service.DEFAULT_TEMPLATES if t["slug"] == doc["slug"]), None)
    if not default:
        raise HTTPException(status_code=400, detail="Este template nao possui versao padrao")
    await db.email_templates.update_one(
        {"template_id": template_id},
        {"$set": {**default, "updated_at": now_iso()}},
    )
    return await db.email_templates.find_one({"template_id": template_id}, {"_id": 0})

@app.post("/api/admin/email-test")
async def send_test_email(request: Request, data: EmailTestIn, user: dict = Depends(require_admin())):
    db = request.app.db
    result = await email_service.send_email(db, data.to, data.subject, data.body_html, meta={"type": "test", "by": user["user_id"]})
    return result

@app.post("/api/admin/email-broadcast")
async def email_broadcast(request: Request, data: EmailBroadcast, user: dict = Depends(require_admin())):
    db = request.app.db
    # Resolver destinatarios
    emails: List[str] = []
    if data.emails:
        emails.extend([str(e) for e in data.emails])
    if data.target == "user_ids" and data.user_ids:
        users = await db.users.find({"user_id": {"$in": data.user_ids}}, {"_id": 0, "email": 1}).to_list(len(data.user_ids))
        emails.extend([u.get("email") for u in users if u.get("email")])
    elif data.target in ("customer", "network_1", "network_2"):
        users = await db.users.find({"network_type": data.target}, {"_id": 0, "email": 1}).to_list(10000)
        emails.extend([u.get("email") for u in users if u.get("email")])
    elif data.target == "admin":
        users = await db.users.find({"role": "admin"}, {"_id": 0, "email": 1}).to_list(100)
        emails.extend([u.get("email") for u in users if u.get("email")])
    elif data.target == "all":
        users = await db.users.find({"status": "active"}, {"_id": 0, "email": 1}).to_list(50000)
        emails.extend([u.get("email") for u in users if u.get("email")])
    # Dedup
    emails = list({e.lower() for e in emails if e})
    if not emails:
        raise HTTPException(status_code=400, detail="Nenhum destinatario encontrado")

    # Dispara em lote (sequencial para nao saturar; Resend limita a ~10 req/s com key free)
    sent = 0
    failed = 0
    for em in emails:
        r = await email_service.send_email(db, em, data.subject, data.body_html, text=data.body_text, meta={"type": "broadcast", "target": data.target, "by": user["user_id"]})
        if r.get("sent"):
            sent += 1
        else:
            failed += 1
    return {"sent": sent, "failed": failed, "total": len(emails)}

@app.get("/api/admin/email-logs")
async def list_email_logs(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    total = await db.email_logs.count_documents({})
    logs = await db.email_logs.find({}, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"logs": logs, "total": total, "page": page}

# ==================== EXTERNAL SYNC WEBHOOK (REDE 1) ====================

class ExternalSyncUser(BaseModel):
    external_id: str
    name: str
    email: EmailStr
    leader_external_id: Optional[str] = None
    phone: Optional[str] = None
    cpf: Optional[str] = None
    voucher: Optional[float] = None  # Iter 36: saldo pre-pago em R$ vindo da Maxx

class ExternalSyncPayload(BaseModel):
    action: str = "upsert"   # "upsert" | "delete"
    users: List[ExternalSyncUser]
    default_password: Optional[str] = "oxx@pharma"

@app.post("/api/external/network1/sync")
async def external_network1_sync(request: Request, data: ExternalSyncPayload, x_webhook_token: Optional[str] = Header(None)):
    """Webhook inbound para o sistema externo sincronizar usuarios da Rede 1.

    Autenticacao: header X-Webhook-Token deve coincidir com settings.external_webhook_token.
    Actions: 'upsert' cria/atualiza, 'delete' remove network (nao apaga user).
    """
    db = request.app.db
    settings = await get_settings(db)
    expected = (settings.get("external_webhook_token") or "").strip()
    # Captura metadados da request para o log detalhado
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    raw_payload = data.model_dump() if hasattr(data, "model_dump") else None

    if not expected or not x_webhook_token or x_webhook_token != expected:
        # Log tentativa nao autorizada (preserva payload para auditoria)
        await db.webhook_logs.insert_one({
            "log_id": gen_id("whk_"), "source": "network1_sync",
            "authorized": False, "action": data.action,
            "users_count": len(data.users), "created_at": now_iso(),
            "payload": raw_payload,
            "client_ip": client_ip, "user_agent": user_agent,
            "token_provided": bool(x_webhook_token),
        })
        raise HTTPException(status_code=401, detail="Token invalido")

    stats = {"created": 0, "updated": 0, "deleted": 0, "linked_by_cpf": 0, "errors": []}
    id_map = {}
    if data.action == "upsert":
        pw_hash = hash_pw(data.default_password or "oxx@pharma")
        for row in data.users:
            try:
                existing = await find_existing_user_for_sync(db, row.external_id, str(row.email), row.cpf)
                if existing:
                    match_cpf = _clean_cpf(row.cpf)
                    existing_ext = existing.get("external_id")
                    linked_by_cpf_flag = bool(match_cpf and not existing_ext and match_cpf == _clean_cpf(existing.get("cpf")))
                    update_fields = {
                        "external_id": row.external_id,
                        "name": row.name,
                        "phone": row.phone,
                        "network_type": NETWORK_1,
                        "leader_external_id": row.leader_external_id or None,
                    }
                    if row.cpf:
                        update_fields["cpf"] = row.cpf
                        if match_cpf:
                            update_fields["cpf_digits"] = match_cpf
                    if not existing.get("email") or existing.get("email") == str(row.email).lower():
                        update_fields["email"] = str(row.email).lower()
                    # Iter 36: Voucher (saldo pre-pago)
                    # Acumula incrementos: cada chamada com voucher>0 ADICIONA ao saldo,
                    # cada chamada com voucher=0 nao zera o saldo (mantem o que tem).
                    # Usa unique key (external_id + voucher_token) para evitar duplicacao.
                    if row.voucher is not None and row.voucher > 0:
                        # Soma ao saldo existente
                        await db.users.update_one(
                            {"user_id": existing["user_id"]},
                            {"$inc": {"voucher_balance": float(row.voucher)},
                             "$push": {"voucher_history": {
                                 "delta": float(row.voucher),
                                 "source": "maxx_sync",
                                 "external_id": row.external_id,
                                 "received_at": now_iso(),
                             }}},
                        )
                    await db.users.update_one(
                        {"user_id": existing["user_id"]},
                        {"$set": update_fields},
                    )
                    id_map[row.external_id] = existing["user_id"]
                    stats["updated"] += 1
                    if linked_by_cpf_flag:
                        stats["linked_by_cpf"] += 1
                else:
                    uid = gen_id("user_")
                    cpf_clean = _clean_cpf(row.cpf)
                    voucher_init = float(row.voucher) if (row.voucher and row.voucher > 0) else 0.0
                    await db.users.insert_one({
                        "user_id": uid, "email": row.email.lower(),
                        "password_hash": pw_hash, "name": row.name,
                        "phone": row.phone, "role": "customer", "access_level": 99,
                        "status": "active", "addresses": [],
                        "sponsor_id": None, "sponsor_code": None,
                        "network_type": NETWORK_1,
                        "network_sponsor_id": None,
                        "external_id": row.external_id,
                        "leader_external_id": row.leader_external_id or None,
                        "cpf": row.cpf or None,
                        "cpf_digits": cpf_clean,
                        "voucher_balance": voucher_init,
                        "voucher_history": ([{
                            "delta": voucher_init,
                            "source": "maxx_sync",
                            "external_id": row.external_id,
                            "received_at": now_iso(),
                        }] if voucher_init > 0 else []),
                        "must_set_password": True,  # primeiro acesso obriga a definir senha
                        "referral_program_active": False,
                        "created_at": now_iso(),
                    })
                    id_map[row.external_id] = uid
                    stats["created"] += 1
            except Exception as e:
                stats["errors"].append({"external_id": row.external_id, "error": str(e)})
        # Resolver lideres (helper centralizado: persiste leader_external_id +
        # tenta resolver para este batch e tambem para usuarios pendentes na base)
        link_stats = await resolve_leader_links(db, data.users, id_map)
        stats.update(link_stats)
    elif data.action == "delete":
        for row in data.users:
            existing = await db.users.find_one({"external_id": row.external_id})
            if existing:
                await db.users.update_one(
                    {"user_id": existing["user_id"]},
                    {"$set": {"network_type": NETWORK_CUSTOMER, "network_sponsor_id": None, "revoked_at": now_iso()}},
                )
                stats["deleted"] += 1
    else:
        raise HTTPException(status_code=400, detail=f"action '{data.action}' invalida")

    await db.webhook_logs.insert_one({
        "log_id": gen_id("whk_"), "source": "network1_sync",
        "authorized": True, "action": data.action,
        "users_count": len(data.users), "stats": stats, "created_at": now_iso(),
        "payload": raw_payload,
        "client_ip": client_ip, "user_agent": user_agent,
        "id_map": id_map,
    })
    return stats

@app.get("/api/admin/webhook-logs")
async def list_webhook_logs(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_super_admin())):
    db = request.app.db
    # Lista nao retorna o payload completo (economiza banda) - so resumo
    logs = await db.webhook_logs.find(
        {},
        {"_id": 0, "payload": 0},
    ).sort("created_at", -1).skip((page - 1) * limit).limit(limit).to_list(limit)
    total = await db.webhook_logs.count_documents({})
    return {"logs": logs, "total": total, "page": page, "limit": limit, "pages": max(1, (total + limit - 1) // limit)}


@app.get("/api/admin/webhook-logs/{log_id}")
async def get_webhook_log_detail(request: Request, log_id: str, user: dict = Depends(require_super_admin())):
    """Retorna o log completo com payload, headers e mapeamento de IDs."""
    db = request.app.db
    log = await db.webhook_logs.find_one({"log_id": log_id}, {"_id": 0})
    if not log:
        raise HTTPException(status_code=404, detail="Log nao encontrado")
    return log


@app.post("/api/admin/webhook-token/regenerate")
async def regenerate_webhook_token(request: Request, user: dict = Depends(require_super_admin())):
    db = request.app.db
    token = gen_referral_code() + gen_referral_code()
    await db.settings.update_one({"_id": "global"}, {"$set": {"external_webhook_token": token, "updated_at": now_iso()}})
    return {"external_webhook_token": token}

@app.get("/api/admin/points-report/export.xlsx")
async def admin_points_report_xlsx(request: Request, start: Optional[str] = None, end: Optional[str] = None,
                                    user_id: Optional[str] = None, user: dict = Depends(require_admin())):
    """Exporta relatorio de pontos em XLSX (Data/Hora, ID, Nome, Pontos totais)."""
    from fastapi.responses import Response as FastAPIResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    import io
    db = request.app.db
    q = {}
    if start:
        q.setdefault("registered_at", {})["$gte"] = start
    if end:
        q.setdefault("registered_at", {})["$lte"] = end
    if user_id:
        q["user_id"] = user_id
    logs = await db.points_log.find(q, {"_id": 0}).sort("registered_at", -1).to_list(100000)

    # Agrupa por user (Data/Hora=ultimo registro do user, ID, Nome, Pontos totais)
    # Conforme pedido: layout simples com colunas Data/Hora, ID, Nome, Pontos totais
    wb = Workbook()
    ws = wb.active
    ws.title = "Relatorio de Pontos"

    # Estilos
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="E8731A", end_color="E8731A", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center")
    thin = Side(border_style="thin", color="CCCCCC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    headers = ["Data/Hora", "ID", "Nome", "Pontos totais"]
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = border

    # Dados (1 linha por registro de ponto)
    for row_idx, l in enumerate(logs, start=2):
        # Formata Data/Hora pt-BR
        dt = l.get("registered_at", "")
        try:
            dt_obj = datetime.fromisoformat(dt.replace("Z", "+00:00"))
            dt_fmt = dt_obj.strftime("%d/%m/%Y %H:%M:%S")
        except Exception:
            dt_fmt = dt
        ws.cell(row=row_idx, column=1, value=dt_fmt).border = border
        ws.cell(row=row_idx, column=2, value=l.get("user_external_id") or l.get("user_id") or "").border = border
        ws.cell(row=row_idx, column=3, value=l.get("user_name") or "").border = border
        c4 = ws.cell(row=row_idx, column=4, value=float(l.get("points_total") or 0))
        c4.number_format = "#,##0.00"
        c4.border = border

    # Auto-ajusta largura
    widths = [22, 28, 32, 16]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = "A2"
    # Filtro auto
    if logs:
        ws.auto_filter.ref = f"A1:D{len(logs) + 1}"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return FastAPIResponse(
        content=buf.read(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="relatorio-pontos.xlsx"'},
    )


# ==================== CORREIOS / FRETE ====================

@app.get("/api/admin/correios-config")
async def admin_correios_config(request: Request, user: dict = Depends(require_admin())):
    return await correios_service.get_config(request.app.db)


@app.put("/api/admin/correios-config")
async def admin_update_correios_config(request: Request, user: dict = Depends(require_admin())):
    body = await request.json() or {}
    try:
        cfg = await correios_service.update_config(request.app.db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return cfg


@app.get("/api/admin/correios-logs")
async def admin_correios_logs(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    total = await db.correios_logs.count_documents({})
    logs = await db.correios_logs.find({}, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"logs": logs, "total": total, "page": page}


# ============ Melhor Envio ============
@app.get("/api/admin/melhorenvio/config")
async def me_admin_get_config(request: Request, user: dict = Depends(require_super_admin())):
    db = request.app.db
    cfg = await melhorenvio_service.get_config(db)
    connected = await melhorenvio_service.is_connected(db)
    tokens = await melhorenvio_service.get_tokens(db)
    # Nao retornar o client_secret integral
    masked_secret = ""
    if cfg.get("client_secret"):
        s = cfg["client_secret"]
        masked_secret = (s[:4] + "•" * max(len(s) - 8, 4) + s[-4:]) if len(s) >= 8 else "••••"
    frontend_origin = request.headers.get("origin") or ""
    # URL de callback derivada do Host atual (funciona em preview + produção)
    host = request.headers.get("host", "")
    scheme = request.headers.get("x-forwarded-proto", "https")
    default_callback = f"{scheme}://{host}/api/admin/melhorenvio/callback" if host else "/api/admin/melhorenvio/callback"
    callback_url = cfg.get("redirect_uri") or default_callback
    return {
        **cfg,
        "client_secret": masked_secret,
        "has_client_secret": bool(cfg.get("client_secret")),
        "connected": connected,
        "token_expires_at": tokens.get("expires_at"),
        "token_last_refresh_at": tokens.get("last_refresh_at"),
        "suggested_callback_url": callback_url,
        "frontend_origin": frontend_origin,
    }


@app.put("/api/admin/melhorenvio/config")
async def me_admin_put_config(request: Request, user: dict = Depends(require_super_admin())):
    db = request.app.db
    body = await request.json() or {}
    # Client secret vazio/mascarado nao deve sobrescrever - proteger
    if not body.get("client_secret") or "•" in str(body.get("client_secret")):
        body.pop("client_secret", None)
    cfg = await melhorenvio_service.update_config(db, body)
    # Mascarar no retorno
    s = cfg.get("client_secret") or ""
    cfg["client_secret"] = (s[:4] + "•" * max(len(s) - 8, 4) + s[-4:]) if len(s) >= 8 else ("••••" if s else "")
    cfg["has_client_secret"] = bool(s)
    return cfg


@app.post("/api/admin/melhorenvio/authorize-url")
async def me_admin_authorize_url(request: Request, user: dict = Depends(require_super_admin())):
    """Gera URL para o admin autorizar a integracao."""
    db = request.app.db
    cfg = await melhorenvio_service.get_config(db)
    if not cfg.get("client_id") or not cfg.get("redirect_uri"):
        raise HTTPException(status_code=400, detail="Configure client_id e redirect_uri primeiro")
    state = gen_id("state_")
    # Salvar state para validar no callback
    await db.app_credentials.update_one(
        {"_id": "melhorenvio_oauth_state"},
        {"$set": {"state": state, "created_at": now_iso(), "created_by": user["user_id"]}},
        upsert=True,
    )
    url = melhorenvio_service.build_authorize_url(cfg, state)
    return {"authorize_url": url, "state": state}


@app.get("/api/admin/melhorenvio/callback")
async def me_admin_callback(request: Request, code: Optional[str] = None, state: Optional[str] = None, error: Optional[str] = None, error_description: Optional[str] = None):
    """Callback OAuth2. O usuario chega aqui vindo do Melhor Envio.
    Como o admin pode estar autenticado via JWT no browser, redirecionamos para a tela
    de admin com os resultados como query params.
    """
    db = request.app.db
    frontend_url = request.headers.get("referer") or os.environ.get("FRONTEND_URL", "")
    # Tentar derivar frontend URL do Origin/Host
    if not frontend_url:
        host = request.headers.get("host", "")
        scheme = request.headers.get("x-forwarded-proto", "https")
        frontend_url = f"{scheme}://{host}"
    redirect_back = f"{frontend_url.rstrip('/')}/backoffice/melhor-envio"

    if error:
        return RedirectResponse(url=f"{redirect_back}?me_error={error}&me_desc={(error_description or '')[:200]}")

    # Validar state
    state_doc = await db.app_credentials.find_one({"_id": "melhorenvio_oauth_state"}) or {}
    if not code or not state or state != state_doc.get("state"):
        return RedirectResponse(url=f"{redirect_back}?me_error=invalid_state")

    try:
        await melhorenvio_service.exchange_code(db, code)
        await db.app_credentials.delete_one({"_id": "melhorenvio_oauth_state"})
        return RedirectResponse(url=f"{redirect_back}?me_success=1")
    except Exception as e:
        logger.exception("me callback exchange falhou")
        return RedirectResponse(url=f"{redirect_back}?me_error=exchange_failed&me_desc={str(e)[:200]}")


@app.post("/api/admin/melhorenvio/disconnect")
async def me_admin_disconnect(request: Request, user: dict = Depends(require_super_admin())):
    db = request.app.db
    await melhorenvio_service.clear_tokens(db)
    return {"success": True}


@app.post("/api/admin/melhorenvio/refresh")
async def me_admin_refresh(request: Request, user: dict = Depends(require_super_admin())):
    db = request.app.db
    try:
        await melhorenvio_service.refresh_access_token(db)
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/admin/melhorenvio/test-calculate")
async def me_admin_test(request: Request, user: dict = Depends(require_super_admin())):
    """Teste rapido: {cep_origin, cep_destination, weight_kg, length_cm, width_cm, height_cm, insurance_value}."""
    db = request.app.db
    body = await request.json() or {}
    items = [{
        "weight_kg": float(body.get("weight_kg") or 0.5),
        "length_cm": float(body.get("length_cm") or 16),
        "width_cm": float(body.get("width_cm") or 11),
        "height_cm": float(body.get("height_cm") or 2),
        "insurance_value": float(body.get("insurance_value") or 50),
        "quantity": 1,
    }]
    return await melhorenvio_service.calculate_shipping(
        db,
        cep_destination=body.get("cep_destination") or "",
        items=items,
        cep_origin=body.get("cep_origin"),
        insurance_value=float(body.get("insurance_value") or 0),
    )


@app.get("/api/admin/melhorenvio/logs")
async def me_admin_logs(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_super_admin())):
    db = request.app.db
    total = await db.melhorenvio_logs.count_documents({})
    logs = await db.melhorenvio_logs.find({}, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"logs": logs, "total": total, "page": page}


@app.post("/api/shipping/calculate")
async def public_calculate_shipping(request: Request):
    """Endpoint publico para calcular frete: {cep_destination, items:[{product_id,quantity}]}.

    Para usuarios autenticados, podemos buscar o carrinho automaticamente.
    """
    db = request.app.db
    body = await request.json() or {}
    cep = body.get("cep_destination") or body.get("cep") or ""
    items_in = body.get("items") or []
    declared_value = float(body.get("declared_value") or 0)

    full_items = []
    for it in items_in:
        pid = it.get("product_id")
        qty = int(it.get("quantity") or 1)
        if pid:
            prod = await db.products.find_one({"product_id": pid}, {"_id": 0})
            if prod:
                full_items.append({
                    "weight": prod.get("weight") or 0.3,
                    "length_cm": prod.get("length_cm"),
                    "width_cm": prod.get("width_cm"),
                    "height_cm": prod.get("height_cm"),
                    "quantity": qty,
                })
        else:
            full_items.append({
                "weight": float(it.get("weight") or 0.3),
                "length_cm": it.get("length_cm"),
                "width_cm": it.get("width_cm"),
                "height_cm": it.get("height_cm"),
                "quantity": qty,
            })

    # Se nao veio items, tenta usar carrinho do usuario logado
    if not full_items:
        token = request.headers.get("authorization", "").replace("Bearer ", "")
        if token:
            try:
                payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
                uid = payload.get("sub")
                cart = await db.carts.find_one({"user_id": uid}, {"_id": 0})
                if cart:
                    for ci in cart.get("items", []):
                        prod = await db.products.find_one({"product_id": ci["product_id"]}, {"_id": 0})
                        if prod:
                            full_items.append({
                                "weight": prod.get("weight") or 0.3,
                                "length_cm": prod.get("length_cm"),
                                "width_cm": prod.get("width_cm"),
                                "height_cm": prod.get("height_cm"),
                                "quantity": ci["quantity"],
                            })
            except Exception:
                pass

    result = None
    settings = await _get_site_settings(db, tenant_service.get_tenant(request))
    provider = (settings.get("shipping_provider") or "correios").lower()

    # Roteamento por provider
    if provider == "melhorenvio":
        me_items = [{
            "weight_kg": it.get("weight") or 0.3,
            "length_cm": it.get("length_cm"),
            "width_cm": it.get("width_cm"),
            "height_cm": it.get("height_cm"),
            "quantity": it.get("quantity", 1),
            "insurance_value": (declared_value / max(len(full_items), 1)) if declared_value else 0,
        } for it in full_items]
        result = await melhorenvio_service.calculate_shipping(db, cep, me_items, insurance_value=declared_value)
        # Fallback para correios se Melhor Envio falhar
        if result.get("error") or not result.get("options"):
            if settings.get("shipping_fallback_to_correios"):
                result = await correios_service.calculate_freight(db, cep, full_items, declared_value)
    else:
        result = await correios_service.calculate_freight(db, cep, full_items, declared_value)

    # Garanta que result é um dict (pode retornar None em casos extremos)
    if not isinstance(result, dict):
        result = {}

    # Aplica frete grátis se configurado em site_settings
    fs_label = settings.get("free_shipping_label") or "Frete grátis"
    subtotal = float(body.get("subtotal") or declared_value or 0)

    # Descobrir user logado (se houver) para checar audiencia
    current_user_doc = None
    _tok = request.headers.get("authorization", "").replace("Bearer ", "")
    if _tok:
        try:
            payload = jwt.decode(_tok, JWT_SECRET, algorithms=[JWT_ALGORITHM])
            current_user_doc = await db.users.find_one({"user_id": payload.get("sub")}, {"_id": 0, "network_type": 1, "category_ids": 1})
        except Exception:
            pass

    apply_free, fs_info = _evaluate_free_shipping(settings, current_user_doc, subtotal)
    apply_flat, flat_info = (False, {}) if apply_free else _evaluate_flat_shipping_promo(settings, subtotal)

    if apply_free and isinstance(result, dict):
        # Zera price em todos os options retornados (e marca como gratis)
        for opt in (result.get("options") or []):
            opt["original_price"] = float(opt.get("price") or 0)
            opt["price"] = 0.0
            opt["free_shipping"] = True
            opt["free_shipping_label"] = fs_label
        result["free_shipping_applied"] = True
        result["free_shipping_label"] = fs_label
        result["flat_shipping_applied"] = False
    elif apply_flat and isinstance(result, dict):
        flat_price = float(flat_info.get("price") or 0)
        flat_label = flat_info.get("label") or "Frete fixo promocional"
        opts_list = result.get("options") or []
        if opts_list:
            # Quando ha frete fixo promocional ativo, exibe APENAS uma opcao (priorizando PAC)
            pac_opt = next(
                (
                    o for o in opts_list
                    if "pac" in str(o.get("label") or o.get("service_name") or o.get("name") or "").lower()
                    or str(o.get("code") or o.get("service_id") or "") == "03298"
                ),
                None,
            )
            chosen = dict(pac_opt or min(opts_list, key=lambda o: float(o.get("price") or 0)))
            svc_name = chosen.get("service_name") or chosen.get("name") or chosen.get("label") or "PAC"
            dl_days = chosen.get("delivery_days") if chosen.get("delivery_days") is not None else chosen.get("deadline_days")
            chosen["original_price"] = float(chosen.get("price") or 0)
            chosen["price"] = flat_price
            chosen["flat_shipping"] = True
            chosen["flat_shipping_label"] = flat_label
            chosen["service_name"] = svc_name
            chosen["name"] = svc_name
            chosen["label"] = svc_name
            if not chosen.get("carrier") and not chosen.get("company_name"):
                chosen["carrier"] = "Correios"
            if dl_days is not None:
                chosen["delivery_days"] = dl_days
            result["options"] = [chosen]
        else:
            result["options"] = [{
                "service_id": "flat_promo_pac",
                "code": "03298",
                "service_name": "PAC",
                "name": "PAC",
                "label": "PAC",
                "company_name": "Correios",
                "carrier": "Correios",
                "price": flat_price,
                "original_price": flat_price,
                "flat_shipping": True,
                "flat_shipping_label": flat_label,
                "delivery_days": None,
            }]
        result["free_shipping_applied"] = False
        result["flat_shipping_applied"] = True
        result["flat_shipping_price"] = flat_price
        result["flat_shipping_label"] = flat_label
        if fs_info.get("free_shipping_threshold"):
            result["free_shipping_threshold"] = fs_info["free_shipping_threshold"]
            result["free_shipping_remaining"] = fs_info["free_shipping_remaining"]
    else:
        result["free_shipping_applied"] = False
        result["flat_shipping_applied"] = False
        if fs_info.get("free_shipping_threshold"):
            result["free_shipping_threshold"] = fs_info["free_shipping_threshold"]
            result["free_shipping_remaining"] = fs_info["free_shipping_remaining"]

    # Garanta que options lista existe
    if not result.get("options"):
        result["options"] = []

    # Verifica elegibilidade de Retirada no Local para o CEP informado
    try:
        ship_cfg = await correios_service.get_config(db)
        p_ok, p_reason = correios_service.is_cep_eligible_for_pickup(cep, ship_cfg)
        result["pickup_eligible"] = p_ok
        result["pickup_reason"] = p_reason
    except Exception:
        result["pickup_eligible"] = False
        result["pickup_reason"] = ""

    return result


# ==================== FREE SHIPPING EVALUATION (Iter 42g) ====================

def _user_matches_rule(u: dict | None, rule: dict, subtotal: float) -> bool:
    """Avalia uma unica regra de frete gratis. AND interno: todos os criterios da
    propria regra devem casar. OR externo (entre regras) eh feito pelo evaluator.
    Schema da regra:
      {
        "name": str,
        "account_types": ["customer","network_1","network_2"],  # opcional
        "categories": ["cat_id"],                                # opcional
        "min_subtotal": float,                                    # opcional (>0)
      }
    Regra com TODOS criterios vazios = match universal (libera para todo mundo).
    """
    account_types = rule.get("account_types") or []
    categories = rule.get("categories") or []
    min_sub = float(rule.get("min_subtotal") or 0)

    if min_sub > 0 and subtotal < min_sub:
        return False

    # Se nao define publico, qualquer um passa (rule do tipo "valor minimo apenas")
    if not account_types and not categories:
        return True

    if not u:
        return False
    ntype = u.get("network_type") or "customer"
    if account_types and ntype in account_types:
        return True
    if categories:
        ucats = u.get("category_ids") or []
        for c in categories:
            if c in ucats:
                return True
    return False


def _evaluate_free_shipping(settings: dict, user_doc: dict | None, subtotal: float) -> tuple[bool, dict]:
    """Retorna (apply_free, info_dict).

    Suporta os 2 schemas:
      - NOVO: settings['free_shipping_rules'] = [ {rule}, {rule}, ... ]  (OR)
      - LEGADO: free_shipping_mode + free_shipping_min_subtotal + free_shipping_audiences

    Quando 'free_shipping_rules' existe e nao esta vazio, ele PREVALECE.
    """
    if not settings.get("free_shipping_enabled", True):
        # Iter 42g: flag opcional para desligar tudo de uma vez
        return False, {"reason": "disabled"}

    rules = settings.get("free_shipping_rules") or []
    if rules:
        for r in rules:
            if _user_matches_rule(user_doc, r, subtotal):
                return True, {"matched_rule": r.get("name") or "regra"}
        # Nenhuma regra casou: pegar a regra com menor min_subtotal para mostrar threshold
        thresholds = [float(r.get("min_subtotal") or 0) for r in rules if (r.get("min_subtotal") or 0) > 0]
        info = {"matched_rule": None}
        if thresholds:
            min_t = min(thresholds)
            info["free_shipping_threshold"] = min_t
            info["free_shipping_remaining"] = max(0.0, min_t - subtotal)
        return False, info

    # ----- Fallback LEGADO -----
    mode = (settings.get("free_shipping_mode") or "off").lower()
    fs_min = float(settings.get("free_shipping_min_subtotal") or 0)
    fs_audiences = settings.get("free_shipping_audiences") or []

    if mode == "all":
        return True, {"matched_rule": "all"}
    if mode == "above" and fs_min > 0 and subtotal >= fs_min:
        return True, {"matched_rule": "above"}
    if mode == "audiences":
        # match audience
        matches = False
        if user_doc:
            ntype = user_doc.get("network_type") or "customer"
            if ntype in fs_audiences:
                matches = True
            else:
                ucats = user_doc.get("category_ids") or []
                for tok in fs_audiences:
                    if isinstance(tok, str) and tok.startswith("cat:") and tok[4:] in ucats:
                        matches = True
                        break
        if matches and (fs_min <= 0 or subtotal >= fs_min):
            return True, {"matched_rule": "audiences"}

    info = {"matched_rule": None}
    if mode == "above" and fs_min > 0:
        info["free_shipping_threshold"] = fs_min
        info["free_shipping_remaining"] = max(0.0, fs_min - subtotal)
    return False, info


def _evaluate_flat_shipping_promo(settings: dict, subtotal: float) -> tuple[bool, dict]:
    """Avalia promoção de frete fixo (ex: R$ 15,00 para compras até X valor entre start_date e end_date)."""
    if not settings or not settings.get("flat_shipping_enabled"):
        return False, {}
    price = round(float(settings.get("flat_shipping_price") or 0), 2)
    if price < 0:
        return False, {}
    min_sub = float(settings.get("flat_shipping_min_subtotal") or 0)
    max_sub = float(settings.get("flat_shipping_max_subtotal") or 0)
    sub = float(subtotal or 0)
    if sub <= 0:
        return False, {}
    if min_sub > 0 and sub < min_sub:
        return False, {"reason": "below_min"}
    if max_sub > 0 and sub > max_sub:
        return False, {"reason": "above_max"}

    # Checa periodo (horario de Brasilia)
    today_br = datetime.now(tz=multiplier_campaign.TZ_BR).strftime("%Y-%m-%d")
    start_d = str(settings.get("flat_shipping_start_date") or "").strip()[:10]
    end_d = str(settings.get("flat_shipping_end_date") or "").strip()[:10]
    if start_d and today_br < start_d:
        return False, {"reason": "not_started"}
    if end_d and today_br > end_d:
        return False, {"reason": "expired"}

    return True, {
        "price": price,
        "label": (settings.get("flat_shipping_label") or "Frete fixo promocional").strip(),
        "max_subtotal": max_sub,
        "start_date": start_d,
        "end_date": end_d,
    }


# ==================== /FREE SHIPPING ====================


@app.post("/api/admin/correios-test")
async def admin_correios_test(request: Request, user: dict = Depends(require_admin())):
    """Testa configuracao atual com CEP + peso fornecido."""
    body = await request.json() or {}
    cep = body.get("cep_destination") or "01310100"
    weight = float(body.get("weight") or 0.5)
    items = [{"weight": weight, "quantity": 1}]
    result = await correios_service.calculate_freight(request.app.db, cep, items, 0)
    return result


@app.post("/api/admin/correios-test-auth")
async def admin_correios_test_auth(request: Request, user: dict = Depends(require_admin())):
    """Testa apenas autenticacao com Correios CWS (sem calcular frete)."""
    token = await correios_service.get_correios_auth_token(request.app.db)
    cfg = await correios_service.get_config(request.app.db)
    if token:
        return {
            "ok": True,
            "environment": cfg.get("correios_environment"),
            "token_preview": token[:24] + "...",
        }
    return {"ok": False, "error": "Falha na autenticação CWS com Correios"}


@app.post("/api/admin/shipping/test-tracking")
async def admin_shipping_test_tracking(request: Request, user: dict = Depends(require_admin())):
    """Endpoint de diagnostico e teste de rastreamento em tempo real com log passo a passo."""
    body = await request.json() or {}
    tracking_code = body.get("tracking_code") or ""
    if not tracking_code:
        raise HTTPException(status_code=400, detail="Código de rastreamento é obrigatório")
    return await correios_service.diagnose_tracking(request.app.db, tracking_code)


@app.post("/api/admin/shipping/test-freight")
async def admin_shipping_test_freight(request: Request, user: dict = Depends(require_admin())):
    """Testa cotacao de frete em tempo real para um CEP de destino."""
    body = await request.json() or {}
    cep = body.get("cep") or body.get("cep_destination") or ""
    if not cep:
        raise HTTPException(status_code=400, detail="CEP de destino é obrigatório")
    items = body.get("items") or [{"weight": float(body.get("weight") or 0.5), "quantity": 1}]
    res = await correios_service.calculate_freight(request.app.db, cep, items)
    if isinstance(res, dict):
        ship_cfg = await correios_service.get_config(request.app.db)
        p_ok, p_reason = correios_service.is_cep_eligible_for_pickup(cep, ship_cfg)
        res["pickup_eligible"] = p_ok
        res["pickup_reason"] = p_reason
    return res


@app.post("/api/admin/shipping/sync-tracking")
async def admin_shipping_sync_tracking(request: Request, user: dict = Depends(require_admin())):
    """Dispara a sincronizacao e rastreamento automatico de todos os pedidos em transito imediatamente."""
    return await correios_service.run_automatic_tracking_cycle(request.app.db)


@app.get("/api/admin/shipping/notifications")
async def admin_shipping_notifications(request: Request, limit: int = 50, user: dict = Depends(require_admin())):
    """Retorna historico de notificacoes de rastreio disparadas por e-mail."""
    db = request.app.db
    logs = await db.tracking_notifications.find({}, {"_id": 0}).sort("sent_at", -1).limit(limit).to_list(limit)
    return {"notifications": logs, "total": len(logs)}


# ==================== MAXX MMN INTEGRATION ====================

def _mask_secret(v: str) -> str:
    if not v: return ""
    s = str(v)
    if len(s) <= 6: return "•" * len(s)
    return f"{s[:3]}{'•' * (len(s) - 6)}{s[-3:]}"


@app.get("/api/admin/maxx-config")
async def admin_maxx_config(request: Request, user: dict = Depends(require_super_admin())):
    cfg = await maxx_service.get_config(request.app.db)
    # Mascara segredo para nao vazar em screenshots/print
    raw = cfg.get("maxx_auth_value") or ""
    cfg["maxx_auth_value"] = _mask_secret(raw)
    cfg["maxx_auth_value_length"] = len(raw)
    cfg["maxx_auth_value_configured"] = bool(raw)
    return cfg


@app.put("/api/admin/maxx-config")
async def admin_update_maxx_config(request: Request, user: dict = Depends(require_super_admin())):
    body = await request.json() or {}
    try:
        cfg = await maxx_service.update_config(request.app.db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Retorna mascarado tambem no PUT para UX consistente
    raw = cfg.get("maxx_auth_value") or ""
    cfg["maxx_auth_value"] = _mask_secret(raw)
    cfg["maxx_auth_value_length"] = len(raw)
    cfg["maxx_auth_value_configured"] = bool(raw)
    return cfg


@app.post("/api/admin/maxx-sync-points")
async def admin_maxx_sync(request: Request, user: dict = Depends(require_super_admin())):
    """Dispara envio manual de TODOS os pontos pendentes para o Maxx."""
    return await maxx_service.send_pending_batch(request.app.db, kind="manual")


@app.post("/api/admin/maxx-test-send")
async def admin_maxx_test_send(request: Request, user: dict = Depends(require_super_admin())):
    """Envia um ponto de TESTE para a API Maxx referenciando um usuario real,
    SEM persistir no points_log. Body: {user_id, points_value?, product_name?}.
    """
    db = request.app.db
    body = await request.json() or {}
    uid = (body.get("user_id") or "").strip()
    if not uid:
        raise HTTPException(status_code=400, detail="user_id e obrigatorio")
    return await maxx_service.send_test_for_user(
        db, uid,
        points_value=float(body.get("points_value") or 1.0),
        product_name=str(body.get("product_name") or "[TESTE] Integracao API"),
    )


@app.get("/api/admin/maxx-test-users")
async def admin_maxx_test_users(request: Request, q: str = "", limit: int = 30, user: dict = Depends(require_super_admin())):
    """Busca usuarios para o seletor do teste Maxx. Filtra por nome/email/cpf/external_id."""
    db = request.app.db
    query = {}
    if q:
        import re
        rx = re.compile(re.escape(q), re.IGNORECASE)
        query = {"$or": [{"name": rx}, {"email": rx}, {"cpf": rx}, {"external_id": rx}]}
    users = await db.users.find(
        query,
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "external_id": 1, "network_type": 1, "cpf": 1},
    ).sort("name", 1).limit(min(limit, 100)).to_list(min(limit, 100))
    return {"users": users}


@app.post("/api/admin/maxx-sync-points/{log_id}")
async def admin_maxx_sync_one(request: Request, log_id: str, user: dict = Depends(require_super_admin())):
    """Reenviar um registro especifico."""
    db = request.app.db
    p = await db.points_log.find_one({"log_id": log_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Log nao encontrado")
    return await maxx_service.send_points(db, [p], kind="manual")


@app.get("/api/admin/maxx-pending-by-user")
async def admin_maxx_pending_by_user(request: Request, user: dict = Depends(require_super_admin())):
    """Agrega points_log pendentes (sent_to_maxx=false AND applied_externally=false)
    por usuario. Usado para o admin enviar em massa por pessoa usuarios que foram
    vinculados via sync CPF apos ja terem gerado pontos."""
    db = request.app.db
    pipeline = [
        {"$match": {
            "$and": [
                {"$or": [{"sent_to_maxx": {"$ne": True}}, {"sent_to_maxx": {"$exists": False}}]},
                {"$or": [{"applied_externally": {"$ne": True}}, {"applied_externally": {"$exists": False}}]},
            ]
        }},
        {"$group": {
            "_id": "$user_id",
            "user_name": {"$first": "$user_name"},
            "user_email": {"$first": "$user_email"},
            "user_external_id": {"$first": "$user_external_id"},
            "points_total": {"$sum": "$points_total"},
            "records_count": {"$sum": 1},
            "oldest_at": {"$min": "$registered_at"},
            "latest_at": {"$max": "$registered_at"},
        }},
        {"$sort": {"latest_at": -1}},
    ]
    rows = await db.points_log.aggregate(pipeline).to_list(5000)
    out = []
    for r in rows:
        uid = r.pop("_id", None)
        has_external = bool(r.get("user_external_id"))
        # Buscar dados frescos do user (pode ter sido vinculado depois)
        udoc = await db.users.find_one({"user_id": uid}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "external_id": 1, "cpf": 1, "network_type": 1}) or {}
        out.append({
            "user_id": uid,
            "user_name": udoc.get("name") or r.get("user_name"),
            "user_email": udoc.get("email") or r.get("user_email"),
            "user_external_id": udoc.get("external_id"),
            "cpf": udoc.get("cpf"),
            "network_type": udoc.get("network_type"),
            "linked": bool(udoc.get("external_id")),
            "previous_external_id_on_log": has_external,
            "points_total": round(float(r.get("points_total") or 0), 2),
            "records_count": r.get("records_count") or 0,
            "oldest_at": r.get("oldest_at"),
            "latest_at": r.get("latest_at"),
        })
    return {"users": out, "total": len(out)}


@app.post("/api/admin/maxx-sync-user/{user_id}")
async def admin_maxx_sync_user(request: Request, user_id: str, user: dict = Depends(require_super_admin())):
    """Envia ao Maxx todos os points_log pendentes de um unico usuario.
    Antes de enviar, atualiza user_external_id/user_name/user_email nos logs
    com os dados atuais do user (uteis para users vinculados depois via CPF)."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if not target.get("external_id"):
        raise HTTPException(status_code=400, detail="Usuario sem external_id. Vincule primeiro (sync Maxx ou edicao manual).")

    # Atualiza os points_log com os dados mais recentes do user antes de enviar
    await db.points_log.update_many(
        {"user_id": user_id, "sent_to_maxx": {"$ne": True}},
        {"$set": {
            "user_external_id": target.get("external_id"),
            "user_name": target.get("name"),
            "user_email": target.get("email"),
        }},
    )

    pending = await db.points_log.find(
        {"user_id": user_id,
         "$or": [{"sent_to_maxx": {"$ne": True}}, {"sent_to_maxx": {"$exists": False}}],
         "applied_externally": {"$ne": True}},
        {"_id": 0},
    ).to_list(10000)
    if not pending:
        return {"success": True, "sent_count": 0, "skipped": True, "reason": "sem pontos pendentes"}
    return await maxx_service.send_points(db, pending, kind="manual_by_user")


class MaxxResendPayload(BaseModel):
    log_ids: List[str]


@app.post("/api/admin/users/{user_id}/points/resend-maxx")
async def admin_points_resend_maxx(request: Request, user_id: str, payload: MaxxResendPayload, user: dict = Depends(require_super_admin())):
    """Iter 64: reenvia para a Maxx APENAS os points_log selecionados (log_ids).
    Usado quando o usuario nao tinha external_id no momento da compra e agora
    tem — o admin escolhe na tabela quais pontos quer sincronizar.

    Antes de enviar, atualiza os logs com o `external_id` atual do user.
    """
    db = request.app.db
    if not payload.log_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos um lançamento.")
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if not target.get("external_id"):
        raise HTTPException(status_code=400, detail="Usuario sem external_id. Vincule primeiro (sync Maxx ou edicao manual).")

    # Atualiza os points_log alvo com dados atuais do user
    await db.points_log.update_many(
        {"user_id": user_id, "log_id": {"$in": payload.log_ids}},
        {"$set": {
            "user_external_id": target.get("external_id"),
            "user_name": target.get("name"),
            "user_email": target.get("email"),
        }},
    )
    points = await db.points_log.find(
        {"user_id": user_id, "log_id": {"$in": payload.log_ids}},
        {"_id": 0},
    ).to_list(10000)
    if not points:
        return {"success": False, "error": "Nenhum ponto encontrado com esses log_ids"}
    # Iter 64.1: NAO abortamos se ja foram enviados — admin pode querer reenviar
    # (caso comum: envio "aparentemente sucesso" na Maxx pra user sem external_id,
    # que na verdade nao efetivou nada la).
    resp = await maxx_service.send_points(db, points, kind="manual_resend")
    resp["requested_count"] = len(payload.log_ids)
    return resp


@app.get("/api/users/me/points")
async def my_points_history(request: Request, user: dict = Depends(get_current_user)):
    """Historico de pontos do usuario logado, com totais e status (pendente vs enviado).
    NAO menciona o nome 'Maxx' - expoe apenas 'Pendente' / 'Enviado ao programa'."""
    db = request.app.db
    uid = user["user_id"]
    logs = await db.points_log.find({"user_id": uid}, {
        "_id": 0,
        "log_id": 1, "registered_at": 1, "order_id": 1,
        "product_name": 1, "quantity": 1, "points_unit": 1, "points_total": 1,
        "sent_to_maxx": 1, "sent_to_maxx_at": 1,
        "applied_externally": 1, "applied_at": 1,
    }).sort("registered_at", -1).to_list(1000)

    sent_total = 0.0
    pending_total = 0.0
    for l in logs:
        is_sent = bool(l.get("sent_to_maxx") or l.get("applied_externally"))
        l["status"] = "sent" if is_sent else "pending"
        l["status_label"] = "Enviado ao programa" if is_sent else "Pendente"
        # Data efetiva de envio (qualquer que seja a fonte do 'applied')
        l["effective_sent_at"] = l.get("sent_to_maxx_at") or l.get("applied_at")
        pts = float(l.get("points_total") or 0)
        if is_sent:
            sent_total += pts
        else:
            pending_total += pts
        # Remove flags tecnicas do retorno publico
        l.pop("sent_to_maxx", None)
        l.pop("applied_externally", None)

    return {
        "total_points": round(sent_total + pending_total, 2),
        "sent_total": round(sent_total, 2),
        "pending_total": round(pending_total, 2),
        "records_count": len(logs),
        "logs": logs,
    }



@app.get("/api/admin/maxx-logs")
async def admin_maxx_logs(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_super_admin())):
    db = request.app.db
    total = await db.maxx_logs.count_documents({})
    logs = await db.maxx_logs.find({}, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"logs": logs, "total": total, "page": page}


# ==================== SITE SETTINGS (APARENCIA DA LOJA) ====================

DEFAULT_SITE_SETTINGS = {
    "store_name": "OxxPharma",
    "tagline": "Sua farmácia online de confiança",
    "logo_url": "",
    "logo_dark_url": "",
    "favicon_url": "",
    "share_image_url": "",
    "share_title": "OxxPharma — Farmácia Magistral",
    "share_description": "Produtos com alta tecnologia e inovação em saúde personalizada. Conheça nossa linha e benefícios exclusivos.",
    "brand_primary_color": "#E8731A",
    "brand_secondary_color": "#1F2937",
    "hero_title": "Saúde e bem-estar em sua casa",
    "hero_subtitle": "Os melhores produtos farmacêuticos com entrega rápida.",
    "hero_image_url": "",
    "hero_cta_label": "Comprar agora",
    "hero_cta_link": "/produtos",
    "hero_overlay_opacity": 0.4,
    "social_instagram": "",
    "social_facebook": "",
    "social_youtube": "",
    "social_whatsapp": "",
    "footer_about": "Cuidando da sua saúde com qualidade desde 2026.",
    "footer_contact_email": "contato@oxxpharma.com",
    "footer_contact_phone": "(11) 9 9999-9999",
    "footer_address": "Av Paulista, 1000 - São Paulo/SP",
    "footer_pages": [
        {"label": "Sobre nós", "slug": "sobre"},
        {"label": "Política de Privacidade", "slug": "politica-de-privacidade"},
        {"label": "Termos de Uso", "slug": "termos"},
    ],
    # ============ Menu de navegação superior (Topbar customizável) ============
    "header_nav_items": [
        {"label": "Protocolo Dr.Bactéria", "url": "/p/protocolo-dr-bacteria"},
        {"label": "Óleos Ozonizados", "url": "/categoria/oleos-ozonizados"},
        {"label": "Quem Somos", "url": "/p/sobre"},
        {"label": "Blog", "url": "/p/blog"},
        {"label": "Contato", "url": "/p/contato"},
    ],
    "announcement_bar_enabled": False,
    "announcement_bar_text": "",
    "announcement_bar_link": "",
    "announcement_bar_bg_color": "#E8731A",
    "trust_bar_enabled": True,
    "trust_items": [
        {"icon": "Truck", "title": "Entrega rápida", "desc": "Receba em todo Brasil"},
        {"icon": "ShieldCheck", "title": "Compra segura", "desc": "Dados 100% protegidos"},
        {"icon": "CreditCard", "title": "Parcele em até 6x", "desc": "Cartão, PIX ou boleto"},
    ],
    # ============ Programa de indicação editável ============
    "referral_program_name": "Cartão de Benefícios",
    "referral_menu_label": "Indique e ganhe benefícios",
    "referral_box_badge": "NOVO PROGRAMA",
    "referral_box_title": "",  # vazio = usa "Cartão de Benefícios {store_name}"
    "referral_box_description": "Indique amigos e receba suas comissões direto no <b>seu cartão</b>. Adira agora ao programa, gere seu link personalizado e comece a ganhar em cada compra indicada.",
    "referral_box_cta_label": "Aderir ao programa de indicação",
    "referral_box_features": [
        {"icon": "Gift", "title": "Cartão de Benefícios", "desc": "Receba suas comissões em um cartão de benefícios exclusivo."},
        {"icon": "Rocket", "title": "Link exclusivo", "desc": "Compartilhe seu código nas redes sociais."},
        {"icon": "Clock", "title": "Envio diário", "desc": "Todo dia às 23:59 (horário de Brasília) seu saldo é enviado pro cartão."},
    ],
    "referral_box_image_url": "",
    "referral_box_image_width": "320px",
    "referral_box_image_rotation": "-8",
    "referral_box_image_translate_x": "12",
    "referral_box_image_translate_y": "-50",
    "referral_box_image_float": True,
    # ============ Frete grátis ============
    # Iter 42g: NOVO modelo - lista de regras OR. Cada regra eh dict:
    #   { name, account_types: [...], categories: [...], min_subtotal: float }
    # Match em qualquer regra libera frete (OR). Dentro da regra os criterios sao AND.
    "free_shipping_enabled": True,
    "free_shipping_rules": [],
    "free_shipping_label": "Frete grátis",
    # ============ Promoção de Frete Fixo (por valor máximo e período) ============
    "flat_shipping_enabled": False,
    "flat_shipping_price": 15.0,
    "flat_shipping_min_subtotal": 0.0,
    "flat_shipping_max_subtotal": 199.0,  # 0 = sem limite máximo
    "flat_shipping_start_date": "",       # YYYY-MM-DD
    "flat_shipping_end_date": "",         # YYYY-MM-DD
    "flat_shipping_label": "Frete fixo promocional",
    # ============ Prazo de preparação e despacho do pedido ============
    "order_preparation_days": 2,
    "order_preparation_business_days": True,
    # === Schema LEGADO (mantido para retrocompat) ===
    # mode: 'off' | 'all' | 'above' | 'audiences'
    "free_shipping_mode": "off",
    "free_shipping_min_subtotal": 199.0,
    # tokens aceitos: 'customer' | 'network_1' | 'network_2' | 'cat:{category_id}'
    "free_shipping_audiences": [],
    # ============ Provider de envio ============
    # 'correios' (CWS API - padrao atual) | 'melhorenvio' (multi-transportadora OAuth2)
    "shipping_provider": "correios",
    "shipping_fallback_to_correios": False,
    # ============ Exibição de pontos por produto na loja ============
    # mode: 'none' (ninguém) | 'all' (todos incluindo visitantes) | 'selected'
    # quando 'selected', usa points_visibility_audiences:
    #   tokens aceitos: 'customer', 'network_1', 'network_2', 'cat:{category_id}'
    "points_visibility_mode": "none",
    "points_visibility_audiences": [],
    "points_visibility_label": "pontos",
    # ============ Exibição de Parcelamento nos Cards e Página do Produto ============
    "installments_display_enabled": True,
    "installments_max_count": 6,
    "installments_interest_free": True,
    "installments_min_value": 0.0,
    "installments_cash_label": "à vista",
    "logo_sizes": {
        "store_header":         {"height": 40, "max_width": 180},
        "store_header_mobile":  {"height": 32, "max_width": 140},
        "store_footer":         {"height": 36, "max_width": 160},
        "admin_sidebar": {"height": 36, "max_width": 160},
        "admin_topbar":  {"height": 28, "max_width": 140},
        "auth_pages":    {"height": 48, "max_width": 200},
        "invoice":       {"height": 56, "max_width": 220},
        "email_header":  {"height": 48, "max_width": 200},
        "email_footer":  {"height": 32, "max_width": 140},
    },
    # ============ Busca Inteligente & Sinônimos (Estilo SmartHint) ============
    "search_synonyms": {},
    # ============ Analytics & Pixels (GA4 / GTM / Meta Pixel) ============
    "analytics_enabled": False,
    "ga4_measurement_id": "",
    "gtm_container_id": "",
    "meta_pixel_id": "",
}


async def _get_site_settings(db, tenant_id: Optional[str] = None) -> dict:
    """Iter 44: site_settings agora eh por tenant. Doc primario: {_id: "site:<tid>"}.
    Fallback: doc legado {_id: "site"} (interpretado como settings do tenant primario).
    Tenants secundarios que ainda nao tem doc proprio recebem os DEFAULTS (nao
    herdam de oxxpharma, evitando logos iguais entre marcas).
    """
    tid = (tenant_id or tenant_service.DEFAULT_TENANT).lower()
    doc_id = f"site:{tid}"
    s = await db.settings.find_one({"_id": doc_id})
    if not s and tid == tenant_service.DEFAULT_TENANT:
        # Migracao lazy: legado {_id: "site"} -> {_id: "site:oxxpharma"}
        s = await db.settings.find_one({"_id": "site"}) or {}
    out = {**DEFAULT_SITE_SETTINGS}
    for k, v in (s or {}).items():
        if k != "_id":
            out[k] = v
    out["tenant_id"] = tid
    # Normaliza header_nav_items se contiver /produtos?categoria=...
    if "header_nav_items" in out and isinstance(out["header_nav_items"], list):
        out["header_nav_items"] = [
            {
                **it,
                "url": re.sub(r"^/produtos\?(?:categoria|category)=", "/categoria/", it.get("url", ""))
            } if isinstance(it, dict) and ("/produtos?categoria=" in it.get("url", "") or "/produtos?category=" in it.get("url", "")) else it
            for it in out["header_nav_items"]
        ]
    return out


@app.get("/api/site-settings")
async def public_site_settings(request: Request):
    tid = tenant_service.get_tenant(request)
    out = await _get_site_settings(request.app.db, tid)
    # Iter 47: expor configuracao da Retirada no Local pro frontend (carrinho/checkout)
    cfg = await correios_service.get_config(request.app.db)
    out["pickup"] = {
        "enabled": bool(cfg.get("pickup_enabled") and cfg.get("shipping_enable_pickup", True)),
        "address": cfg.get("pickup_address") or "",
        "phone": cfg.get("pickup_phone") or "",
        "hours": cfg.get("pickup_hours") or "",
        "instructions": cfg.get("pickup_instructions") or "",
        "restrict_by_cep": bool(cfg.get("pickup_restrict_by_cep", True)),
        "allowed_cep_ranges": cfg.get("pickup_allowed_cep_ranges") or "87000-000 a 87199-999",
        "origin_cep": cfg.get("shipping_origin_cep") or cfg.get("correios_origin_cep") or "87033-370",
    }
    # Iter 61: expoe config publica do WhatsApp de vendas
    try:
        gs = await get_settings(request.app.db)
        out["whatsapp"] = {
            "enabled": bool(gs.get("whatsapp_enabled")),
            "number": gs.get("whatsapp_number") or "",
            "message_template": gs.get("whatsapp_message_template") or "",
        }
    except Exception:
        out["whatsapp"] = {"enabled": False, "number": "", "message_template": ""}
    return out


@app.get("/api/site-settings/logo")
@app.get("/api/site-settings/logo.png")
async def public_site_logo(request: Request):
    """Retorna os bytes da logo configurada no site-settings como imagem binária (PNG/JPEG)
    para exibição pública em e-mails e páginas externas."""
    import base64
    db = request.app.db
    tid = tenant_service.get_tenant(request)
    s = await _get_site_settings(db, tid)
    logo_data = (s.get("logo_url") or "").strip()

    if logo_data.startswith("data:image/"):
        try:
            header, b64 = logo_data.split(",", 1)
            media_type = "image/png"
            if ";" in header and ":" in header:
                media_type = header.split(":")[1].split(";")[0]
            img_bytes = base64.b64decode(b64)
            return Response(
                content=img_bytes,
                media_type=media_type,
                headers={"Cache-Control": "public, max-age=86400, stale-while-revalidate=604800"}
            )
        except Exception as e:
            logger.warning(f"Erro ao decodificar logo base64: {e}")

    if logo_data.startswith(("http://", "https://")):
        return RedirectResponse(url=logo_data, status_code=302)

    curr_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(curr_dir)
    for fallback_path in [
        os.path.join(curr_dir, "uploads", "branding", "logo.png"),
        os.path.join(parent_dir, "frontend", "public", "logo.png"),
        os.path.join(parent_dir, "frontend", "build", "logo.png"),
        "/var/www/oxxpharma/frontend/build/logo.png"
    ]:
        if os.path.isfile(fallback_path):
            with open(fallback_path, "rb") as f:
                return Response(
                    content=f.read(),
                    media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"}
                )

    raise HTTPException(status_code=404, detail="Logo não configurada")


@app.get("/api/site-settings/logo-dark")
@app.get("/api/site-settings/logo-dark.png")
async def public_site_logo_dark(request: Request):
    """Retorna os bytes da logo versão escura configurada no site-settings."""
    import base64
    db = request.app.db
    tid = tenant_service.get_tenant(request)
    s = await _get_site_settings(db, tid)
    logo_data = (s.get("logo_dark_url") or s.get("logo_url") or "").strip()

    if logo_data.startswith("data:image/"):
        try:
            header, b64 = logo_data.split(",", 1)
            media_type = "image/png"
            if ";" in header and ":" in header:
                media_type = header.split(":")[1].split(";")[0]
            img_bytes = base64.b64decode(b64)
            return Response(
                content=img_bytes,
                media_type=media_type,
                headers={"Cache-Control": "public, max-age=86400, stale-while-revalidate=604800"}
            )
        except Exception as e:
            logger.warning(f"Erro ao decodificar logo_dark base64: {e}")

    if logo_data.startswith(("http://", "https://")):
        return RedirectResponse(url=logo_data, status_code=302)

    raise HTTPException(status_code=404, detail="Logo escura não configurada")


@app.get("/api/site-settings/share-image")
@app.get("/api/site-settings/share-image.png")
@app.get("/api/site-settings/share-image.jpg")
async def public_site_share_image(request: Request):
    """Retorna os bytes da imagem de compartilhamento para WhatsApp e redes sociais.
    Garante formato binário compatível (PNG/JPEG) para crawlers da Meta, WhatsApp, Telegram, Twitter."""
    import base64
    import io
    from PIL import Image

    db = request.app.db
    tid = tenant_service.get_tenant(request)
    s = await _get_site_settings(db, tid)
    img_data = (s.get("share_image_url") or "").strip()

    if img_data.startswith("data:image/"):
        try:
            header, b64 = img_data.split(",", 1)
            raw_bytes = base64.b64decode(b64)
            try:
                im = Image.open(io.BytesIO(raw_bytes))
                buf = io.BytesIO()
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    im.save(buf, format="PNG", optimize=True)
                    media_type = "image/png"
                else:
                    im.convert("RGB").save(buf, format="JPEG", quality=90, optimize=True)
                    media_type = "image/jpeg"
                return Response(
                    content=buf.getvalue(),
                    media_type=media_type,
                    headers={"Cache-Control": "public, max-age=3600, stale-while-revalidate=86400"}
                )
            except Exception:
                media_type = "image/png"
                if ";" in header and ":" in header:
                    media_type = header.split(":")[1].split(";")[0]
                return Response(
                    content=raw_bytes,
                    media_type=media_type,
                    headers={"Cache-Control": "public, max-age=3600, stale-while-revalidate=86400"}
                )
        except Exception as e:
            logger.warning(f"Erro ao decodificar share_image: {e}")

    if img_data.startswith(("http://", "https://")):
        return RedirectResponse(url=img_data, status_code=302)

    # Fallback para arquivos locais
    curr_dir = os.path.dirname(os.path.abspath(__file__))
    parent_dir = os.path.dirname(curr_dir)
    for fallback_path in [
        os.path.join(parent_dir, "frontend", "public", "share-image.png"),
        os.path.join(parent_dir, "frontend", "build", "share-image.png"),
        "/var/www/oxxpharma/frontend/build/share-image.png",
        os.path.join(curr_dir, "uploads", "branding", "share-image.png"),
        os.path.join(parent_dir, "frontend", "public", "logo.png"),
        os.path.join(parent_dir, "frontend", "build", "logo.png"),
    ]:
        if os.path.isfile(fallback_path):
            with open(fallback_path, "rb") as f:
                return Response(
                    content=f.read(),
                    media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"}
                )

    raise HTTPException(status_code=404, detail="Imagem de compartilhamento não configurada")


def _sync_share_meta_to_disk(body: dict):
    """Sincroniza a imagem de compartilhamento e meta tags diretamente no build estatico
    para que crawlers que nao executam JS (como WhatsApp) leiam imediatamente."""
    try:
        import base64
        import io
        from PIL import Image

        curr_dir = os.path.dirname(os.path.abspath(__file__))
        parent_dir = os.path.dirname(curr_dir)
        share_url = (body.get("share_image_url") or "").strip()
        share_title = (body.get("share_title") or body.get("store_name") or "OxxPharma").strip()
        share_desc = (body.get("share_description") or body.get("tagline") or "").strip()

        img_bytes = None
        if share_url.startswith("data:image/"):
            try:
                _, b64 = share_url.split(",", 1)
                raw = base64.b64decode(b64)
                im = Image.open(io.BytesIO(raw))
                buf = io.BytesIO()
                im.convert("RGB").save(buf, format="PNG", optimize=True)
                img_bytes = buf.getvalue()
            except Exception as e:
                logger.warning(f"Erro ao processar imagem para disco: {e}")

        # Salva share-image.png nos caminhos possiveis (incluindo api/site-settings para nginx static fallback)
        if img_bytes:
            paths = [
                os.path.join(parent_dir, "frontend", "public", "share-image.png"),
                os.path.join(parent_dir, "frontend", "build", "share-image.png"),
                "/var/www/oxxpharma/frontend/build/share-image.png",
                os.path.join(parent_dir, "frontend", "public", "api", "site-settings", "share-image.png"),
                os.path.join(parent_dir, "frontend", "build", "api", "site-settings", "share-image.png"),
                "/var/www/oxxpharma/frontend/build/api/site-settings/share-image.png",
            ]
            for p in paths:
                try:
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    with open(p, "wb") as f:
                        f.write(img_bytes)
                except Exception:
                    pass

        # Atualiza meta tags no frontend/build/index.html se existir
        for html_path in [
            os.path.join(parent_dir, "frontend", "build", "index.html"),
            "/var/www/oxxpharma/frontend/build/index.html"
        ]:
            if os.path.isfile(html_path):
                try:
                    with open(html_path, "r", encoding="utf-8") as f:
                        html = f.read()

                    # Garante que og:image aponte para rota sem extensao .png para evitar bloqueio por regex do nginx
                    html = re.sub(
                        r'<meta\s+property=["\']og:image["\']\s+content=["\'][^"\']*["\']\s*/?>',
                        '<meta property="og:image" content="https://oxxpharma.com.br/api/site-settings/share-image" />',
                        html,
                        flags=re.IGNORECASE
                    )
                    html = re.sub(
                        r'<meta\s+property=["\']og:image:secure_url["\']\s+content=["\'][^"\']*["\']\s*/?>',
                        '<meta property="og:image:secure_url" content="https://oxxpharma.com.br/api/site-settings/share-image" />',
                        html,
                        flags=re.IGNORECASE
                    )
                    html = re.sub(
                        r'<meta\s+name=["\']twitter:image["\']\s+content=["\'][^"\']*["\']\s*/?>',
                        '<meta name="twitter:image" content="https://oxxpharma.com.br/api/site-settings/share-image" />',
                        html,
                        flags=re.IGNORECASE
                    )

                    if share_title:
                        html = re.sub(
                            r'<meta\s+property=["\']og:title["\']\s+content=["\'][^"\']*["\']\s*/?>',
                            f'<meta property="og:title" content="{share_title}" />',
                            html,
                            flags=re.IGNORECASE
                        )
                        html = re.sub(
                            r'<meta\s+name=["\']twitter:title["\']\s+content=["\'][^"\']*["\']\s*/?>',
                            f'<meta name="twitter:title" content="{share_title}" />',
                            html,
                            flags=re.IGNORECASE
                        )

                    if share_desc:
                        html = re.sub(
                            r'<meta\s+property=["\']og:description["\']\s+content=["\'][^"\']*["\']\s*/?>',
                            f'<meta property="og:description" content="{share_desc}" />',
                            html,
                            flags=re.IGNORECASE
                        )
                        html = re.sub(
                            r'<meta\s+name=["\']twitter:description["\']\s+content=["\'][^"\']*["\']\s*/?>',
                            f'<meta name="twitter:description" content="{share_desc}" />',
                            html,
                            flags=re.IGNORECASE
                        )
                        html = re.sub(
                            r'<meta\s+name=["\']description["\']\s+content=["\'][^"\']*["\']\s*/?>',
                            f'<meta name="description" content="{share_desc}" />',
                            html,
                            flags=re.IGNORECASE
                        )

                    with open(html_path, "w", encoding="utf-8") as f:
                        f.write(html)
                except Exception as e:
                    logger.warning(f"Erro ao atualizar meta tags em {html_path}: {e}")
    except Exception as e:
        logger.warning(f"Erro em _sync_share_meta_to_disk: {e}")


@app.get("/api/admin/site-settings")
async def admin_get_site_settings(request: Request, user: dict = Depends(require_admin())):
    """Iter 44: GET admin retorna settings da marca selecionada (via X-Tenant ou ?tenant=).
    Se nao houver selecao explicita, retorna o tenant primario."""
    db = request.app.db
    sel = (request.query_params.get("tenant") or request.headers.get("x-tenant") or "").strip().lower()
    tid = sel if sel and sel != "all" else tenant_service.DEFAULT_TENANT
    return await _get_site_settings(db, tid)


@app.put("/api/admin/site-settings")
async def admin_site_settings(request: Request, user: dict = Depends(require_super_admin())):
    body = await request.json() or {}
    body.pop("tenant_id", None)
    body["updated_at"] = now_iso()
    if "header_nav_items" in body and isinstance(body["header_nav_items"], list):
        body["header_nav_items"] = [
            {
                **it,
                "url": re.sub(r"^/produtos\?(?:categoria|category)=", "/categoria/", it.get("url", ""))
            } if isinstance(it, dict) and ("/produtos?categoria=" in it.get("url", "") or "/produtos?category=" in it.get("url", "")) else it
            for it in body["header_nav_items"]
        ]
    db = request.app.db
    sel = (request.query_params.get("tenant") or request.headers.get("x-tenant") or "").strip().lower()
    tid = sel if sel and sel != "all" else tenant_service.DEFAULT_TENANT
    doc_id = f"site:{tid}"
    # Migracao lazy: se for o tenant primario e nao houver doc novo ainda, semeia
    # com o doc legado (para nao perder configs antigas).
    if tid == tenant_service.DEFAULT_TENANT:
        new_doc = await db.settings.find_one({"_id": doc_id})
        if not new_doc:
            legacy = await db.settings.find_one({"_id": "site"}) or {}
            legacy = {k: v for k, v in legacy.items() if k != "_id"}
            if legacy:
                await db.settings.update_one({"_id": doc_id}, {"$set": legacy}, upsert=True)
    await db.settings.update_one({"_id": doc_id}, {"$set": body}, upsert=True)
    _sync_share_meta_to_disk(body)
    return await _get_site_settings(db, tid)


@app.get("/api/admin/search-synonyms")
async def admin_get_search_synonyms(request: Request, user: dict = Depends(require_admin())):
    """Retorna sinônimos customizados do lojista e sinônimos padrão do sistema (Estilo SmartHint)."""
    db = request.app.db
    tid = tenant_service.get_tenant(request)
    stg = await _get_site_settings(db, tid)
    custom = stg.get("search_synonyms") or {}
    return {
        "custom_synonyms": custom,
        "default_synonyms": smart_search.DEFAULT_SEARCH_SYNONYMS
    }


@app.put("/api/admin/search-synonyms")
async def admin_update_search_synonyms(request: Request, user: dict = Depends(require_admin())):
    """Atualiza lista de sinônimos customizados do lojista (Estilo SmartHint)."""
    db = request.app.db
    body = await request.json() or {}
    custom = body.get("custom_synonyms")
    if custom is None or not isinstance(custom, dict):
        raise HTTPException(status_code=400, detail="Formato inválido de sinônimos (esperado dicionário)")

    # Limpa cache do vocabulário
    global _search_vocab_cache
    _search_vocab_cache = {"vocab": set(), "timestamp": 0}

    tid = tenant_service.get_tenant(request)
    doc_id = f"site:{tid}"
    await db.settings.update_one({"_id": doc_id}, {"$set": {"search_synonyms": custom, "updated_at": now_iso()}}, upsert=True)
    return {"message": "Sinônimos atualizados com sucesso", "custom_synonyms": custom}


@app.post("/api/admin/upload-image")
async def admin_upload_image(request: Request, user: dict = Depends(require_admin())):
    """Upload de imagem (base64) com otimização automática para WebP ou PNG de alta performance."""
    body = await request.json() or {}
    data_url = body.get("data") or ""
    if not data_url.startswith("data:"):
        raise HTTPException(status_code=400, detail="Formato invalido (use data URL)")

    max_w = int(body.get("max_width") or 1920)
    max_h = int(body.get("max_height") or 1200)
    quality = int(body.get("quality") or 82)
    output_format = (body.get("output_format") or "WEBP").upper()
    if output_format not in ("WEBP", "PNG", "JPEG"):
        output_format = "WEBP"

    try:
        optimized_url, stats = image_optimizer.optimize_image_data_url(
            data_url,
            max_width=max_w,
            max_height=max_h,
            quality=quality,
            output_format=output_format
        )
    except Exception as e:
        logger.warning(f"[upload-image] falha ao otimizar imagem: {e}")
        optimized_url, stats = data_url, {}

    db = request.app.db
    upload_id = "img_" + os.urandom(8).hex()
    await db.uploads.insert_one({
        "upload_id": upload_id,
        "data": optimized_url,
        "name": body.get("name") or upload_id,
        "uploaded_by": user["user_id"],
        "stats": stats,
        "created_at": now_iso(),
    })
    return {"upload_id": upload_id, "url": optimized_url, "stats": stats}


@app.post("/api/admin/optimize-page-images/{slug}")
async def admin_optimize_page_images(request: Request, slug: str, tenant: Optional[str] = None, user: dict = Depends(require_admin())):
    """Varre os blocos da página (ex: home) e converte todas as imagens base64 pesadas para WebP leve."""
    db = request.app.db
    tid = (tenant or request.headers.get("x-tenant") or tenant_service.DEFAULT_TENANT).strip().lower()
    doc = await db.page_layouts.find_one({"tenant_id": tid, "slug": slug})
    if not doc or not doc.get("blocks"):
        return {"ok": False, "message": "Nenhum bloco encontrado", "count": 0}

    blocks = doc["blocks"]
    optimized_count = 0
    total_before = 0
    total_after = 0

    def optimize_val(val: str, max_w: int = 1920) -> str:
        nonlocal optimized_count, total_before, total_after
        if isinstance(val, str) and val.startswith("data:image/") and "image/svg" not in val:
            b_len = len(val)
            opt, stats = image_optimizer.optimize_image_data_url(val, max_width=max_w, quality=82)
            a_len = len(opt)
            if a_len < b_len:
                optimized_count += 1
                total_before += b_len
                total_after += a_len
                return opt
        return val

    for b in blocks:
        props = b.get("props") or {}
        # Slides de carrossel
        if "slides" in props and isinstance(props["slides"], list):
            for s in props["slides"]:
                if s.get("image_url"):
                    s["image_url"] = optimize_val(s["image_url"], 1920)
                if s.get("image_url_mobile"):
                    s["image_url_mobile"] = optimize_val(s["image_url_mobile"], 1080)
        # Banners simples e imagens
        for k in ("image_url", "image_url_mobile", "bg_image", "image", "src", "banner_url"):
            if props.get(k):
                props[k] = optimize_val(props[k], 1920)
        # Colunas com imagem
        if "columns" in props and isinstance(props["columns"], list):
            for col in props["columns"]:
                if col.get("image_url"):
                    col["image_url"] = optimize_val(col["image_url"], 800)

    saved_pct = round((1 - total_after / total_before) * 100, 1) if total_before > 0 else 0
    await db.page_layouts.update_one(
        {"tenant_id": tid, "slug": slug},
        {"$set": {"blocks": blocks, "updated_at": now_iso()}}
    )

    return {
        "ok": True,
        "count": optimized_count,
        "before_kb": round(total_before / 1024, 1),
        "after_kb": round(total_after / 1024, 1),
        "saved_percent": saved_pct,
        "blocks": blocks,
    }


@app.post("/api/admin/optimize-product-images")
async def admin_optimize_product_images(request: Request, user: dict = Depends(require_admin())):
    """Varre o catálogo de produtos e converte fotos em base64 pesadas para WebP leve."""
    db = request.app.db
    tid = tenant_service.get_tenant(request)
    cursor = db.products.find({"tenant_id": tid})
    count = 0
    total_before = 0
    total_after = 0
    async for prod in cursor:
        imgs = prod.get("images") or []
        updated = False
        new_imgs = []
        for img in imgs:
            if isinstance(img, str) and img.startswith("data:image/") and "image/svg" not in img:
                b_len = len(img)
                opt, stats = image_optimizer.optimize_image_data_url(img, max_width=1200, max_height=1200, quality=84)
                a_len = len(opt)
                if a_len < b_len:
                    total_before += b_len
                    total_after += a_len
                    count += 1
                    updated = True
                    new_imgs.append(opt)
                else:
                    new_imgs.append(img)
            else:
                new_imgs.append(img)
        if updated:
            await db.products.update_one({"product_id": prod["product_id"]}, {"$set": {"images": new_imgs}})
    saved_pct = round((1 - total_after / total_before) * 100, 1) if total_before > 0 else 0
    return {
        "ok": True,
        "count": count,
        "before_kb": round(total_before / 1024, 1),
        "after_kb": round(total_after / 1024, 1),
        "saved_percent": saved_pct
    }


# ==================== CMS PAGES (Editor visual) ====================

@app.get("/api/admin/pages")
async def admin_list_pages(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    pages = await db.cms_pages.find({}, {"_id": 0, "html": 0, "css": 0, "components_json": 0}).sort("updated_at", -1).to_list(200)
    return {"pages": pages}


@app.post("/api/admin/pages")
async def admin_create_page(request: Request, user: dict = Depends(require_admin())):
    body = await request.json() or {}
    slug = (body.get("slug") or "").strip().lower().replace(" ", "-")
    title = body.get("title") or slug
    if not slug:
        raise HTTPException(status_code=400, detail="slug obrigatorio")
    db = request.app.db
    if await db.cms_pages.find_one({"slug": slug}):
        raise HTTPException(status_code=400, detail="slug ja existe")
    page_id = "page_" + os.urandom(6).hex()
    doc = {
        "page_id": page_id, "slug": slug, "title": title,
        "html": body.get("html") or "<div><h1>Nova Página</h1><p>Comece a editar...</p></div>",
        "css": body.get("css") or "",
        "components_json": body.get("components_json"),
        "published": bool(body.get("published", True)),
        "meta_description": body.get("meta_description") or "",
        "created_at": now_iso(), "updated_at": now_iso(),
        "created_by": user["user_id"],
    }
    await db.cms_pages.insert_one(doc)
    return await db.cms_pages.find_one({"page_id": page_id}, {"_id": 0})


@app.delete("/api/admin/pages/{page_id}")
async def admin_delete_page(request: Request, page_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    res = await db.cms_pages.delete_one({"page_id": page_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Pagina nao encontrada")
    return {"ok": True}


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": "OxxPharma"}

# ==================== ADMIN USERS - GESTAO COMPLETA ====================

@app.post("/api/admin/users")
async def admin_create_user(request: Request, user: dict = Depends(require_admin())):
    """Admin cria usuario manualmente sem senha. Usuario recebe email de primeiro acesso para definir a propria senha."""
    db = request.app.db
    body = await request.json() or {}

    email = (body.get("email") or "").strip().lower()
    name = (body.get("name") or "").strip()
    if not email:
        raise HTTPException(status_code=400, detail="Email obrigatorio")
    if not name:
        raise HTTPException(status_code=400, detail="Nome obrigatorio")
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email ja cadastrado")

    role = body.get("role") or "customer"
    profile_id = body.get("profile_id") or None
    
    # Se profile_id foi enviado, valida se é um perfil válido
    if profile_id:
        # Checa se é um system profile ou customizado
        is_system = profile_id in role_profiles.SYSTEM_PROFILES
        if is_system:
            # Se é system profile, usa como role
            role = profile_id
            profile_id = None  # Não duplica, system profiles já estão no role
        else:
            # Se é customizado, valida se existe
            custom_profile = await db.role_profiles.find_one({"profile_id": profile_id})
            if not custom_profile:
                raise HTTPException(status_code=400, detail="Perfil nao encontrado")
    
    # Resolve custom_profile para usar admin_access
    custom_profile_doc = None
    if profile_id:
        custom_profile_doc = await db.role_profiles.find_one({"profile_id": profile_id}, {"_id": 0})
    if role not in ("customer", "comercial", "financeiro", "estoque", "admin", "super_admin"):
        raise HTTPException(status_code=400, detail="Papel invalido")
    network_type = body.get("network_type") or NETWORK_CUSTOMER
    # Iter 68: multi-rede
    networks_in = body.get("networks")
    networks = _normalize_networks(networks_in, fallback=network_type)
    if network_type not in networks and network_type in _VALID_NETWORKS:
        networks = [network_type] + networks
    network_type = networks[0] if networks else NETWORK_CUSTOMER

    # Sponsor por codigo (opcional)
    sponsor_id = body.get("sponsor_id") or None
    sponsor_code_norm = None
    if body.get("sponsor_code"):
        sp_code = str(body["sponsor_code"]).strip().upper()
        sp = await db.users.find_one({"referral_code": sp_code})
        if sp:
            sponsor_id = sp["user_id"]
            sponsor_code_norm = sp.get("referral_code")

    # Senha temporaria nao-utilizavel (must_set_password=True força fluxo de primeiro acesso)
    placeholder_pw = uuid.uuid4().hex + uuid.uuid4().hex

    user_doc = {
        "user_id": gen_id("user_"),
        "email": email,
        "password_hash": hash_pw(placeholder_pw),
        "must_set_password": True,
        "name": name,
        "phone": (body.get("phone") or "").strip() or None,
        "cpf": (body.get("cpf") or "").strip() or None,
        "cpf_digits": _clean_cpf(body.get("cpf")),
        "external_id": (body.get("external_id") or "").strip() or None,
        "role": role,
        "profile_id": profile_id,
        "access_level": 0 if role in ("super_admin", "admin") else (1 if role in ("comercial", "financeiro", "estoque") else (1 if (custom_profile_doc and custom_profile_doc.get("admin_access")) else int(body.get("access_level") or 99))),
        "status": body.get("status") or "active",
        "addresses": body.get("addresses") or [],
        "pix_key": body.get("pix_key") or None,
        "pix_key_type": body.get("pix_key_type") or None,
        "referral_code": None,
        "referral_program_active": False,
        "referral_enrollment": None,
        "referral_enrolled_at": None,
        "sponsor_id": sponsor_id,
        "sponsor_code": sponsor_code_norm or (body.get("sponsor_code") or None),
        "network_type": network_type,
        "networks": networks,
        "network_sponsor_id": body.get("network_sponsor_id") or None,
        "category_ids": list(body.get("category_ids") or []),
        "created_at": now_iso(),
        "created_by_admin": user["user_id"],
    }
    await db.users.insert_one(user_doc)
    # Iter 48: aplica vouchers IGVD pendentes
    try:
        order_ids = await igvd_service.apply_pending_for_user(db, user_doc["user_id"], user_doc.get("email"), user_doc.get("cpf_digits") or user_doc.get("cpf"))
        for oid in order_ids:
            await _post_igvd_order_created(db, oid)
    except Exception as e:
        logger.warning(f"Falha aplicando voucher IGVD pendente no admin_create: {e}")

    # Dispara fluxo de primeiro acesso (token + email)
    token = uuid.uuid4().hex + uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    await db.password_reset_tokens.insert_one({
        "token": token,
        "user_id": user_doc["user_id"],
        "email": email,
        "expires_at": expires,
        "used": False,
        "type": "first_access",
        "created_at": now_iso(),
        "created_by_admin": user["user_id"],
    })
    app_url = get_app_url()
    reset_link = f"{app_url}/primeiro-acesso?token={token}"
    if body.get("send_first_access", True):
        asyncio.create_task(email_service.trigger(db, "first_access", email, {
            "user": user_doc, "reset_link": reset_link,
        }))

    fresh = await db.users.find_one({"user_id": user_doc["user_id"]}, {"_id": 0, "password_hash": 0})
    return {"user": fresh, "reset_link": reset_link}


@app.put("/api/admin/users/{user_id}")
async def admin_update_user(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Atualiza qualquer campo do usuario (exceto password e id)."""
    db = request.app.db
    body = await request.json() or {}
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    # Campos editaveis
    allowed = {
        "name", "email", "phone", "cpf", "status", "role", "access_level",
        "network_type", "networks", "network_sponsor_id", "sponsor_id", "sponsor_code",
        "external_id", "leader_external_id", "addresses", "pix_key", "pix_key_type",
        "referral_program_active", "must_set_password", "profile_id", "is_chat_agent",
    }
    update = {}
    for k, v in body.items():
        if k in allowed:
            update[k] = v

    # Iter 68: sincroniza networks[] <-> network_type
    if "networks" in update or "network_type" in update:
        primary_hint = update.get("network_type") or (target.get("network_type") if target else None)
        nets = _normalize_networks(update.get("networks") if "networks" in update else target.get("networks"),
                                   fallback=primary_hint)
        # Se enviou apenas network_type, garante que ele esteja na lista
        if "network_type" in update and update.get("network_type") in _VALID_NETWORKS:
            if update["network_type"] not in nets:
                nets = [update["network_type"]] + nets
        update["networks"] = nets
        # primary_network = primeiro da lista (usado como network_type legado)
        update["network_type"] = nets[0] if nets else NETWORK_CUSTOMER
    
    # Validação de profile_id se foi alterado
    if "profile_id" in update:
        profile_id = update["profile_id"]
        if profile_id:
            # Valida se é um perfil válido (customizado)
            is_system = profile_id in role_profiles.SYSTEM_PROFILES
            if is_system:
                # Se é system profile, converter para role
                if "role" not in update:
                    update["role"] = profile_id
                del update["profile_id"]  # Remove profile_id, vai usar role
            else:
                # Se é customizado, valida se existe e usa admin_access para definir access_level
                custom_profile = await db.role_profiles.find_one({"profile_id": profile_id})
                if not custom_profile:
                    raise HTTPException(status_code=400, detail="Perfil nao encontrado")
                # Define access_level baseado no admin_access do perfil
                if custom_profile.get("admin_access"):
                    update["access_level"] = 1
                else:
                    update["access_level"] = 99
    
    # Iter 38: somente super_admin pode promover alguem a admin/super_admin
    if "role" in update:
        new_role = update["role"]
        if new_role not in ("customer", "comercial", "financeiro", "admin", "super_admin", "propagandista", "company_admin", "estoque"):
            raise HTTPException(status_code=400, detail="Papel invalido")
        current_role = target.get("role") or "customer"
        editor_role = _role_of(user)
        is_super = editor_role == "super_admin"
        if new_role != current_role:
            if new_role in ("admin", "super_admin") and not is_super:
                raise HTTPException(status_code=403, detail="Apenas Super Admin pode promover a Admin/Super Admin")
            # Nao-super_admin tambem nao pode rebaixar um admin/super_admin
            if current_role in ("admin", "super_admin") and not is_super:
                raise HTTPException(status_code=403, detail="Apenas Super Admin pode alterar o papel de um Admin")
        # Sincroniza access_level com o papel (backoffice=0/1, cliente=99)
        if new_role in ("super_admin", "admin"):
            update["access_level"] = 0
        elif new_role in ("comercial", "financeiro", "estoque"):
            update["access_level"] = 1
        else:
            update["access_level"] = 99

        # Sincroniza status de propagandista
        if new_role == "propagandista":
            update["is_propagandista"] = True
            current_nets = update.get("networks") or target.get("networks") or []
            if "network_2" not in current_nets:
                update["networks"] = list(current_nets) + ["network_2"]
        elif target.get("role") == "propagandista" and new_role != "propagandista":
            update["is_propagandista"] = False
        elif new_role == "company_admin":
            update["is_propagandista"] = False
    # Validar email unico
    if "email" in update and update["email"]:
        update["email"] = update["email"].lower()
        existing = await db.users.find_one({"email": update["email"], "user_id": {"$ne": user_id}})
        if existing:
            raise HTTPException(status_code=400, detail="Email ja em uso")
    # Sponsor code -> sponsor_id
    if "sponsor_code" in update and update["sponsor_code"]:
        sp = await db.users.find_one({"referral_code": update["sponsor_code"].strip().upper()})
        if sp:
            update["sponsor_id"] = sp["user_id"]
            update["sponsor_code"] = sp.get("referral_code")
    # Se o leader_external_id mudou e network_sponsor_id nao foi enviado explicitamente,
    # tentar resolver automaticamente para o user_id correspondente.
    if "leader_external_id" in update and "network_sponsor_id" not in update:
        leader_ext = (update.get("leader_external_id") or "").strip() if isinstance(update.get("leader_external_id"), str) else update.get("leader_external_id")
        update["leader_external_id"] = leader_ext or None
        if leader_ext:
            leader_doc = await db.users.find_one({"external_id": leader_ext}, {"_id": 0, "user_id": 1})
            update["network_sponsor_id"] = leader_doc["user_id"] if leader_doc else None
        else:
            update["network_sponsor_id"] = None
    # Se o CPF foi alterado, recalcula cpf_digits para manter o indice de match correto
    if "cpf" in update:
        update["cpf_digits"] = _clean_cpf(update.get("cpf"))
    update["updated_at"] = now_iso()
    await db.users.update_one({"user_id": user_id}, {"$set": update})
    fresh = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    return fresh


@app.post("/api/admin/users/{user_id}/set-role")
async def admin_set_user_role(request: Request, user_id: str, payload: dict, user: dict = Depends(require_super_admin())):
    """Define/altera a role administrativa de um usuario.
    Apenas super_admin pode usar. Roles permitidas: customer, comercial, financeiro, admin, super_admin.
    """
    db = request.app.db
    new_role = (payload.get("role") or "").strip()
    if new_role not in ("customer", "comercial", "financeiro", "admin", "super_admin", "company_admin", "propagandista"):
        raise HTTPException(status_code=400, detail="Role invalida")
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    # Protecao: nao permite super_admin rebaixar a si mesmo (evita ficar sem super_admin)
    if target.get("user_id") == user["user_id"] and new_role != "super_admin":
        raise HTTPException(status_code=400, detail="Voce nao pode rebaixar a propria conta")
    update = {"role": new_role, "updated_at": now_iso()}
    # Alinha access_level pra compat com codigo legado
    if new_role in ("super_admin", "admin"):
        update["access_level"] = 1
    elif new_role in ("comercial", "financeiro"):
        update["access_level"] = 2
    else:
        update["access_level"] = 10
    await db.users.update_one({"user_id": user_id}, {"$set": update})
    return {"ok": True, "user_id": user_id, "role": new_role}


# ==================== IMPERSONATION (#6) ====================
#
# Fluxo: super_admin/admin/comercial lista usuarios, clica em "Entrar como"
# -> gera token especial com flag impersonated=True + impersonated_by=<admin_id>
# -> frontend guarda o token original em sessionStorage.impersonation_return_token
# -> quando termina, chama /api/auth/impersonate/stop -> retorna o token original

IMPERSONATE_ALLOWED_ROLES = {"super_admin", "admin", "comercial"}


@app.post("/api/admin/users/{user_id}/impersonate")
async def admin_impersonate_user(request: Request, user_id: str, user: dict = Depends(get_current_user)):
    """Gera token JWT para acessar a conta do usuario-alvo.
    Apenas super_admin, admin e comercial podem usar."""
    r = _role_of(user)
    if r not in IMPERSONATE_ALLOWED_ROLES:
        raise HTTPException(status_code=403, detail="Seu papel nao permite entrar em outras contas")
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if target.get("status") in ("cancelled", "deleted"):
        raise HTTPException(status_code=400, detail="Conta alvo desativada")
    # Protecao: nao se pode impersonar outro admin/super_admin (so customers)
    target_role = target.get("role") or "customer"
    if target_role in ADMIN_ROLES and r != "super_admin":
        raise HTTPException(status_code=403, detail="Apenas super_admin pode impersonar outro membro da equipe")
    # Cria token especial
    payload = {
        "sub": target["user_id"],
        "email": target.get("email"),
        "role": target_role,
        "impersonated": True,
        "impersonator_user_id": user.get("user_id"),
        "impersonator_email": user.get("email"),
        "impersonator_role": r,
        "exp": datetime.now(timezone.utc) + timedelta(hours=8),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    # Audit log
    try:
        await db.impersonation_audit_log.insert_one({
            "event_id": gen_id("imp_"),
            "impersonator_user_id": user.get("user_id"),
            "impersonator_email": user.get("email"),
            "impersonator_role": r,
            "target_user_id": target["user_id"],
            "target_email": target.get("email"),
            "target_role": target_role,
            "action": "start",
            "created_at": now_iso(),
        })
    except Exception as e:
        logger.warning(f"impersonation audit insert failed: {e}")
    target.pop("password_hash", None)
    return {
        "token": token,
        "user": target,
        "impersonator": {"user_id": user.get("user_id"), "email": user.get("email"), "role": r},
    }


@app.post("/api/auth/impersonate/stop")
async def stop_impersonation(request: Request, user: dict = Depends(get_current_user)):
    """Endpoint para registrar o fim da impersonation (o frontend retoma o token original).
    O token impersonado so vive no cliente; aqui so logamos o fim."""
    db = request.app.db
    payload = getattr(request.state, "jwt_payload", None)
    try:
        # Recupera do header pra saber se era impersonado
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            tok = auth.split(" ", 1)[1]
            data = jwt.decode(tok, JWT_SECRET, algorithms=["HS256"])
            if data.get("impersonated"):
                await db.impersonation_audit_log.insert_one({
                    "event_id": gen_id("imp_"),
                    "impersonator_user_id": data.get("impersonator_user_id"),
                    "impersonator_email": data.get("impersonator_email"),
                    "target_user_id": data.get("sub"),
                    "target_email": data.get("email"),
                    "action": "stop",
                    "created_at": now_iso(),
                })
    except Exception as e:
        logger.warning(f"stop impersonation log failed: {e}")
    return {"ok": True}


@app.get("/api/admin/impersonation-audit-log")
async def admin_impersonation_audit_log(request: Request, limit: int = 100, user: dict = Depends(require_role("financeiro"))):
    """Historico de impersonations (para auditoria)."""
    db = request.app.db
    rows = await db.impersonation_audit_log.find({}, {"_id": 0}).sort("created_at", -1).limit(int(limit)).to_list(int(limit))
    return {"items": rows, "total": len(rows)}


@app.get("/api/users/me/voucher")
async def me_voucher(request: Request, user: dict = Depends(get_current_user)):
    """Saldo + historico de voucher do usuario logado."""
    db = request.app.db
    u = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "voucher_balance": 1, "voucher_history": 1})
    return {
        "balance": round(u.get("voucher_balance") or 0, 2) if u else 0,
        "history": (u.get("voucher_history") or [])[-50:] if u else [],
    }


@app.post("/api/admin/users/{user_id}/voucher-adjust")
async def admin_voucher_adjust(request: Request, user_id: str, payload: dict, user: dict = Depends(require_admin())):
    """Admin/Comercial/Financeiro ajusta o saldo de voucher (credit ou debit).
    Body: {"delta": float, "note": str}
    """
    if _role_of(user) not in ("super_admin", "admin", "financeiro", "comercial"):
        raise HTTPException(status_code=403, detail="Acesso negado")
    db = request.app.db
    try:
        delta = float(payload.get("delta") or 0)
    except Exception:
        raise HTTPException(status_code=400, detail="delta invalido")
    if delta == 0:
        raise HTTPException(status_code=400, detail="delta nao pode ser zero")
    note = (payload.get("note") or "").strip()
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    new_balance = round((target.get("voucher_balance") or 0) + delta, 2)
    if new_balance < 0:
        raise HTTPException(status_code=400, detail=f"Saldo ficaria negativo (R$ {new_balance:.2f})")
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"voucher_balance": new_balance},
         "$push": {"voucher_history": {
             "delta": delta,
             "source": "admin_adjust",
             "note": note,
             "performed_by": user.get("email"),
             "received_at": now_iso(),
         }}},
    )
    return {"ok": True, "balance": new_balance, "delta": delta}


@app.get("/api/admin/users/{user_id}/voucher")
async def admin_user_voucher(request: Request, user_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "voucher_balance": 1, "voucher_history": 1, "name": 1, "email": 1})
    if not u:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    return {
        "balance": round(u.get("voucher_balance") or 0, 2),
        "history": u.get("voucher_history") or [],
        "name": u.get("name"),
        "email": u.get("email"),
    }


# ==================== AJUSTE DE CASHBACK (super_admin) ====================

@app.get("/api/admin/users/{user_id}/cashback")
async def admin_user_cashback(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Saldo e historico de cashback do usuario (deriva de db.commissions)."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "name": 1, "email": 1})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    pipe = [
        {"$match": {"user_id": user_id}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}, "total": {"$sum": "$amount"}}},
    ]
    by_status = await db.commissions.aggregate(pipe).to_list(20)
    bs = {s["_id"]: s for s in by_status}
    paid = round((bs.get("paid") or {}).get("total") or 0, 2)
    paid_out = round((bs.get("paid_out") or {}).get("total") or 0, 2)
    pending = round((bs.get("pending") or {}).get("total") or 0, 2)
    pending_enroll = round((bs.get("pending_enrollment") or {}).get("total") or 0, 2)
    history = await db.commissions.find(
        {"user_id": user_id},
        {"_id": 0, "commission_id": 1, "order_id": 1, "type": 1, "generation": 1,
         "amount": 1, "status": 1, "created_at": 1, "paid_at": 1, "paid_out_at": 1,
         "note": 1, "approved_by_email": 1, "performed_by_email": 1, "customer_name": 1},
    ).sort("created_at", -1).limit(100).to_list(100)
    return {
        "name": target.get("name"),
        "email": target.get("email"),
        "balance_available": paid,            # saldo disponivel para saque
        "balance_paid_out": paid_out,
        "balance_pending": pending,
        "balance_pending_enrollment": pending_enroll,
        "history": history,
    }


@app.post("/api/admin/users/{user_id}/cashback-adjust")
async def admin_cashback_adjust(request: Request, user_id: str, payload: dict, user: dict = Depends(require_super_admin())):
    """Adiciona ou debita cashback de um usuario manualmente.

    Body: {"delta": float, "note": str (obrigatorio para auditoria)}

    Cria um documento em db.commissions com:
      - type='admin_adjustment'
      - status='paid' (entra direto no saldo disponivel)
      - amount=delta (pode ser negativo para debitar)

    Para debito, valida que o saldo disponivel (paid) cobre o valor.
    """
    db = request.app.db
    try:
        delta = float(payload.get("delta") or 0)
    except Exception:
        raise HTTPException(status_code=400, detail="delta invalido")
    if delta == 0:
        raise HTTPException(status_code=400, detail="delta nao pode ser zero")
    note = (payload.get("note") or "").strip()
    if not note:
        raise HTTPException(status_code=400, detail="Descricao e obrigatoria para auditoria")

    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")

    # Saldo atual disponivel (apenas paid)
    cur_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user_id, "status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ]).to_list(1)
    cur_balance = round((cur_agg[0]["total"] if cur_agg else 0), 2)

    if delta < 0 and cur_balance + delta < 0:
        raise HTTPException(status_code=400, detail=f"Saldo ficaria negativo (atual R${cur_balance:.2f})")

    now = now_iso()
    doc = {
        "commission_id": gen_id("com_"),
        "user_id": user_id,
        "customer_name": target.get("name"),
        "type": "admin_adjustment",
        "network_type": None,
        "generation": None,
        "amount": round(delta, 2),
        "rate": 0,
        "order_subtotal": 0,
        "order_id": f"adj_{gen_id('').replace('_','')[:12]}",  # placeholder unico (nao colide com indice)
        "status": "paid",
        "paid_at": now,
        "created_at": now,
        "note": note,
        "performed_by_user_id": user.get("user_id"),
        "performed_by_email": user.get("email"),
    }
    await db.commissions.insert_one(doc)

    new_balance = round(cur_balance + delta, 2)
    return {
        "ok": True,
        "delta": round(delta, 2),
        "previous_balance": cur_balance,
        "new_balance": new_balance,
        "commission_id": doc["commission_id"],
    }


@app.delete("/api/admin/users/{user_id}")
async def admin_delete_user(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Hard delete: remove user + commissions + carrinho. Pedidos sao mantidos por integridade fiscal."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if target.get("role") == "admin" and target.get("user_id") == user["user_id"]:
        raise HTTPException(status_code=400, detail="Voce nao pode deletar a propria conta")
    # Restaurar dependentes downstream (descendentes na rede)
    await db.users.update_many({"network_sponsor_id": user_id}, {"$set": {"network_sponsor_id": None}})
    await db.users.update_many({"sponsor_id": user_id}, {"$set": {"sponsor_id": None, "sponsor_code": None}})
    # Deletar dados
    await db.users.delete_one({"user_id": user_id})
    await db.carts.delete_many({"user_id": user_id})
    await db.commissions.delete_many({"user_id": user_id})
    return {"ok": True, "deleted_user_id": user_id}


@app.post("/api/admin/users/{user_id}/toggle-status")
async def admin_toggle_user_status(request: Request, user_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    new_status = "inactive" if target.get("status") == "active" else "active"
    await db.users.update_one({"user_id": user_id}, {"$set": {"status": new_status, "updated_at": now_iso()}})
    return {"ok": True, "status": new_status}


@app.post("/api/admin/users/{user_id}/send-password-reset")
async def admin_send_password_reset(request: Request, user_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    token = uuid.uuid4().hex + uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(minutes=60)).isoformat()
    await db.password_reset_tokens.insert_one({
        "token": token, "user_id": user_id, "email": target.get("email"),
        "expires_at": expires, "used": False, "type": "reset",
        "created_at": now_iso(), "created_by_admin": user["user_id"],
    })
    app_url = get_app_url()
    reset_link = f"{app_url}/redefinir-senha?token={token}"
    asyncio.create_task(email_service.trigger(db, "password_reset", target["email"], {"user": target, "reset_link": reset_link}))
    return {"ok": True, "reset_link": reset_link}


@app.post("/api/admin/users/{user_id}/send-first-access")
async def admin_send_first_access(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Marca user como must_set_password e envia email com link."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    token = uuid.uuid4().hex + uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    await db.password_reset_tokens.insert_one({
        "token": token, "user_id": user_id, "email": target.get("email"),
        "expires_at": expires, "used": False, "type": "first_access",
        "created_at": now_iso(), "created_by_admin": user["user_id"],
    })
    await db.users.update_one({"user_id": user_id}, {"$set": {"must_set_password": True}})
    app_url = get_app_url()
    reset_link = f"{app_url}/primeiro-acesso?token={token}"
    asyncio.create_task(email_service.trigger(db, "first_access", target["email"], {"user": target, "reset_link": reset_link}))
    return {"ok": True, "reset_link": reset_link}


# ==================== AUTH - PASSWORD RESET (PUBLIC) ====================

@app.post("/api/auth/password-reset/request")
async def password_reset_request(request: Request):
    """Usuario solicita reset por email. Sempre retorna sucesso para nao vazar quais emails existem."""
    body = await request.json() or {}
    email = (body.get("email") or "").lower().strip()
    if not email:
        raise HTTPException(status_code=400, detail="Email obrigatorio")
    db = request.app.db
    target = await db.users.find_one({"email": email}, {"_id": 0, "password_hash": 0})
    if target:
        token = uuid.uuid4().hex + uuid.uuid4().hex
        expires = (datetime.now(timezone.utc) + timedelta(minutes=60)).isoformat()
        await db.password_reset_tokens.insert_one({
            "token": token, "user_id": target["user_id"], "email": email,
            "expires_at": expires, "used": False, "type": "reset",
            "created_at": now_iso(),
        })
        app_url = get_app_url()
        reset_link = f"{app_url}/redefinir-senha?token={token}"
        asyncio.create_task(email_service.trigger(db, "password_reset", email, {"user": target, "reset_link": reset_link}))
    return {"ok": True}


@app.get("/api/auth/password-reset/validate")
async def password_reset_validate(request: Request, token: str):
    db = request.app.db
    t = await db.password_reset_tokens.find_one({"token": token, "used": False}, {"_id": 0})
    if not t:
        raise HTTPException(status_code=400, detail="Token invalido ou ja utilizado")
    if t.get("expires_at", "") < now_iso():
        raise HTTPException(status_code=400, detail="Token expirado")
    u = await db.users.find_one({"user_id": t["user_id"]}, {"_id": 0, "password_hash": 0})
    return {"ok": True, "email": t["email"], "name": u.get("name") if u else None, "type": t.get("type", "reset")}


@app.post("/api/auth/password-reset/confirm")
async def password_reset_confirm(request: Request):
    body = await request.json() or {}
    token = body.get("token")
    new_password = body.get("password")
    if not token or not new_password or len(new_password) < 6:
        raise HTTPException(status_code=400, detail="Token e senha (>=6) obrigatorios")
    db = request.app.db
    t = await db.password_reset_tokens.find_one({"token": token, "used": False})
    if not t:
        raise HTTPException(status_code=400, detail="Token invalido")
    if t.get("expires_at", "") < now_iso():
        raise HTTPException(status_code=400, detail="Token expirado")
    pw_hash = hash_pw(new_password)
    await db.users.update_one(
        {"user_id": t["user_id"]},
        {"$set": {"password_hash": pw_hash, "must_set_password": False, "password_changed_at": now_iso()}},
    )
    await db.password_reset_tokens.update_one({"token": token}, {"$set": {"used": True, "used_at": now_iso()}})
    return {"ok": True}


@app.post("/api/auth/first-access/request")
async def first_access_request(request: Request):
    """Usuario importado solicita link de primeiro acesso por email."""
    body = await request.json() or {}
    email = (body.get("email") or "").lower().strip()
    if not email:
        raise HTTPException(status_code=400, detail="Email obrigatorio")
    db = request.app.db
    target = await db.users.find_one({"email": email}, {"_id": 0, "password_hash": 0})
    if target:
        token = uuid.uuid4().hex + uuid.uuid4().hex
        expires = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        await db.password_reset_tokens.insert_one({
            "token": token, "user_id": target["user_id"], "email": email,
            "expires_at": expires, "used": False, "type": "first_access",
            "created_at": now_iso(),
        })
        app_url = get_app_url()
        reset_link = f"{app_url}/primeiro-acesso?token={token}"
        asyncio.create_task(email_service.trigger(db, "first_access", email, {"user": target, "reset_link": reset_link}))
    return {"ok": True}


# ==================== POINTS REPORT ====================

@app.get("/api/admin/points-report")
async def admin_points_report(request: Request, start: Optional[str] = None, end: Optional[str] = None,
                              user_id: Optional[str] = None, applied: Optional[bool] = None,
                              tenant: Optional[str] = None,
                              page: int = 1, limit: int = 100, user: dict = Depends(require_admin())):
    db = request.app.db
    q = {}
    if start:
        q.setdefault("registered_at", {})["$gte"] = start
    if end:
        q.setdefault("registered_at", {})["$lte"] = end
    if user_id:
        q["user_id"] = user_id
    if applied is not None:
        q["applied_externally"] = applied
    # Iter 43: filtro por tenant
    q.update(tenant_service.get_admin_tenant_filter(request, tenant))
    total = await db.points_log.count_documents(q)
    logs = await db.points_log.find(q, {"_id": 0}).sort("registered_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    summary = await db.points_log.aggregate([
        {"$match": q},
        {"$group": {"_id": None, "total_points": {"$sum": "$points_total"}, "count": {"$sum": 1}}}
    ]).to_list(1)
    return {
        "logs": logs,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit),
        "limit": limit,
        "summary": {
            "total_points": round((summary[0]["total_points"] if summary else 0), 2),
            "count": summary[0]["count"] if summary else 0,
        },
    }


@app.get("/api/admin/points-report/export.csv")
async def admin_points_report_csv(request: Request, start: Optional[str] = None, end: Optional[str] = None,
                                   user_id: Optional[str] = None, user: dict = Depends(require_admin())):
    from fastapi.responses import Response as FastAPIResponse
    import io, csv
    db = request.app.db
    q = {}
    if start:
        q.setdefault("registered_at", {})["$gte"] = start
    if end:
        q.setdefault("registered_at", {})["$lte"] = end
    if user_id:
        q["user_id"] = user_id
    logs = await db.points_log.find(q, {"_id": 0}).sort("registered_at", -1).to_list(100000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["data_hora", "user_id", "external_id", "nome", "email", "produto", "qtd", "pontos_unidade", "pontos_total", "pedido", "aplicado_externamente"])
    for l in logs:
        w.writerow([
            l.get("registered_at"), l.get("user_id"), l.get("user_external_id") or "",
            l.get("user_name"), l.get("user_email"), l.get("product_name"),
            l.get("quantity"), l.get("points_per_unit"), l.get("points_total"),
            l.get("order_id"), "Sim" if l.get("applied_externally") else "Nao",
        ])
    return FastAPIResponse(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="relatorio-pontos.csv"'},
    )


@app.post("/api/admin/points-report/mark-applied")
async def admin_points_mark_applied(request: Request, user: dict = Depends(require_admin())):
    """Marca um conjunto de pontos como aplicado externamente (admin clicou apos aplicar)."""
    body = await request.json() or {}
    log_ids = body.get("log_ids") or []
    if not log_ids:
        raise HTTPException(status_code=400, detail="log_ids obrigatorio")
    db = request.app.db
    res = await db.points_log.update_many(
        {"log_id": {"$in": log_ids}},
        {"$set": {"applied_externally": True, "applied_at": now_iso(), "applied_by": user["user_id"]}},
    )
    return {"ok": True, "modified": res.modified_count}


# ==================== PAYMENTS - ADMIN ====================

@app.get("/api/admin/payments-config")
async def admin_payments_config(request: Request, user: dict = Depends(require_admin())):
    return await payments_service.get_admin_config(request.app.db)


@app.put("/api/admin/payments-config")
async def admin_set_payments_config(request: Request, user: dict = Depends(require_admin())):
    body = await request.json() or {}
    try:
        cfg = await payments_service.update_credentials(request.app.db, body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return cfg


@app.get("/api/admin/payments/logs")
@app.get("/api/admin/payments-webhook-logs")
async def admin_payment_integration_logs(
    request: Request,
    page: int = 1,
    limit: int = 30,
    provider: Optional[str] = None,
    direction: Optional[str] = None,
    search: Optional[str] = None,
    success: Optional[str] = None,
    user: dict = Depends(require_admin()),
):
    """Retorna histórico completo de integrações de pagamento (requisições enviadas e webhooks recebidos)."""
    db = request.app.db
    query = {}
    if provider and provider != "all":
        query["provider"] = provider
    if direction and direction != "all":
        query["direction"] = direction
    if success in ("true", "false"):
        query["success"] = (success == "true")
    if search and search.strip():
        s = search.strip()
        query["$or"] = [
            {"order_id": {"$regex": s, "$options": "i"}},
            {"data_id": {"$regex": s, "$options": "i"}},
            {"action": {"$regex": s, "$options": "i"}},
            {"endpoint": {"$regex": s, "$options": "i"}},
            {"error_message": {"$regex": s, "$options": "i"}},
        ]

    # Contagem em payment_integration_logs
    total = await db.payment_integration_logs.count_documents(query)
    logs = []
    if total > 0:
        logs = await db.payment_integration_logs.find(query, {"_id": 0}).sort("created_at", -1).skip((page - 1) * limit).limit(limit).to_list(limit)
    else:
        # Fallback para legados de payment_webhook_logs
        legacy_query = {}
        if search and search.strip():
            s = search.strip()
            legacy_query["$or"] = [
                {"order_id": {"$regex": s, "$options": "i"}},
                {"data_id": {"$regex": s, "$options": "i"}},
                {"log_id": {"$regex": s, "$options": "i"}},
            ]
        total = await db.payment_webhook_logs.count_documents(legacy_query)
        legacy_logs = await db.payment_webhook_logs.find(legacy_query, {"_id": 0}).sort("received_at", -1).skip((page - 1) * limit).limit(limit).to_list(limit)
        for l in legacy_logs:
            logs.append({
                "log_id": l.get("log_id"),
                "created_at": l.get("received_at") or l.get("created_at"),
                "provider": l.get("provider") or ("mercadopago" if "mphook" in str(l.get("log_id")) else "ipag"),
                "direction": "incoming",
                "action": l.get("action") or l.get("event_type") or l.get("type") or "webhook",
                "order_id": l.get("order_id") or (l.get("payment_details") or {}).get("external_reference"),
                "data_id": l.get("data_id"),
                "environment": "production",
                "endpoint": "/api/payments/webhook",
                "method": "POST",
                "status_code": 200,
                "success": bool(l.get("valid_signature", True) and not l.get("error")),
                "request_payload": l.get("raw_body") or l.get("query"),
                "response_payload": {k: v for k, v in l.items() if k not in ("raw_body", "query", "_id")},
                "headers_received": l.get("headers"),
                "error_message": l.get("error"),
            })

    total_outgoing = await db.payment_integration_logs.count_documents({"direction": "outgoing"})
    total_incoming = await db.payment_integration_logs.count_documents({"direction": "incoming"})
    total_errors = await db.payment_integration_logs.count_documents({"success": False})
    total_all = await db.payment_integration_logs.count_documents({})

    return {
        "logs": logs,
        "total": total,
        "page": page,
        "pages": max(1, (total + limit - 1) // limit) if total > 0 else 1,
        "stats": {
            "total_all": total_all or total,
            "outgoing": total_outgoing,
            "incoming": total_incoming,
            "errors": total_errors,
        },
    }


@app.delete("/api/admin/payments/logs")
async def admin_clear_payment_logs(request: Request, user: dict = Depends(require_super_admin())):
    """Limpa histórico de logs de pagamento."""
    db = request.app.db
    r1 = await db.payment_integration_logs.delete_many({})
    r2 = await db.payment_webhook_logs.delete_many({})
    return {"status": "ok", "deleted": r1.deleted_count + r2.deleted_count}


# ==================== CARTAO DE BENEFICIOS / GIFT CARD ====================

def _is_valid_cpf(cpf: str) -> bool:
    """Valida CPF brasileiro (digitos verificadores)."""
    if not cpf:
        return False
    digits = "".join(c for c in str(cpf) if c.isdigit())
    if len(digits) != 11 or digits == digits[0] * 11:
        return False
    # 1o digito
    s = sum(int(digits[i]) * (10 - i) for i in range(9))
    d1 = (s * 10) % 11
    if d1 == 10:
        d1 = 0
    if d1 != int(digits[9]):
        return False
    # 2o digito
    s = sum(int(digits[i]) * (11 - i) for i in range(10))
    d2 = (s * 10) % 11
    if d2 == 10:
        d2 = 0
    return d2 == int(digits[10])


def _is_valid_birth_date(s: str) -> bool:
    """Aceita DD/MM/YYYY ou YYYY-MM-DD. Ano 1900-(now)."""
    if not s:
        return False
    s = str(s).strip()
    from datetime import datetime as _dt
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            d = _dt.strptime(s, fmt)
            if 1900 <= d.year <= _dt.now().year:
                return True
        except Exception:
            continue
    return False


def _validate_enrollment_payload(fields: List[Dict], data: Dict) -> Dict:
    """Valida dados submetidos contra os campos configurados. Retorna dict sanitizado.

    Iter 42p: tambem aplica validacoes server-side por mask:
      - mask=cpf -> valida com _is_valid_cpf
      - type=date -> valida data
    """
    clean = {}
    for f in fields or []:
        key = f.get("key")
        if not key:
            continue
        val = data.get(key)
        if f.get("required") and (val is None or str(val).strip() == ""):
            raise HTTPException(status_code=400, detail=f"Campo obrigatorio: {f.get('label') or key}")
        if val is None or str(val).strip() == "":
            continue
        val_str = str(val).strip()
        mask = (f.get("mask") or "").lower()
        ftype = (f.get("type") or "text").lower()
        # Validacao CPF
        if mask == "cpf" or key.lower() in ("cpf",):
            if not _is_valid_cpf(val_str):
                raise HTTPException(status_code=400, detail=f"CPF invalido em '{f.get('label') or key}'")
        # Validacao data
        if ftype == "date" or key.lower() in ("birth_date", "data_nascimento", "data_de_nascimento", "nascimento"):
            if not _is_valid_birth_date(val_str):
                raise HTTPException(status_code=400, detail=f"Data invalida em '{f.get('label') or key}' (use DD/MM/AAAA)")
        clean[key] = val_str
    return clean


@app.get("/api/admin/card-config")
async def get_admin_card_config(request: Request, user: dict = Depends(require_admin())):
    return await card_service.get_card_config(request.app.db)


@app.put("/api/admin/card-config")
async def update_admin_card_config(request: Request, user: dict = Depends(require_admin())):
    body = await request.json()
    cfg = await card_service.update_card_config(request.app.db, body or {})
    return cfg


@app.get("/api/public/card-enrollment-fields")
async def public_card_fields(request: Request):
    """Campos publicos (apenas meta) para montar o formulario no frontend do usuario."""
    cfg = await card_service.get_card_config(request.app.db)
    return {"fields": cfg.get("enrollment_fields", [])}


@app.post("/api/users/me/referral-enrollment")
async def submit_referral_enrollment(request: Request, user: dict = Depends(get_current_user)):
    db = request.app.db
    if user.get("referral_program_active") and user.get("referral_code"):
        raise HTTPException(status_code=400, detail="Usuario ja esta no programa de indicacao")
    if user.get("referral_enrollment_status") == "pending_approval":
        raise HTTPException(status_code=400, detail="Sua adesão já está em análise pelo administrador")
    body = await request.json()
    cfg = await card_service.get_card_config(db)
    clean = _validate_enrollment_payload(cfg.get("enrollment_fields", []), body or {})

    # Iter 42p: Auto-promocao de dados PF do formulario para o cadastro principal.
    # Caso comum: usuario chegou via Maxx como PJ (nome empresa, CNPJ no campo cpf),
    # mas ao se inscrever no Programa preenche dados PF reais. Espelhamos esses
    # dados para o user, SEM sobrescrever cpf_digits/email se houver colisao com
    # outro user, e SEM perder o endereco original (apenas adiciona se nao existir).
    user_promotion = {}
    # Nome PF
    pf_name = (clean.get("full_name") or clean.get("nome") or clean.get("name") or "").strip()
    if pf_name:
        user_promotion["name"] = pf_name
        # Tambem preserva o nome PJ original em campo de backup
        if user.get("name") and not user.get("name_legacy"):
            user_promotion["name_legacy"] = user.get("name")
    # CPF (com validacao previa)
    cpf_raw = (clean.get("cpf") or "").strip()
    if cpf_raw:
        cpf_digits = "".join(c for c in cpf_raw if c.isdigit())
        # Checa colisao com terceiro user (raro)
        existing = await db.users.find_one(
            {"cpf_digits": cpf_digits, "user_id": {"$ne": user["user_id"]}},
            {"_id": 0, "user_id": 1},
        ) if cpf_digits else None
        if not existing:
            user_promotion["cpf"] = cpf_raw
            user_promotion["cpf_digits"] = cpf_digits
    # Data de nascimento
    bdate = (clean.get("birth_date") or clean.get("data_nascimento") or "").strip()
    if bdate:
        user_promotion["birth_date"] = bdate
    # Nome da mae
    mname = (clean.get("mother_name") or clean.get("nome_mae") or "").strip()
    if mname:
        user_promotion["mother_name"] = mname
    # Telefone (se enrollment trouxer e user nao tiver)
    phone_form = (clean.get("phone") or clean.get("telefone") or clean.get("celular") or "").strip()
    if phone_form and not user.get("phone"):
        user_promotion["phone"] = phone_form
        user_promotion["phone_digits"] = "".join(c for c in phone_form if c.isdigit())

    # Endereco: se enrollment trouxer cep/rua/numero/cidade/uf, monta address
    # e adiciona ao array `addresses` SE o user ainda nao tem nenhum.
    addr_keys = {
        "zip_code": ["cep", "zip", "zip_code", "postal_code"],
        "street": ["rua", "street", "endereco", "logradouro"],
        "number": ["numero", "number"],
        "neighborhood": ["bairro", "neighborhood"],
        "city": ["cidade", "city", "municipio"],
        "state": ["uf", "state", "estado"],
        "complement": ["complemento", "complement", "apto"],
    }
    addr = {}
    for canonical, aliases in addr_keys.items():
        for a in aliases:
            v = clean.get(a)
            if v:
                addr[canonical] = str(v).strip()
                break
    has_min = addr.get("zip_code") or (addr.get("street") and addr.get("city"))
    if has_min and not user.get("addresses"):
        user_promotion["addresses"] = [{
            "address_id": str(uuid.uuid4()),
            "label": "Programa de Beneficios",
            "street": addr.get("street") or "",
            "number": addr.get("number") or "",
            "neighborhood": addr.get("neighborhood") or "",
            "city": addr.get("city") or "",
            "state": addr.get("state") or "",
            "zip_code": addr.get("zip_code") or "",
            "complement": addr.get("complement") or "",
        }]

    # Cria solicitacao em estado PENDING_APPROVAL (admin precisa aprovar)
    set_block = {
        "referral_program_active": False,
        "referral_enrollment": clean,
        "referral_enrollment_status": "pending_approval",
        "referral_enrollment_submitted_at": now_iso(),
        **user_promotion,
    }
    try:
        await db.users.update_one(
            {"user_id": user["user_id"]},
            {"$set": set_block, "$unset": {"referral_code": "", "referral_enrolled_at": "", "referral_rejected_reason": ""}},
        )
    except Exception as e:
        # Se o auto-promote causou colisao de cpf/phone, tenta sem essas chaves
        logger.warning(f"submit_referral_enrollment auto-promote colidiu, repete sem cpf/phone: {e}")
        for k in ("cpf", "cpf_digits", "phone", "phone_digits"):
            set_block.pop(k, None)
        await db.users.update_one(
            {"user_id": user["user_id"]},
            {"$set": set_block, "$unset": {"referral_code": "", "referral_enrolled_at": "", "referral_rejected_reason": ""}},
        )
    u = await db.users.find_one({"user_id": user["user_id"]}, {"_id": 0, "password_hash": 0})
    return {
        "ok": True,
        "status": "pending_approval",
        "message": "Sua adesão foi enviada e está aguardando aprovação do administrador.",
        "enrollment": clean,
        "promoted_to_profile": sorted(list(user_promotion.keys())),
        "user": u,
    }


@app.post("/api/admin/users/{user_id}/approve-referral-enrollment")
async def admin_approve_referral_enrollment(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Admin aprova solicitacao de adesao -> gera referral_code e ativa programa."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if target.get("referral_program_active") and target.get("referral_code"):
        return {"ok": True, "already_active": True, "referral_code": target.get("referral_code")}
    code = gen_referral_code()
    while await db.users.find_one({"referral_code": code}):
        code = gen_referral_code()
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "referral_code": code,
            "referral_program_active": True,
            "referral_enrollment_status": "approved",
            "referral_enrolled_at": now_iso(),
            "referral_approved_by_admin": user["user_id"],
            "referral_approved_at": now_iso(),
        }},
    )
    # Iter 40: Promove comissoes pendentes de inscricao para pending (visiveis e pagaveis)
    promo_result = await db.commissions.update_many(
        {"user_id": user_id, "status": "pending_enrollment"},
        {"$set": {"status": "pending", "promoted_on_enrollment_at": now_iso()}},
    )
    if promo_result.modified_count > 0:
        logger.info(f"Iter 40: promovidas {promo_result.modified_count} comissoes pending_enrollment -> pending para {user_id}")
    # best-effort enviar para API do cartao
    try:
        clean = target.get("referral_enrollment") or {}
        await card_service.send_enrollment_to_card_api(db, {**target, "referral_code": code}, clean)
    except Exception as e:
        logger.warning(f"Falha enviando enrollment para API cartao: {e}")
    # email de notificacao
    app_url = get_app_url()
    asyncio.create_task(email_service.trigger(db, "referral_approved", target.get("email"), {
        "user": target, "referral_code": code, "referral_link": f"{app_url}/?ref={code}",
    }))
    return {"ok": True, "referral_code": code}


class _RejectReferralBody(BaseModel):
    reason: str = ""


# ============ Relatorio de aprovados no Programa de Beneficios ============
_REFERRAL_APPROVED_COLS = [
    {"key": "referral_code", "label": "Código", "type": "str", "width": 12},
    {"key": "name", "label": "Nome", "type": "str", "width": 28},
    {"key": "email", "label": "E-mail", "type": "str", "width": 28},
    {"key": "phone", "label": "Telefone", "type": "str", "width": 16},
    {"key": "cpf", "label": "CPF", "type": "str", "width": 16},
    {"key": "rg", "label": "RG", "type": "str", "width": 14},
    {"key": "birth_date", "label": "Data nascimento", "type": "str", "width": 14},
    {"key": "mother_name", "label": "Nome da mãe", "type": "str", "width": 28},
    {"key": "address_zip", "label": "CEP", "type": "str", "width": 10},
    {"key": "address_street", "label": "Rua", "type": "str", "width": 26},
    {"key": "address_number", "label": "Número", "type": "str", "width": 8},
    {"key": "address_complement", "label": "Complemento", "type": "str", "width": 16},
    {"key": "address_neighborhood", "label": "Bairro", "type": "str", "width": 20},
    {"key": "address_city", "label": "Cidade", "type": "str", "width": 20},
    {"key": "address_state", "label": "UF", "type": "str", "width": 4},
    {"key": "pix_key_type", "label": "Tipo PIX", "type": "str", "width": 10},
    {"key": "pix_key", "label": "Chave PIX", "type": "str", "width": 26},
    {"key": "sponsor_name", "label": "Patrocinador", "type": "str", "width": 22},
    {"key": "sponsor_code", "label": "Código patrocinador", "type": "str", "width": 14},
    {"key": "approved_at", "label": "Aprovado em", "type": "str", "width": 20},
    {"key": "approved_by", "label": "Aprovador", "type": "str", "width": 20},
]


def _fmt_cpf(v):
    s = "".join(ch for ch in str(v or "") if ch.isdigit())
    return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:11]}" if len(s) == 11 else (v or "")


def _extract_enrollment_address(enr: dict, user: dict) -> dict:
    """Iter 42j: extrai endereco do referral_enrollment com fallbacks robustos.

    Procura em 3 fontes, na ordem:
      1) enr.address.* (schema aninhado oficial)
      2) enr.<chave_flat> com match FUZZY (qualquer chave que contenha 'cep'
         vira zip_code, 'rua/logr/end' vira street, etc).
      3) user.addresses[0] (endereco padrao da loja, caso o usuario tenha)

    Retorna: {zip_code, street, number, complement, neighborhood, city, state}
    """
    import re

    out = {"zip_code": "", "street": "", "number": "", "complement": "",
           "neighborhood": "", "city": "", "state": ""}

    # 1) Schema aninhado oficial
    nested = (enr or {}).get("address") or {}
    out["zip_code"] = nested.get("zip_code") or ""
    out["street"] = nested.get("street") or ""
    out["number"] = nested.get("number") or ""
    out["complement"] = nested.get("complement") or ""
    out["neighborhood"] = nested.get("neighborhood") or ""
    out["city"] = nested.get("city") or ""
    out["state"] = nested.get("state") or ""

    # 2) Chaves flat - match FUZZY (substrings em PT/EN)
    # Para cada campo canonico, lista de SUBSTRINGS que devem aparecer no nome da chave.
    # Tambem usa exclusoes (chaves que casariam por engano).
    FUZZY_RULES = [
        # (canon, includes, excludes, normalizer)
        ("zip_code",      ["cep", "zip", "postal"], [], lambda v: v),
        ("street",        ["rua", "street", "endere", "logradouro", "address"],
                          ["numero", "complemento", "bairro", "cidade", "estado",
                           "uf", "cep", "zip"], lambda v: v),
        ("number",        ["numero", "num_end", "endereco_n", "address_num", "number"],
                          ["telefone", "phone", "celular", "documento", "cpf"],
                          lambda v: v),
        ("complement",    ["complemento", "complement", "compl", "apto"], [], lambda v: v),
        ("neighborhood",  ["bairro", "neighborhood"], [], lambda v: v),
        ("city",          ["cidade", "municipio", "city"], [], lambda v: v),
        ("state",         ["uf", "estado", "state"], ["cidade", "city"], lambda v: v),
    ]

    if isinstance(enr, dict):
        for k, raw in enr.items():
            if raw in (None, "") or k in ("address", "pix", "cpf", "full_name",
                                           "birth_date", "mother_name", "phone",
                                           "rg", "name"):
                continue
            v = str(raw).strip()
            if not v:
                continue
            kl = k.lower()
            for canon, includes, excludes, norm in FUZZY_RULES:
                if out[canon]:
                    continue
                # exclusao
                if any(ex in kl for ex in excludes):
                    continue
                # inclusao
                if any(inc in kl for inc in includes):
                    out[canon] = norm(v)
                    break

    # Detecao adicional pelo FORMATO do valor (defesa final):
    # - CEP brasileiro: 8 digitos puros OU XXXXX-XXX (com hifen na posicao 5)
    # - Excluimos chaves conhecidas que NAO sao CEP (datas, documentos)
    if not out["zip_code"]:
        EXCLUDED_FIELDS = ("phone", "cpf", "full_name", "name", "mother_name",
                            "birth_date", "rg", "email", "celular", "telefone",
                            "nascimento", "data", "documento")
        for k, raw in (enr or {}).items():
            kl = k.lower()
            if any(ex in kl for ex in EXCLUDED_FIELDS):
                continue
            v = str(raw or "").strip()
            # Aceita "01310100" (8 digitos puros) ou "01310-100" (formato CEP)
            if re.fullmatch(r"\d{8}", v) or re.fullmatch(r"\d{5}-\d{3}", v):
                out["zip_code"] = v
                break

    # 3) Fallback: enderecos cadastrados na loja
    if not any(out[k] for k in ("zip_code", "street")):
        addresses = (user or {}).get("addresses") or []
        default_addr = next((a for a in addresses if a.get("is_default")), None)
        a = default_addr or (addresses[0] if addresses else None)
        if a:
            out["zip_code"] = out["zip_code"] or a.get("zip_code") or ""
            out["street"] = out["street"] or a.get("street") or ""
            out["number"] = out["number"] or a.get("number") or ""
            out["complement"] = out["complement"] or a.get("complement") or ""
            out["neighborhood"] = out["neighborhood"] or a.get("neighborhood") or ""
            out["city"] = out["city"] or a.get("city") or ""
            out["state"] = out["state"] or a.get("state") or ""

    return out


async def _referral_approved_rows(db, start_date: Optional[str] = None, end_date: Optional[str] = None):
    """Retorna lista de usuarios aprovados no Programa de Beneficios.
    start_date/end_date em formato YYYY-MM-DD (filtra por data de aprovacao local TZ America/Sao_Paulo)."""
    q = {"referral_program_active": True, "referral_enrollment_status": "approved"}
    if start_date:
        q["referral_approved_at"] = q.get("referral_approved_at", {})
        q["referral_approved_at"]["$gte"] = f"{start_date}T00:00:00"
    if end_date:
        q["referral_approved_at"] = q.get("referral_approved_at", {})
        # end date inclusivo: usamos end+1 dia na comparacao com string ISO
        q["referral_approved_at"]["$lte"] = f"{end_date}T23:59:59.999"
    users = await db.users.find(q, {"_id": 0, "password_hash": 0}).sort("referral_approved_at", -1).to_list(10000)
    # Enriquecer com sponsor
    sponsor_ids = list({u.get("sponsor_id") for u in users if u.get("sponsor_id")})
    sponsors = {}
    if sponsor_ids:
        async for sp in db.users.find({"user_id": {"$in": sponsor_ids}}, {"_id": 0, "user_id": 1, "name": 1, "referral_code": 1}):
            sponsors[sp["user_id"]] = sp
    # Enriquecer com nomes dos admins aprovadores
    admin_ids = list({u.get("referral_approved_by_admin") for u in users if u.get("referral_approved_by_admin")})
    admins = {}
    if admin_ids:
        async for ad in db.users.find({"user_id": {"$in": admin_ids}}, {"_id": 0, "user_id": 1, "name": 1, "email": 1}):
            admins[ad["user_id"]] = ad
    rows = []
    for u in users:
        enr = u.get("referral_enrollment") or {}
        pix = enr.get("pix") or {}
        sp = sponsors.get(u.get("sponsor_id")) or {}
        ad = admins.get(u.get("referral_approved_by_admin")) or {}
        # Iter 42j: extrai endereco com fallback robusto (suporta chaves PT/EN flat e enderecos da loja)
        addr = _extract_enrollment_address(enr, u)
        rows.append({
            "user_id": u.get("user_id"),
            "referral_code": u.get("referral_code") or "",
            "name": enr.get("full_name") or u.get("name") or "",
            "email": u.get("email") or "",
            "phone": enr.get("phone") or u.get("phone") or "",
            "cpf": _fmt_cpf(enr.get("cpf") or u.get("cpf")),
            "rg": enr.get("rg") or "",
            "birth_date": enr.get("birth_date") or "",
            "mother_name": enr.get("mother_name") or "",
            "address_zip": addr.get("zip_code") or "",
            "address_street": addr.get("street") or "",
            "address_number": addr.get("number") or "",
            "address_complement": addr.get("complement") or "",
            "address_neighborhood": addr.get("neighborhood") or "",
            "address_city": addr.get("city") or "",
            "address_state": addr.get("state") or "",
            "pix_key_type": pix.get("key_type") or u.get("pix_key_type") or "",
            "pix_key": pix.get("key") or u.get("pix_key") or "",
            "sponsor_name": sp.get("name") or "",
            "sponsor_code": sp.get("referral_code") or u.get("sponsor_code") or "",
            "approved_at": u.get("referral_approved_at") or u.get("referral_enrolled_at") or "",
            "approved_by": ad.get("name") or ad.get("email") or "",
        })
    return rows


@app.get("/api/admin/referral-approved/batches")
async def admin_referral_approved_batches(request: Request, user: dict = Depends(require_admin())):
    """Agrega aprovados agrupados por dia de aprovacao (TZ America/Sao_Paulo).
    Retorna [{date: 'YYYY-MM-DD', count, total_users_sample: [names...], first_at, last_at}].
    """
    db = request.app.db
    from collections import defaultdict
    all_rows = await _referral_approved_rows(db)
    groups = defaultdict(list)
    for r in all_rows:
        at = r.get("approved_at") or ""
        day = at[:10] if at else "sem-data"
        groups[day].append(r)
    out = []
    for day, rows in sorted(groups.items(), reverse=True):
        out.append({
            "date": day,
            "count": len(rows),
            "first_at": min((r["approved_at"] for r in rows if r.get("approved_at")), default=""),
            "last_at": max((r["approved_at"] for r in rows if r.get("approved_at")), default=""),
            "sample_names": [r["name"] for r in rows[:5]],
        })
    return {"batches": out, "total_approved": len(all_rows)}


@app.get("/api/admin/referral-approved/list")
async def admin_referral_approved_list(request: Request, start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(require_admin())):
    """Lista detalhada. Sem filtro = todos os aprovados."""
    rows = await _referral_approved_rows(request.app.db, start, end)
    return {"approvals": rows, "total": len(rows)}


@app.get("/api/admin/referral-approved/export.csv")
async def admin_referral_approved_csv(request: Request, start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(require_admin())):
    import export_utils
    rows = await _referral_approved_rows(request.app.db, start, end)
    suffix = f"-{start}_to_{end}" if start or end else ""
    return export_utils.csv_response(export_utils.make_csv(rows, _REFERRAL_APPROVED_COLS), f"programa-beneficios-aprovados{suffix}.csv")


@app.get("/api/admin/referral-approved/export.xlsx")
async def admin_referral_approved_xlsx(request: Request, start: Optional[str] = None, end: Optional[str] = None, user: dict = Depends(require_admin())):
    import export_utils
    rows = await _referral_approved_rows(request.app.db, start, end)
    suffix = f"-{start}_to_{end}" if start or end else ""
    return export_utils.xlsx_response(export_utils.make_xlsx(rows, _REFERRAL_APPROVED_COLS, sheet_name="Aprovados"), f"programa-beneficios-aprovados{suffix}.xlsx")


@app.post("/api/admin/users/{user_id}/reject-referral-enrollment")
async def admin_reject_referral_enrollment(request: Request, user_id: str, body: _RejectReferralBody, user: dict = Depends(require_admin())):
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "referral_program_active": False,
            "referral_enrollment_status": "rejected",
            "referral_rejected_reason": body.reason or "Solicitação não aprovada",
            "referral_rejected_by_admin": user["user_id"],
            "referral_rejected_at": now_iso(),
        }, "$unset": {"referral_code": ""}},
    )
    asyncio.create_task(email_service.trigger(db, "referral_rejected", target.get("email"), {
        "user": target, "reason": body.reason or "",
    }))
    return {"ok": True}


@app.get("/api/admin/referral-enrollments/pending")
async def admin_list_pending_referral_enrollments(request: Request, user: dict = Depends(require_admin())):
    db = request.app.db
    cur = db.users.find(
        {"referral_enrollment_status": "pending_approval"},
        {"_id": 0, "password_hash": 0},
    ).sort("referral_enrollment_submitted_at", -1)
    items = await cur.to_list(length=500)
    return {"items": items, "count": len(items)}


@app.post("/api/admin/users/{user_id}/activate-referral")
async def admin_activate_referral(request: Request, user_id: str, user: dict = Depends(require_admin())):
    """Admin ativa manualmente o programa de indicacao para um usuario, sem formulario."""
    db = request.app.db
    target = await db.users.find_one({"user_id": user_id})
    if not target:
        raise HTTPException(status_code=404, detail="Usuario nao encontrado")
    if target.get("referral_program_active") and target.get("referral_code"):
        return {"ok": True, "already_active": True, "referral_code": target.get("referral_code")}
    code = gen_referral_code()
    while await db.users.find_one({"referral_code": code}):
        code = gen_referral_code()
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "referral_code": code,
            "referral_program_active": True,
            "referral_enrolled_at": now_iso(),
            "referral_activated_by_admin": user["user_id"],
        }},
    )
    # Iter 40: promove comissoes pendentes de inscricao
    promo_result = await db.commissions.update_many(
        {"user_id": user_id, "status": "pending_enrollment"},
        {"$set": {"status": "pending", "promoted_on_enrollment_at": now_iso()}},
    )
    return {"ok": True, "referral_code": code, "promoted_commissions": promo_result.modified_count}


@app.post("/api/admin/users/{user_id}/deactivate-referral")
async def admin_deactivate_referral(request: Request, user_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {"referral_program_active": False}, "$unset": {"referral_code": ""}},
    )
    return {"ok": True}


@app.post("/api/admin/reset-all-referrals")
async def admin_reset_all_referrals(request: Request, user: dict = Depends(require_admin())):
    """Reseta TODOS os referral_codes (exceto admin), desativando o programa para todos."""
    db = request.app.db
    res = await db.users.update_many(
        {"role": {"$ne": "admin"}},
        {"$set": {"referral_program_active": False}, "$unset": {"referral_code": ""}},
    )
    return {"ok": True, "updated": res.modified_count}


@app.get("/api/admin/card-batches")
async def admin_list_card_batches(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    q = {"is_lock": {"$ne": True}}
    total = await db.card_batches.count_documents(q)
    batches = await db.card_batches.find(q, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"batches": batches, "total": total, "page": page}


@app.get("/api/admin/card-batches/{batch_id}")
async def admin_get_card_batch(request: Request, batch_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    b = await db.card_batches.find_one({"batch_id": batch_id}, {"_id": 0})
    if not b:
        raise HTTPException(status_code=404, detail="Batch nao encontrado")
    return b


@app.post("/api/admin/card-batches/run")
async def admin_run_card_batch(request: Request, user: dict = Depends(require_admin())):
    """Dispara manualmente a transferencia do dia."""
    db = request.app.db
    result = await card_service.run_daily_transfer(db, mode="manual", triggered_by=user["user_id"])
    return result


@app.post("/api/admin/card-batches/{batch_id}/mark-exported")
async def admin_mark_batch_exported(request: Request, batch_id: str, user: dict = Depends(require_admin())):
    db = request.app.db
    b = await card_service.mark_batch_exported(db, batch_id, mode="manual")
    if not b:
        raise HTTPException(status_code=404, detail="Batch nao encontrado")
    return b


@app.get("/api/admin/card-batches/{batch_id}/export.csv")
async def admin_export_batch_csv(request: Request, batch_id: str, user: dict = Depends(require_admin())):
    from fastapi.responses import Response as FastAPIResponse
    db = request.app.db
    b = await db.card_batches.find_one({"batch_id": batch_id}, {"_id": 0})
    if not b:
        raise HTTPException(status_code=404, detail="Batch nao encontrado")
    csv_bytes = card_service.batch_to_csv(b)
    return FastAPIResponse(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{batch_id}.csv"'},
    )


@app.get("/api/admin/card-batches/{batch_id}/export.xlsx")
async def admin_export_batch_xlsx(request: Request, batch_id: str, user: dict = Depends(require_admin())):
    from fastapi.responses import Response as FastAPIResponse
    db = request.app.db
    b = await db.card_batches.find_one({"batch_id": batch_id}, {"_id": 0})
    if not b:
        raise HTTPException(status_code=404, detail="Batch nao encontrado")
    xlsx_bytes = card_service.batch_to_xlsx(b)
    return FastAPIResponse(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{batch_id}.xlsx"'},
    )


@app.get("/api/admin/card-logs")
async def admin_list_card_logs(request: Request, page: int = 1, limit: int = 50, user: dict = Depends(require_admin())):
    db = request.app.db
    total = await db.card_api_logs.count_documents({})
    logs = await db.card_api_logs.find({}, {"_id": 0}).sort("created_at", -1).skip((page-1)*limit).limit(limit).to_list(limit)
    return {"logs": logs, "total": total, "page": page}


@app.get("/api/users/me/card-balance")
async def my_card_balance(request: Request, user: dict = Depends(get_current_user)):
    """Saldo 'na conta' (paid ainda nao enviado) + historico detalhado de envios.

    Retorna:
      account_balance: total ainda na conta (paid, sent_to_card != True)
      sent_to_card_total: histórico total enviado
      pending_commissions: comissões pending (ainda não pagas)
      card_history: lista de envios agrupados por dia com data de disponibilidade D+2
        [{ sent_at, amount, available_at, batch_id }]
    """
    db = request.app.db
    cashback_info = await get_user_available_cashback(db, user["user_id"])
    account_balance = cashback_info["available_balance"]
    sent_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user["user_id"], "sent_to_card": True}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)
    pending_agg = await db.commissions.aggregate([
        {"$match": {"user_id": user["user_id"], "status": "pending"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}}
    ]).to_list(1)

    # Historico de envios agrupado por batch_id (com data e D+2 de disponibilidade)
    history_pipeline = [
        {"$match": {"user_id": user["user_id"], "sent_to_card": True}},
        {"$group": {
            "_id": {"batch_id": "$card_batch_id", "sent_at": "$sent_to_card_at"},
            "amount": {"$sum": "$amount"},
            "count": {"$sum": 1},
        }},
        {"$sort": {"_id.sent_at": -1}},
        {"$limit": 100},
    ]
    raw = await db.commissions.aggregate(history_pipeline).to_list(100)
    card_history = []
    for r in raw:
        sent_at = r["_id"].get("sent_at")
        batch_id = r["_id"].get("batch_id")
        if not sent_at:
            continue
        try:
            sent_dt = datetime.fromisoformat(sent_at.replace("Z", "+00:00")) if isinstance(sent_at, str) else sent_at
            available_dt = sent_dt + timedelta(days=2)
        except Exception:
            available_dt = None
        card_history.append({
            "sent_at": sent_at,
            "available_at": available_dt.isoformat() if available_dt else None,
            "amount": round(r["amount"], 2),
            "commissions_count": r["count"],
            "batch_id": batch_id,
        })

    return {
        "account_balance": account_balance,
        "cashback_available": account_balance,
        "cashback_accumulated": cashback_info["total_accumulated"],
        "cashback_used_in_purchases": cashback_info["total_used"],
        "sent_to_card_total": round((sent_agg[0]["total"] if sent_agg else 0), 2),
        "pending_commissions": round((pending_agg[0]["total"] if pending_agg else 0), 2),
        "card_history": card_history,
        "card_release_days": 2,
    }



# ==================== USER CATEGORIES (admin) ====================

@app.get("/api/admin/user-categories")
async def admin_list_user_categories(request: Request, user: dict = Depends(require_admin())):
    return {"categories": await store_extras.list_user_categories(request.app.db)}


@app.post("/api/admin/user-categories")
async def admin_create_user_category(request: Request, payload: store_extras.UserCategoryIn, user: dict = Depends(require_admin())):
    return await store_extras.create_user_category(request.app.db, payload)


@app.put("/api/admin/user-categories/{category_id}")
async def admin_update_user_category(request: Request, category_id: str, payload: store_extras.UserCategoryIn, user: dict = Depends(require_admin())):
    return await store_extras.update_user_category(request.app.db, category_id, payload)


@app.delete("/api/admin/user-categories/{category_id}")
async def admin_delete_user_category(request: Request, category_id: str, user: dict = Depends(require_admin())):
    return await store_extras.delete_user_category(request.app.db, category_id)


class _UserCatsBody(BaseModel):
    category_ids: List[str] = []


@app.put("/api/admin/users/{user_id}/categories")
async def admin_set_user_categories(request: Request, user_id: str, body: _UserCatsBody, user: dict = Depends(require_admin())):
    return await store_extras.set_user_categories(request.app.db, user_id, body.category_ids)


# ==================== COUPONS ====================

@app.get("/api/admin/coupons")
async def admin_list_coupons(request: Request, user: dict = Depends(require_admin())):
    return {"coupons": await store_extras.list_coupons(request.app.db)}


@app.post("/api/admin/coupons")
async def admin_create_coupon(request: Request, payload: store_extras.CouponIn, user: dict = Depends(require_admin())):
    return await store_extras.create_coupon(request.app.db, payload)


@app.put("/api/admin/coupons/{coupon_id}")
async def admin_update_coupon(request: Request, coupon_id: str, payload: store_extras.CouponIn, user: dict = Depends(require_admin())):
    return await store_extras.update_coupon(request.app.db, coupon_id, payload)


@app.delete("/api/admin/coupons/{coupon_id}")
async def admin_delete_coupon(request: Request, coupon_id: str, user: dict = Depends(require_admin())):
    return await store_extras.delete_coupon(request.app.db, coupon_id)


class _CouponValidateBody(BaseModel):
    code: str
    subtotal: float
    items: Optional[List[Dict[str, Any]]] = None


@app.post("/api/coupons/validate")
async def public_validate_coupon(request: Request, body: _CouponValidateBody):
    db = request.app.db
    user = await get_optional_user(request)
    return await store_extras.validate_coupon(db, body.code, body.subtotal, user, items=body.items)


# ==================== REGRAS DE DESCONTO (DISCOUNT RULES) ====================

@app.get("/api/admin/discount-rules")
async def admin_list_discount_rules(request: Request, user: dict = Depends(require_admin())):
    return {"rules": await discount_rules_service.list_discount_rules(request.app.db)}


@app.get("/api/admin/discount-rules/{rule_id}")
async def admin_get_discount_rule(request: Request, rule_id: str, user: dict = Depends(require_admin())):
    r = await discount_rules_service.get_discount_rule(request.app.db, rule_id)
    if not r:
        raise HTTPException(status_code=404, detail="Regra de desconto não encontrada")
    return r


@app.post("/api/admin/discount-rules")
async def admin_create_discount_rule(request: Request, payload: Dict[str, Any], user: dict = Depends(require_admin())):
    return await discount_rules_service.create_discount_rule(request.app.db, payload, author=user)


@app.put("/api/admin/discount-rules/{rule_id}")
async def admin_update_discount_rule(request: Request, rule_id: str, payload: Dict[str, Any], user: dict = Depends(require_admin())):
    res = await discount_rules_service.update_discount_rule(request.app.db, rule_id, payload, author=user)
    if not res:
        raise HTTPException(status_code=404, detail="Regra de desconto não encontrada")
    return res


@app.delete("/api/admin/discount-rules/{rule_id}")
async def admin_delete_discount_rule(request: Request, rule_id: str, user: dict = Depends(require_admin())):
    ok = await discount_rules_service.delete_discount_rule(request.app.db, rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Regra de desconto não encontrada")
    return {"deleted": True, "rule_id": rule_id}


@app.patch("/api/admin/discount-rules/{rule_id}/toggle")
async def admin_toggle_discount_rule(request: Request, rule_id: str, user: dict = Depends(require_admin())):
    res = await discount_rules_service.toggle_discount_rule(request.app.db, rule_id)
    if not res:
        raise HTTPException(status_code=404, detail="Regra de desconto não encontrada")
    return res


class _DiscountCalculateBody(BaseModel):
    items: List[Dict[str, Any]] = []
    shipping_address: Optional[Dict[str, Any]] = None
    payment_method: Optional[str] = None
    coupon_code: Optional[str] = None


@app.post("/api/discount-rules/calculate")
async def public_calculate_discounts(request: Request, body: _DiscountCalculateBody):
    db = request.app.db
    user = await get_optional_user(request)
    return await discount_rules_service.evaluate_discount_rules(
        db=db,
        items=body.items,
        user=user,
        shipping_address=body.shipping_address,
        payment_method=body.payment_method,
        coupon_applied=body.coupon_code,
    )


# ==================== ADMIN ROLE PROFILES ====================

@app.get("/api/admin/role-profiles/pages")
async def admin_get_available_pages(request: Request, user: dict = Depends(require_super_admin())):
    """Retorna a lista de páginas disponíveis para os perfis."""
    return {
        "pages": role_profiles.AVAILABLE_PAGES,
        "system_profiles": role_profiles.SYSTEM_PROFILES,
    }


@app.get("/api/admin/role-profiles")
async def admin_list_role_profiles(request: Request, user: dict = Depends(require_super_admin())):
    """Lista todos os perfis disponíveis (sistema + personalizados)."""
    db = request.app.db
    all_profiles = await role_profiles.get_all_profiles(db)
    return {"profiles": all_profiles}


@app.get("/api/admin/role-profiles/{profile_id}")
async def admin_get_role_profile(request: Request, profile_id: str, user: dict = Depends(require_super_admin())):
    """Retorna detalhes de um perfil específico."""
    db = request.app.db
    
    # Tenta buscar nos perfis de sistema
    if profile_id in role_profiles.SYSTEM_PROFILES:
        profile_data = role_profiles.SYSTEM_PROFILES[profile_id]
        return {
            "profile_id": profile_id,
            "name": profile_data["name"],
            "description": profile_data["description"],
            "pages": profile_data["pages"],
            "is_system": True,
            "created_at": None,
            "updated_at": None,
        }
    
    # Tenta buscar no banco
    profile = await db.role_profiles.find_one({"profile_id": profile_id}, {"_id": 0})
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil não encontrado")
    
    return profile


@app.post("/api/admin/role-profiles")
async def admin_create_role_profile(request: Request, data: RoleProfileCreate, user: dict = Depends(require_super_admin())):
    """Cria um novo perfil personalizado."""
    db = request.app.db
    
    # Valida páginas
    invalid_pages = [p for p in data.pages if p not in role_profiles.AVAILABLE_PAGES]
    if invalid_pages:
        raise HTTPException(status_code=400, detail=f"Páginas inválidas: {invalid_pages}")
    
    try:
        profile = await role_profiles.create_profile(
            db,
            name=data.name,
            description=data.description or "",
            pages=data.pages,
            created_by=user["user_id"],
            admin_access=data.admin_access or False,
        )
        return profile
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/admin/role-profiles/{profile_id}")
async def admin_update_role_profile(request: Request, profile_id: str, data: RoleProfileUpdate, user: dict = Depends(require_super_admin())):
    """Atualiza um perfil personalizado."""
    db = request.app.db
    
    # Não permite editar perfis de sistema (exceto para super_admin, mas será bloqueado abaixo)
    if profile_id in role_profiles.SYSTEM_PROFILES:
        # Sistema permite editar o nome/descrição dos perfis de sistema, mas não as páginas
        if data.pages is not None:
            raise HTTPException(status_code=400, detail="Não é permitido alterar as páginas de um perfil de sistema")
    
    # Valida páginas se fornecidas
    if data.pages:
        invalid_pages = [p for p in data.pages if p not in role_profiles.AVAILABLE_PAGES]
        if invalid_pages:
            raise HTTPException(status_code=400, detail=f"Páginas inválidas: {invalid_pages}")
    
    try:
        updated_profile = await role_profiles.update_profile(
            db,
            profile_id=profile_id,
            name=data.name,
            description=data.description,
            pages=data.pages,
            admin_access=data.admin_access,
        )
        
        # Se admin_access mudou, recalcula access_level de todos os usuários com este perfil
        if data.admin_access is not None:
            new_access_level = 1 if data.admin_access else 99
            await db.users.update_many(
                {"profile_id": profile_id},
                {"$set": {"access_level": new_access_level, "updated_at": now_iso()}}
            )
        
        return updated_profile
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/admin/role-profiles/{profile_id}")
async def admin_delete_role_profile(request: Request, profile_id: str, user: dict = Depends(require_super_admin())):
    """Deleta um perfil personalizado."""
    db = request.app.db
    
    try:
        await role_profiles.delete_profile(db, profile_id)
        return {"message": "Perfil deletado com sucesso"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/admin/role-profiles/{profile_id}/users")
async def admin_get_profile_users(request: Request, profile_id: str, user: dict = Depends(require_super_admin())):
    """Lista todos os usuários que possuem um perfil específico."""
    db = request.app.db
    
    # Verifica se o perfil existe
    if profile_id not in role_profiles.SYSTEM_PROFILES:
        profile = await db.role_profiles.find_one({"profile_id": profile_id})
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil não encontrado")
    
    # Lista usuários com esse perfil
    users = await db.users.find(
        {"role": profile_id},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "created_at": 1}
    ).sort("created_at", -1).to_list(100)
    
    return {
        "profile_id": profile_id,
        "users_count": len(users),
        "users": users,
    }


@app.post("/api/admin/role-profiles/{profile_id}/assign-user")
async def admin_assign_user_to_profile(request: Request, profile_id: str, user: dict = Depends(require_super_admin())):
    """Atribui um usuário a um perfil (muda seu role)."""
    db = request.app.db
    body = await request.json() or {}
    
    target_user_id = body.get("user_id")
    if not target_user_id:
        raise HTTPException(status_code=400, detail="user_id é obrigatório")
    
    # Valida se o perfil existe
    if profile_id not in role_profiles.SYSTEM_PROFILES:
        profile = await db.role_profiles.find_one({"profile_id": profile_id})
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil não encontrado")
    
    # Atualiza o usuário
    result = await db.users.update_one(
        {"user_id": target_user_id},
        {"$set": {"role": profile_id, "updated_at": now_iso()}}
    )
    
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    
    target_user = await db.users.find_one({"user_id": target_user_id}, {"_id": 0})
    return {
        "message": f"Usuário {target_user.get('name')} atribuído ao perfil {profile_id}",
        "user": target_user,
    }


@app.post("/api/admin/role-profiles/reset-to-default")
async def admin_reset_profiles_to_default(request: Request, user: dict = Depends(require_super_admin())):
    """Reseta todos os perfis personalizados para o padrão do sistema.
    Todos os usuários com perfis personalizados serão reassignados para 'customer'.
    """
    db = request.app.db
    
    # Backup dos perfis personalizados antes de deletar
    custom_profiles = await db.role_profiles.find({}, {"_id": 0}).to_list(100)
    
    # Reassigna usuários com perfis personalizados para 'customer'
    result = await db.users.update_many(
        {"role": {"$nin": list(role_profiles.SYSTEM_PROFILES.keys()) + ["customer"]}},
        {"$set": {"role": "customer", "updated_at": now_iso()}}
    )
    
    # Deleta todos os perfis personalizados
    await db.role_profiles.delete_many({})
    
    # Cria um log do reset
    await db.migrations.insert_one({
        "_id": f"profile_reset_{uuid.uuid4().hex[:8]}",
        "performed_at": now_iso(),
        "performed_by": user.get("user_id"),
        "backed_up_profiles": custom_profiles,
        "users_reassigned": result.modified_count,
    })
    
    return {
        "message": "Perfis resetados para o padrão",
        "users_reassigned": result.modified_count,
        "backed_up_profiles_count": len(custom_profiles),
    }


@app.get("/api/admin/check-access/{page}")
async def check_page_access(request: Request, page: str, user: dict = Depends(get_current_user)):
    """Verifica se o usuário tem acesso a uma página específica do admin."""
    db = request.app.db
    
    has_access = await role_profiles.has_page_access(db, user, page)
    
    return {
        "page": page,
        "has_access": has_access,
        "user_role": user.get("role"),
        "available_pages": await role_profiles.get_profile_pages(db, user.get("role", "customer")),
    }


# ==================== SYSTEM ERRORS & LOGS DIAGNOSTICS ====================

@app.get("/api/admin/system-logs")
async def get_system_logs(request: Request, limit: int = 50, user: dict = Depends(require_admin())):
    """Retorna os erros internos recentes registrados no MongoDB e os logs do backend."""
    db = request.app.db
    
    # 1. Erros gravados na collection system_errors
    errors = await db.system_errors.find({}, {"_id": 0}).sort("created_at", -1).to_list(limit)
    total_errors = await db.system_errors.count_documents({})
    
    # 2. Últimas linhas dos arquivos de log do servidor Linux (se existirem)
    file_logs = []
    log_paths = [
        "/var/log/oxxpharma/backend.err.log",
        "/var/log/oxxpharma/backend.out.log",
    ]
    for p in log_paths:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
                    tail_lines = lines[-100:] if len(lines) > 100 else lines
                    file_logs.append({
                        "file": p,
                        "exists": True,
                        "lines": "".join(tail_lines),
                    })
            except Exception as e:
                file_logs.append({"file": p, "exists": True, "error": str(e)})
        else:
            file_logs.append({"file": p, "exists": False})

    import platform
    import sys
    return {
        "ok": True,
        "total_errors": total_errors,
        "errors": errors,
        "file_logs": file_logs,
        "system_info": {
            "python_version": sys.version,
            "platform": platform.platform(),
            "server_time": now_iso(),
        }
    }


@app.delete("/api/admin/system-logs")
async def clear_system_logs(request: Request, user: dict = Depends(require_admin())):
    """Limpa os registros da collection system_errors."""
    db = request.app.db
    res = await db.system_errors.delete_many({})
    return {"ok": True, "deleted_count": res.deleted_count}

# ==================== AUDIT LOGGING SYSTEM ====================

@app.middleware("http")
async def audit_logger_middleware(request: Request, call_next):
    path = request.url.path
    method = request.method.upper()

    # Safely capture request body for modifying operations
    payload_dict = {}
    if method in ("POST", "PUT", "DELETE", "PATCH") and (path.startswith("/api/admin") or path.startswith("/api/company") or path.startswith("/api/propagandista")):
        if not path.startswith("/api/admin/audit-logs"):
            try:
                body_bytes = await request.body()
                if body_bytes:
                    try:
                        import json as _json
                        payload_dict = _json.loads(body_bytes.decode("utf-8"))
                    except Exception:
                        payload_dict = {}

                # Re-wrap receive function so route handler can read body again
                async def receive():
                    return {"type": "http.request", "body": body_bytes}

                request = Request(request.scope, receive=receive)
            except Exception as e:
                logger.warning(f"Audit middleware body capture error: {e}")

    response = await call_next(request)

    # Intercept modifying HTTP requests to admin/company/propagandista APIs
    if method in ("POST", "PUT", "DELETE", "PATCH") and response.status_code < 400:
        if path.startswith("/api/admin") or path.startswith("/api/company") or path.startswith("/api/propagandista"):
            if not path.startswith("/api/admin/audit-logs"):
                try:
                    user = None
                    auth_header = request.headers.get("Authorization")
                    if auth_header and auth_header.startswith("Bearer "):
                        token = auth_header.split(" ")[1]
                        payload_jwt = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
                        uid = payload_jwt.get("sub")
                        if uid and hasattr(app, "db") and app.db is not None:
                            user = await app.db.users.find_one({"user_id": uid}, {"_id": 0, "password_hash": 0})

                    action, entity_type, entity_id, action_subpath = audit_service.parse_path_and_action(method, path)
                    ip = audit_service.get_client_ip(request)
                    ua = request.headers.get("User-Agent", "")

                    if hasattr(app, "db") and app.db is not None:
                        async def _async_audit():
                            try:
                                description, entity_name, changes_summary = await audit_service.enrich_audit_details(
                                    app.db, method, path, action, entity_type, entity_id, action_subpath, payload_dict
                                )
                                await audit_service.log_audit_event(
                                    app.db,
                                    user=user,
                                    action=action,
                                    entity_type=entity_type,
                                    entity_id=entity_id,
                                    description=description,
                                    ip=ip,
                                    user_agent=ua,
                                    method=method,
                                    path=path,
                                    payload=payload_dict,
                                    action_subpath=action_subpath,
                                    entity_name=entity_name,
                                    changes_summary=changes_summary
                                )
                            except Exception as err:
                                logger.warning(f"Audit log enrichment error: {err}")

                        asyncio.create_task(_async_audit())
                except Exception as ex:
                    logger.warning(f"Audit middleware task skipped: {ex}")

    return response

audit_service.register_audit_routes(app, {"get_current_user": get_current_user})

# Registra rotas de Avaliacoes (Reviews) e Campanhas de Recompra
import reviews_service
import campaigns_service

reviews_service.register_reviews_routes(app, {
    "get_optional_user": get_optional_user,
    "require_admin": require_admin,
})

campaigns_service.register_campaigns_routes(app, {
    "require_admin": require_admin,
    "require_super_admin": require_super_admin,
})

abandoned_cart_routes.register_abandoned_cart_routes(app, {
    "get_current_user": get_current_user,
    "get_optional_user": get_optional_user,
    "is_admin_level": _is_admin_level,
})

chat_routes.register_chat_routes(app, {
    "get_current_user": get_current_user,
    "get_optional_user": get_optional_user,
    "is_admin_level": _is_admin_level,
    "jwt_secret": JWT_SECRET,
    "jwt_algorithm": JWT_ALGORITHM,
})

blog_routes.register_blog_routes(app, {
    "get_current_user": get_current_user,
    "get_optional_user": get_optional_user,
    "is_admin_level": _is_admin_level,
})


