"""
Chat Online Profissional com Fila, Distribuição Inteligente, Isolamento Estrito e Monitoramento — OxxPharma

Garantias de segurança e isolamento:
- Cada sessão gera `session_id` + `visitor_token` criptográfico (256 bits, secrets.token_urlsafe(32)).
- O `visitor_token` NUNCA é exposto em listagens de atendentes ou admin.
- Todo endpoint público do visitante valida `X-Chat-Token` via `hmac.compare_digest`
  e também valida `user_id` quando a sessão pertence a um usuário autenticado.
- Distribuição justa (menor carga ativa + round-robin por `last_assigned_at`) com `find_one_and_update` atômico na fila.
- Heartbeat de 75s: se nenhum atendente estiver online com heartbeat válido, `/api/chat/availability`
  retorna `chat_online: false` e a loja exibe automaticamente o botão flutuante do WhatsApp.
"""

import hmac
import json
import uuid
import secrets
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set

import jwt
from fastapi import APIRouter, HTTPException, Request, Depends, Query, Header, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["live-chat"])
admin_router = APIRouter(prefix="/api/admin/chat", tags=["admin-live-chat"])

_deps: Dict[str, Any] = {}

HEARTBEAT_TTL_SECONDS = 75
DEFAULT_MAX_CONCURRENT = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _parse_iso(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _gen_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:14]}"


def _sanitize_session_for_staff(doc: Optional[dict]) -> Optional[dict]:
    if not doc:
        return None
    clean = {k: v for k, v in doc.items() if k not in ("_id", "visitor_token")}
    return clean


def _sanitize_session_for_visitor(doc: Optional[dict]) -> Optional[dict]:
    if not doc:
        return None
    allowed = {
        "session_id", "status", "visitor_name", "visitor_email", "visitor_phone",
        "assigned_agent_id", "assigned_agent_name", "queue_position",
        "rating", "rating_comment", "created_at", "assigned_at", "closed_at", "last_message_at",
    }
    return {k: doc.get(k) for k in allowed}


# ==================== WEBSOCKET HUB (ISOLATED BY CHANNEL) ====================

class ChatConnectionHub:
    def __init__(self):
        # session_id -> set of visitor websockets
        self.visitor_sockets: Dict[str, Set[WebSocket]] = {}
        # agent_id -> set of agent websockets
        self.agent_sockets: Dict[str, Set[WebSocket]] = {}

    async def connect_visitor(self, session_id: str, ws: WebSocket):
        await ws.accept()
        self.visitor_sockets.setdefault(session_id, set()).add(ws)

    def disconnect_visitor(self, session_id: str, ws: WebSocket):
        conns = self.visitor_sockets.get(session_id)
        if conns:
            conns.discard(ws)
            if not conns:
                self.visitor_sockets.pop(session_id, None)

    async def connect_agent(self, agent_id: str, ws: WebSocket):
        await ws.accept()
        self.agent_sockets.setdefault(agent_id, set()).add(ws)

    def disconnect_agent(self, agent_id: str, ws: WebSocket):
        conns = self.agent_sockets.get(agent_id)
        if conns:
            conns.discard(ws)
            if not conns:
                self.agent_sockets.pop(agent_id, None)

    async def send_to_visitor(self, session_id: str, payload: dict):
        conns = list(self.visitor_sockets.get(session_id) or [])
        if not conns:
            return
        text = json.dumps(payload, default=str)
        for ws in conns:
            try:
                await ws.send_text(text)
            except Exception:
                self.disconnect_visitor(session_id, ws)

    async def send_to_agent(self, agent_id: str, payload: dict):
        conns = list(self.agent_sockets.get(agent_id) or [])
        if not conns:
            return
        text = json.dumps(payload, default=str)
        for ws in conns:
            try:
                await ws.send_text(text)
            except Exception:
                self.disconnect_agent(agent_id, ws)

    async def broadcast_to_all_agents(self, payload: dict):
        text = json.dumps(payload, default=str)
        for agent_id, conns in list(self.agent_sockets.items()):
            for ws in list(conns):
                try:
                    await ws.send_text(text)
                except Exception:
                    self.disconnect_agent(agent_id, ws)


ws_hub = ChatConnectionHub()


# ==================== INDEXES ====================

async def ensure_indexes(db):
    try:
        await db.chat_sessions.create_index("session_id", unique=True)
        await db.chat_sessions.create_index([("status", 1), ("created_at", 1)])
        await db.chat_sessions.create_index([("assigned_agent_id", 1), ("status", 1)])
        await db.chat_sessions.create_index("user_id")
        await db.chat_messages.create_index("message_id", unique=True)
        await db.chat_messages.create_index([("session_id", 1), ("seq", 1)])
        await db.chat_agents_presence.create_index("agent_id", unique=True)
        await db.chat_agents_presence.create_index([("status", 1), ("last_heartbeat_at", -1)])
    except Exception as e:
        logger.warning(f"chat.ensure_indexes falhou: {e}")


# ==================== AUTH / ACCESS HELPERS ====================

def _is_chat_agent_user(user: Optional[dict]) -> bool:
    if not user:
        return False
    is_admin = _deps.get("is_admin_level")
    if is_admin and is_admin(user):
        return True
    return bool(user.get("is_chat_agent"))


async def _require_chat_agent(request: Request):
    get_user = _deps.get("get_current_user")
    if not get_user:
        raise HTTPException(status_code=500, detail="Chat deps nao configuradas")
    user = await get_user(request)
    if not _is_chat_agent_user(user):
        raise HTTPException(status_code=403, detail="Acesso restrito a atendentes do chat")
    return user


async def _require_admin_user(request: Request):
    get_user = _deps.get("get_current_user")
    is_admin = _deps.get("is_admin_level")
    if not get_user or not is_admin:
        raise HTTPException(status_code=500, detail="Chat deps nao configuradas")
    user = await get_user(request)
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Acesso negado")
    return user


async def _verify_visitor_session(
    db,
    session_id: str,
    visitor_token: Optional[str],
    auth_user: Optional[dict] = None,
) -> dict:
    """Validação estrita de isolamento de sessão para visitantes."""
    if not session_id or not visitor_token:
        raise HTTPException(status_code=403, detail="Sessão de chat inválida ou token ausente")
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão de chat não encontrada")
    expected_token = str(sess.get("visitor_token") or "")
    if not expected_token or not hmac.compare_digest(expected_token, str(visitor_token)):
        raise HTTPException(status_code=403, detail="Token de sessão de chat inválido")
    # Se a sessão está vinculada a um user_id e há outro usuário autenticado, bloqueia imediatamente!
    sess_uid = sess.get("user_id")
    if sess_uid and auth_user and auth_user.get("user_id") != sess_uid:
        raise HTTPException(status_code=403, detail="Esta conversa pertence a outra conta")
    return sess


# ==================== PRESENCE & QUEUE ENGINE ====================

async def _get_fresh_online_agents(db, only_available_status: bool = False) -> List[dict]:
    cutoff = (_now() - timedelta(seconds=HEARTBEAT_TTL_SECONDS)).isoformat()
    statuses = ["online"] if only_available_status else ["online", "busy"]
    presences = await db.chat_agents_presence.find(
        {"status": {"$in": statuses}, "last_heartbeat_at": {"$gte": cutoff}},
        {"_id": 0},
    ).to_list(200)
    if not presences:
        return []
    agent_ids = [p["agent_id"] for p in presences]
    users_cursor = db.users.find(
        {"user_id": {"$in": agent_ids}, "status": {"$ne": "inactive"}},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1, "access_level": 1, "is_chat_agent": 1},
    )
    valid_users = {u["user_id"]: u for u in await users_cursor.to_list(200) if _is_chat_agent_user(u)}
    result = []
    for p in presences:
        u = valid_users.get(p["agent_id"])
        if not u:
            continue
        active_count = await db.chat_sessions.count_documents({
            "assigned_agent_id": p["agent_id"],
            "status": "active",
        })
        max_c = max(1, min(20, int(p.get("max_concurrent") or DEFAULT_MAX_CONCURRENT)))
        result.append({
            **p,
            "agent_name": u.get("name") or p.get("agent_name") or "Atendente",
            "agent_email": u.get("email") or p.get("agent_email"),
            "active_chats": active_count,
            "max_concurrent": max_c,
            "has_slot": p.get("status") == "online" and active_count < max_c,
        })
    return result


async def _find_best_available_agent(db, exclude_agent_id: Optional[str] = None) -> Optional[dict]:
    """Escolhe o atendente online disponível com menor número de chats ativos (desempate por round-robin)."""
    agents = await _get_fresh_online_agents(db, only_available_status=True)
    candidates = [
        a for a in agents
        if a["has_slot"] and (not exclude_agent_id or a["agent_id"] != exclude_agent_id)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda a: (a["active_chats"], a.get("last_assigned_at") or ""))
    return candidates[0]


async def _compute_queue_position(db, session_id: str) -> int:
    queued = await db.chat_sessions.find(
        {"status": "queued"},
        {"_id": 0, "session_id": 1},
    ).sort("created_at", 1).to_list(500)
    for idx, q in enumerate(queued, start=1):
        if q["session_id"] == session_id:
            return idx
    return 0


async def _append_message(
    db,
    session_id: str,
    sender_type: str,  # visitor | agent | system
    content: str,
    sender_id: Optional[str] = None,
    sender_name: Optional[str] = None,
) -> dict:
    now = _now_iso()
    sess_updated = await db.chat_sessions.find_one_and_update(
        {"session_id": session_id},
        {"$inc": {"message_seq": 1}, "$set": {"last_message_at": now, "updated_at": now}},
        return_document=True,
        projection={"_id": 0, "message_seq": 1},
    )
    seq = int((sess_updated or {}).get("message_seq") or 1)
    msg = {
        "message_id": _gen_id("cmsg_"),
        "session_id": session_id,
        "seq": seq,
        "sender_type": sender_type,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "content": content.strip(),
        "created_at": now,
    }
    await db.chat_messages.insert_one(dict(msg))
    return msg


async def _dispatch_queued_sessions(db) -> int:
    """Distribui automaticamente sessões na fila para atendentes online com vaga."""
    assigned_count = 0
    for _ in range(25):
        best = await _find_best_available_agent(db)
        if not best:
            break
        now = _now_iso()
        # Atômico: pega o mais antigo na fila e atribui somente se ainda estiver 'queued'
        claimed = await db.chat_sessions.find_one_and_update(
            {"status": "queued"},
            {
                "$set": {
                    "status": "active",
                    "assigned_agent_id": best["agent_id"],
                    "assigned_agent_name": best["agent_name"],
                    "assigned_at": now,
                    "updated_at": now,
                }
            },
            sort=[("created_at", 1)],
            return_document=True,
        )
        if not claimed:
            break
        assigned_count += 1
        await db.chat_agents_presence.update_one(
            {"agent_id": best["agent_id"]},
            {"$set": {"last_assigned_at": now, "updated_at": now}},
        )
        sys_msg = await _append_message(
            db,
            claimed["session_id"],
            "system",
            f"Você foi conectado com {best['agent_name']}. Como podemos ajudar?",
            sender_name="Sistema",
        )
        safe_session = _sanitize_session_for_staff(claimed)
        await ws_hub.send_to_visitor(claimed["session_id"], {
            "type": "session_assigned",
            "session": _sanitize_session_for_visitor(claimed),
            "message": sys_msg,
        })
        await ws_hub.send_to_agent(best["agent_id"], {
            "type": "session_assigned",
            "session": safe_session,
            "message": sys_msg,
        })
        await ws_hub.broadcast_to_all_agents({"type": "queue_updated"})
    return assigned_count


# ==================== REQUEST SCHEMAS ====================

class StartChatBody(BaseModel):
    visitor_name: Optional[str] = None
    visitor_email: Optional[str] = None
    visitor_phone: Optional[str] = None
    initial_message: Optional[str] = None
    current_page: Optional[str] = None


class SendMessageBody(BaseModel):
    content: str


class RateChatBody(BaseModel):
    rating: int
    comment: Optional[str] = None


class AgentStatusBody(BaseModel):
    status: str  # online | busy | offline
    max_concurrent: Optional[int] = None


class TransferChatBody(BaseModel):
    target_agent_id: str


# ==================== PUBLIC / VISITOR ENDPOINTS ====================

@router.get("/availability")
async def chat_availability(request: Request):
    """Indica se existe pelo menos 1 atendente online no momento (para alternar Chat vs WhatsApp)."""
    db = request.app.db
    online_agents = await _get_fresh_online_agents(db, only_available_status=False)
    available_agents = [a for a in online_agents if a["has_slot"]]
    return {
        "chat_online": len(online_agents) > 0,
        "online_agents_count": len(online_agents),
        "available_agents_count": len(available_agents),
    }


@router.post("/sessions/start")
async def start_chat_session(request: Request, body: StartChatBody):
    db = request.app.db
    get_opt = _deps.get("get_optional_user")
    auth_user = await get_opt(request) if get_opt else None

    online_agents = await _get_fresh_online_agents(db, only_available_status=False)
    if not online_agents:
        raise HTTPException(
            status_code=503,
            detail="Nenhum atendente online no momento. Utilize nosso atendimento pelo WhatsApp.",
        )

    v_name = (body.visitor_name or (auth_user.get("name") if auth_user else "") or "Visitante").strip()[:120]
    v_email = ((body.visitor_email or (auth_user.get("email") if auth_user else "") or "").strip().lower() or None)
    v_phone = ((body.visitor_phone or (auth_user.get("phone") if auth_user else "") or "").strip() or None)

    forwarded = request.headers.get("x-forwarded-for") or ""
    ip_addr = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "")
    ua = (request.headers.get("user-agent") or "")[:300]

    best = await _find_best_available_agent(db)
    now = _now_iso()
    session_id = _gen_id("chat_")
    visitor_token = secrets.token_urlsafe(32)

    status = "active" if best else "queued"
    session_doc = {
        "session_id": session_id,
        "visitor_token": visitor_token,
        "status": status,
        "user_id": auth_user.get("user_id") if auth_user else None,
        "visitor_name": v_name,
        "visitor_email": v_email,
        "visitor_phone": v_phone,
        "current_page": (body.current_page or "")[:200] or None,
        "ip_address": ip_addr or None,
        "user_agent": ua or None,
        "assigned_agent_id": best["agent_id"] if best else None,
        "assigned_agent_name": best["agent_name"] if best else None,
        "assigned_at": now if best else None,
        "first_response_at": None,
        "closed_at": None,
        "closed_by": None,
        "rating": None,
        "rating_comment": None,
        "message_seq": 0,
        "unread_by_agent": 0,
        "created_at": now,
        "last_message_at": now,
        "updated_at": now,
    }
    await db.chat_sessions.insert_one(dict(session_doc))

    messages = []
    if best:
        await db.chat_agents_presence.update_one(
            {"agent_id": best["agent_id"]},
            {"$set": {"last_assigned_at": now, "updated_at": now}},
        )
        m_sys = await _append_message(
            db, session_id, "system",
            f"Olá {v_name}! Você está sendo atendido por {best['agent_name']}.",
            sender_name="Sistema",
        )
        messages.append(m_sys)
    else:
        qpos = await _compute_queue_position(db, session_id)
        session_doc["queue_position"] = qpos
        m_sys = await _append_message(
            db, session_id, "system",
            f"Olá {v_name}! Todos os nossos atendentes estão em atendimento no momento. "
            f"Você está na posição #{qpos} da fila e será conectado automaticamente assim que um atendente ficar livre.",
            sender_name="Sistema",
        )
        messages.append(m_sys)

    if body.initial_message and body.initial_message.strip():
        m_init = await _append_message(
            db, session_id, "visitor",
            body.initial_message.strip()[:2000],
            sender_id=session_doc["user_id"],
            sender_name=v_name,
        )
        messages.append(m_init)
        await db.chat_sessions.update_one({"session_id": session_id}, {"$inc": {"unread_by_agent": 1}})

    safe_staff = _sanitize_session_for_staff(session_doc)
    if best:
        await ws_hub.send_to_agent(best["agent_id"], {
            "type": "new_session",
            "session": safe_staff,
            "messages": messages,
        })
    else:
        await ws_hub.broadcast_to_all_agents({
            "type": "queue_updated",
            "session": safe_staff,
        })

    return {
        "session_id": session_id,
        "visitor_token": visitor_token,
        "session": _sanitize_session_for_visitor(session_doc),
        "messages": messages,
    }


@router.get("/sessions/{session_id}")
async def get_visitor_chat_session(
    session_id: str,
    request: Request,
    after_seq: int = Query(0, ge=0),
    x_chat_token: Optional[str] = Header(None, alias="X-Chat-Token"),
):
    db = request.app.db
    get_opt = _deps.get("get_optional_user")
    auth_user = await get_opt(request) if get_opt else None
    sess = await _verify_visitor_session(db, session_id, x_chat_token, auth_user)
    if sess.get("status") == "queued":
        sess["queue_position"] = await _compute_queue_position(db, session_id)
    q = {"session_id": session_id}
    if after_seq > 0:
        q["seq"] = {"$gt": after_seq}
    msgs = await db.chat_messages.find(q, {"_id": 0}).sort("seq", 1).to_list(300)
    return {
        "session": _sanitize_session_for_visitor(sess),
        "messages": msgs,
    }


@router.post("/sessions/{session_id}/messages")
async def visitor_send_message(
    session_id: str,
    body: SendMessageBody,
    request: Request,
    x_chat_token: Optional[str] = Header(None, alias="X-Chat-Token"),
):
    db = request.app.db
    get_opt = _deps.get("get_optional_user")
    auth_user = await get_opt(request) if get_opt else None
    sess = await _verify_visitor_session(db, session_id, x_chat_token, auth_user)
    if sess.get("status") == "closed":
        raise HTTPException(status_code=400, detail="Este atendimento já foi encerrado")
    content = (body.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    if len(content) > 2000:
        content = content[:2000]

    msg = await _append_message(
        db, session_id, "visitor", content,
        sender_id=sess.get("user_id"),
        sender_name=sess.get("visitor_name") or "Visitante",
    )
    await db.chat_sessions.update_one({"session_id": session_id}, {"$inc": {"unread_by_agent": 1}})

    payload = {"type": "new_message", "session_id": session_id, "message": msg}
    await ws_hub.send_to_visitor(session_id, payload)
    if sess.get("assigned_agent_id"):
        await ws_hub.send_to_agent(sess["assigned_agent_id"], payload)
    else:
        await ws_hub.broadcast_to_all_agents(payload)
    return {"ok": True, "message": msg}


@router.post("/sessions/{session_id}/close")
async def visitor_close_session(
    session_id: str,
    request: Request,
    x_chat_token: Optional[str] = Header(None, alias="X-Chat-Token"),
):
    db = request.app.db
    get_opt = _deps.get("get_optional_user")
    auth_user = await get_opt(request) if get_opt else None
    sess = await _verify_visitor_session(db, session_id, x_chat_token, auth_user)
    if sess.get("status") != "closed":
        now = _now_iso()
        await db.chat_sessions.update_one(
            {"session_id": session_id},
            {"$set": {"status": "closed", "closed_at": now, "closed_by": "visitor", "updated_at": now}},
        )
        sys_msg = await _append_message(db, session_id, "system", "Atendimento encerrado pelo cliente.", sender_name="Sistema")
        ev = {"type": "session_closed", "session_id": session_id, "closed_by": "visitor", "message": sys_msg}
        await ws_hub.send_to_visitor(session_id, ev)
        if sess.get("assigned_agent_id"):
            await ws_hub.send_to_agent(sess["assigned_agent_id"], ev)
        # Libera vaga do atendente -> puxa próximo da fila automaticamente!
        await _dispatch_queued_sessions(db)
    updated = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    return {"ok": True, "session": _sanitize_session_for_visitor(updated)}


@router.post("/sessions/{session_id}/rate")
async def visitor_rate_session(
    session_id: str,
    body: RateChatBody,
    request: Request,
    x_chat_token: Optional[str] = Header(None, alias="X-Chat-Token"),
):
    db = request.app.db
    get_opt = _deps.get("get_optional_user")
    auth_user = await get_opt(request) if get_opt else None
    await _verify_visitor_session(db, session_id, x_chat_token, auth_user)
    rating = max(1, min(5, int(body.rating)))
    comment = (body.comment or "").strip()[:500] or None
    await db.chat_sessions.update_one(
        {"session_id": session_id},
        {"$set": {"rating": rating, "rating_comment": comment, "updated_at": _now_iso()}},
    )
    return {"ok": True, "rating": rating}


# ==================== AGENT (ATENDENTE) ENDPOINTS ====================

@router.post("/agent/status")
async def agent_set_status(request: Request, body: AgentStatusBody, agent: dict = Depends(_require_chat_agent)):
    db = request.app.db
    status = (body.status or "offline").strip().lower()
    if status not in ("online", "busy", "offline"):
        raise HTTPException(status_code=400, detail="Status inválido (use online, busy ou offline)")
    now = _now_iso()
    existing = await db.chat_agents_presence.find_one({"agent_id": agent["user_id"]}, {"_id": 0})
    max_c = (
        max(1, min(20, int(body.max_concurrent)))
        if body.max_concurrent is not None
        else int((existing or {}).get("max_concurrent") or DEFAULT_MAX_CONCURRENT)
    )
    doc = {
        "agent_id": agent["user_id"],
        "agent_name": agent.get("name") or agent.get("email"),
        "agent_email": agent.get("email"),
        "status": status,
        "max_concurrent": max_c,
        "last_heartbeat_at": now,
        "updated_at": now,
    }
    await db.chat_agents_presence.update_one(
        {"agent_id": agent["user_id"]},
        {"$set": doc, "$setOnInsert": {"last_assigned_at": ""}},
        upsert=True,
    )
    dispatched = 0
    if status == "online":
        dispatched = await _dispatch_queued_sessions(db)
    return {"ok": True, "presence": doc, "dispatched_from_queue": dispatched}


@router.post("/agent/heartbeat")
async def agent_heartbeat(request: Request, agent: dict = Depends(_require_chat_agent)):
    db = request.app.db
    now = _now_iso()
    existing = await db.chat_agents_presence.find_one({"agent_id": agent["user_id"]}, {"_id": 0})
    if not existing or existing.get("status") == "offline":
        return {"ok": True, "status": "offline", "dispatched_from_queue": 0}
    await db.chat_agents_presence.update_one(
        {"agent_id": agent["user_id"]},
        {"$set": {"last_heartbeat_at": now, "updated_at": now}},
    )
    dispatched = 0
    if existing.get("status") == "online":
        dispatched = await _dispatch_queued_sessions(db)
    return {"ok": True, "status": existing.get("status"), "dispatched_from_queue": dispatched}


@router.get("/agent/sessions")
async def agent_list_sessions(request: Request, agent: dict = Depends(_require_chat_agent)):
    db = request.app.db
    aid = agent["user_id"]
    presence = await db.chat_agents_presence.find_one({"agent_id": aid}, {"_id": 0})
    active_raw = await db.chat_sessions.find(
        {"assigned_agent_id": aid, "status": "active"},
        {"_id": 0, "visitor_token": 0},
    ).sort("last_message_at", -1).to_list(50)
    queued_raw = await db.chat_sessions.find(
        {"status": "queued"},
        {"_id": 0, "visitor_token": 0},
    ).sort("created_at", 1).to_list(100)
    recent_closed = await db.chat_sessions.find(
        {"assigned_agent_id": aid, "status": "closed"},
        {"_id": 0, "visitor_token": 0},
    ).sort("closed_at", -1).to_list(20)
    online_agents = await _get_fresh_online_agents(db, only_available_status=False)
    for idx, q in enumerate(queued_raw, start=1):
        q["queue_position"] = idx
    return {
        "presence": presence or {"agent_id": aid, "status": "offline", "max_concurrent": DEFAULT_MAX_CONCURRENT},
        "active": active_raw,
        "queued": queued_raw,
        "recent_closed": recent_closed,
        "online_agents": [
            {
                "agent_id": a["agent_id"],
                "agent_name": a["agent_name"],
                "status": a["status"],
                "active_chats": a["active_chats"],
                "max_concurrent": a["max_concurrent"],
            }
            for a in online_agents
        ],
    }


@router.get("/agent/sessions/{session_id}")
async def agent_get_session_detail(
    session_id: str,
    request: Request,
    after_seq: int = Query(0, ge=0),
    agent: dict = Depends(_require_chat_agent),
):
    db = request.app.db
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0, "visitor_token": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada")
    is_admin = _deps.get("is_admin_level")
    # Atendente só pode abrir sessões atribuídas a ele ou na fila (admin pode ver qualquer uma)
    if sess.get("assigned_agent_id") != agent["user_id"] and sess.get("status") != "queued" and not (is_admin and is_admin(agent)):
        raise HTTPException(status_code=403, detail="Esta conversa pertence a outro atendente")

    if sess.get("assigned_agent_id") == agent["user_id"] and sess.get("unread_by_agent", 0) > 0:
        await db.chat_sessions.update_one({"session_id": session_id}, {"$set": {"unread_by_agent": 0}})
        sess["unread_by_agent"] = 0

    q = {"session_id": session_id}
    if after_seq > 0:
        q["seq"] = {"$gt": after_seq}
    msgs = await db.chat_messages.find(q, {"_id": 0}).sort("seq", 1).to_list(400)

    # Contexto enriquecido do cliente (pedidos recentes se logado/e-mail encontrado)
    customer_context = None
    uid = sess.get("user_id")
    if not uid and sess.get("visitor_email"):
        u = await db.users.find_one({"email": sess["visitor_email"]}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "phone": 1, "cpf": 1})
        if u:
            uid = u["user_id"]
    if uid:
        u = await db.users.find_one({"user_id": uid}, {"_id": 0, "user_id": 1, "name": 1, "email": 1, "phone": 1, "cpf": 1, "created_at": 1})
        recent_orders = await db.orders.find(
            {"user_id": uid},
            {"_id": 0, "order_id": 1, "total": 1, "payment_status": 1, "order_status": 1, "created_at": 1},
        ).sort("created_at", -1).to_list(5)
        customer_context = {"user": u, "recent_orders": recent_orders}

    return {"session": sess, "messages": msgs, "customer_context": customer_context}


@router.post("/agent/sessions/{session_id}/claim")
async def agent_claim_queued_session(session_id: str, request: Request, agent: dict = Depends(_require_chat_agent)):
    db = request.app.db
    now = _now_iso()
    claimed = await db.chat_sessions.find_one_and_update(
        {"session_id": session_id, "status": "queued"},
        {
            "$set": {
                "status": "active",
                "assigned_agent_id": agent["user_id"],
                "assigned_agent_name": agent.get("name") or agent.get("email"),
                "assigned_at": now,
                "updated_at": now,
            }
        },
        return_document=True,
    )
    if not claimed:
        raise HTTPException(status_code=409, detail="Esta conversa já foi assumida por outro atendente ou encerrada")
    await db.chat_agents_presence.update_one(
        {"agent_id": agent["user_id"]},
        {"$set": {"last_assigned_at": now, "updated_at": now}},
    )
    sys_msg = await _append_message(
        db, session_id, "system",
        f"Você foi conectado com {agent.get('name') or 'nosso atendente'}.",
        sender_name="Sistema",
    )
    await ws_hub.send_to_visitor(session_id, {
        "type": "session_assigned",
        "session": _sanitize_session_for_visitor(claimed),
        "message": sys_msg,
    })
    await ws_hub.broadcast_to_all_agents({"type": "queue_updated"})
    return {"ok": True, "session": _sanitize_session_for_staff(claimed), "message": sys_msg}


@router.post("/agent/sessions/{session_id}/messages")
async def agent_send_message(
    session_id: str,
    body: SendMessageBody,
    request: Request,
    agent: dict = Depends(_require_chat_agent),
):
    db = request.app.db
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada")
    if sess.get("status") == "closed":
        raise HTTPException(status_code=400, detail="Sessão já encerrada")
    is_admin = _deps.get("is_admin_level")
    if sess.get("assigned_agent_id") != agent["user_id"] and not (is_admin and is_admin(agent)):
        raise HTTPException(status_code=403, detail="Você não é o atendente responsável por esta conversa")

    content = (body.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Mensagem vazia")
    if len(content) > 2000:
        content = content[:2000]

    msg = await _append_message(
        db, session_id, "agent", content,
        sender_id=agent["user_id"],
        sender_name=agent.get("name") or agent.get("email"),
    )
    updates: Dict[str, Any] = {"unread_by_agent": 0, "updated_at": _now_iso()}
    if not sess.get("first_response_at"):
        updates["first_response_at"] = msg["created_at"]
    await db.chat_sessions.update_one({"session_id": session_id}, {"$set": updates})

    payload = {"type": "new_message", "session_id": session_id, "message": msg}
    await ws_hub.send_to_visitor(session_id, payload)
    await ws_hub.send_to_agent(agent["user_id"], payload)
    return {"ok": True, "message": msg}


@router.post("/agent/sessions/{session_id}/transfer")
async def agent_transfer_session(
    session_id: str,
    body: TransferChatBody,
    request: Request,
    agent: dict = Depends(_require_chat_agent),
):
    db = request.app.db
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not sess or sess.get("status") == "closed":
        raise HTTPException(status_code=404, detail="Sessão ativa não encontrada")
    target = await db.users.find_one({"user_id": body.target_agent_id}, {"_id": 0})
    if not target or not _is_chat_agent_user(target):
        raise HTTPException(status_code=404, detail="Atendente de destino não encontrado")
    now = _now_iso()
    target_name = target.get("name") or target.get("email")
    await db.chat_sessions.update_one(
        {"session_id": session_id},
        {
            "$set": {
                "status": "active",
                "assigned_agent_id": target["user_id"],
                "assigned_agent_name": target_name,
                "assigned_at": now,
                "updated_at": now,
            }
        },
    )
    sys_msg = await _append_message(
        db, session_id, "system",
        f"Atendimento transferido para {target_name}.",
        sender_name="Sistema",
    )
    updated = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    await ws_hub.send_to_visitor(session_id, {
        "type": "session_assigned",
        "session": _sanitize_session_for_visitor(updated),
        "message": sys_msg,
    })
    await ws_hub.send_to_agent(target["user_id"], {
        "type": "new_session",
        "session": _sanitize_session_for_staff(updated),
        "message": sys_msg,
    })
    await _dispatch_queued_sessions(db)
    return {"ok": True, "session": _sanitize_session_for_staff(updated)}


@router.post("/agent/sessions/{session_id}/close")
async def agent_close_session(session_id: str, request: Request, agent: dict = Depends(_require_chat_agent)):
    db = request.app.db
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Sessão não encontrada")
    is_admin = _deps.get("is_admin_level")
    if sess.get("assigned_agent_id") != agent["user_id"] and not (is_admin and is_admin(agent)):
        raise HTTPException(status_code=403, detail="Apenas o atendente responsável ou admin pode encerrar")
    if sess.get("status") != "closed":
        now = _now_iso()
        await db.chat_sessions.update_one(
            {"session_id": session_id},
            {"$set": {"status": "closed", "closed_at": now, "closed_by": "agent", "updated_at": now}},
        )
        sys_msg = await _append_message(
            db, session_id, "system",
            f"Atendimento encerrado por {agent.get('name') or 'Atendente'}. Obrigado pelo contato!",
            sender_name="Sistema",
        )
        ev = {"type": "session_closed", "session_id": session_id, "closed_by": "agent", "message": sys_msg}
        await ws_hub.send_to_visitor(session_id, ev)
        await ws_hub.send_to_agent(agent["user_id"], ev)
        # Auto-distribui próximo da fila imediatamente!
        await _dispatch_queued_sessions(db)
    updated = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0, "visitor_token": 0})
    return {"ok": True, "session": updated}


# ==================== WEBSOCKETS (REAL-TIME) ====================

@router.websocket("/ws/{session_id}")
async def visitor_websocket(ws: WebSocket, session_id: str, token: str = Query("")):
    db = ws.app.db
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0})
    expected = str((sess or {}).get("visitor_token") or "")
    if not sess or not token or not expected or not hmac.compare_digest(expected, str(token)):
        await ws.close(code=4403)
        return
    await ws_hub.connect_visitor(session_id, ws)
    try:
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        ws_hub.disconnect_visitor(session_id, ws)
    except Exception:
        ws_hub.disconnect_visitor(session_id, ws)


@router.websocket("/ws-agent")
async def agent_websocket(ws: WebSocket, token: str = Query("")):
    db = ws.app.db
    jwt_secret = _deps.get("jwt_secret")
    jwt_algo = _deps.get("jwt_algorithm", "HS256")
    if not token or not jwt_secret:
        await ws.close(code=4403)
        return
    try:
        payload = jwt.decode(token, jwt_secret, algorithms=[jwt_algo])
        uid = payload.get("sub")
        user = await db.users.find_one({"user_id": uid}, {"_id": 0, "password_hash": 0}) if uid else None
    except Exception:
        user = None
    if not user or not _is_chat_agent_user(user):
        await ws.close(code=4403)
        return
    aid = user["user_id"]
    await ws_hub.connect_agent(aid, ws)
    try:
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        ws_hub.disconnect_agent(aid, ws)
    except Exception:
        ws_hub.disconnect_agent(aid, ws)


# ==================== ADMIN MONITORING & ANALYTICS ====================

@admin_router.get("/monitor")
async def admin_chat_monitor(
    request: Request,
    status: str = "all",
    agent_id: Optional[str] = None,
    search: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    user: dict = Depends(_require_admin_user),
):
    db = request.app.db
    since_iso = (_now() - timedelta(days=days)).isoformat()

    # 1. KPIs gerais no período
    period_sessions = await db.chat_sessions.find(
        {"created_at": {"$gte": since_iso}},
        {"_id": 0, "visitor_token": 0},
    ).to_list(5000)

    total_period = len(period_sessions)
    active_now = await db.chat_sessions.count_documents({"status": "active"})
    queued_now = await db.chat_sessions.count_documents({"status": "queued"})
    closed_period = sum(1 for s in period_sessions if s.get("status") == "closed")

    frt_vals = []
    dur_vals = []
    ratings = []
    per_agent: Dict[str, dict] = {}

    for s in period_sessions:
        c_dt = _parse_iso(s.get("created_at"))
        a_dt = _parse_iso(s.get("assigned_at")) or c_dt
        fr_dt = _parse_iso(s.get("first_response_at"))
        cl_dt = _parse_iso(s.get("closed_at"))
        frt = max(0, int((fr_dt - a_dt).total_seconds())) if (fr_dt and a_dt) else None
        dur = max(0, int((cl_dt - c_dt).total_seconds())) if (cl_dt and c_dt) else None
        if frt is not None:
            frt_vals.append(frt)
        if dur is not None:
            dur_vals.append(dur)
        if s.get("rating") is not None:
            ratings.append(int(s["rating"]))

        aid = s.get("assigned_agent_id")
        if aid:
            st = per_agent.setdefault(aid, {
                "agent_id": aid,
                "agent_name": s.get("assigned_agent_name") or aid,
                "total": 0,
                "closed": 0,
                "active": 0,
                "frt_list": [],
                "dur_list": [],
                "ratings": [],
            })
            st["total"] += 1
            if s.get("status") == "closed":
                st["closed"] += 1
            elif s.get("status") == "active":
                st["active"] += 1
            if frt is not None:
                st["frt_list"].append(frt)
            if dur is not None:
                st["dur_list"].append(dur)
            if s.get("rating") is not None:
                st["ratings"].append(int(s["rating"]))

    # 2. Lista de atendentes (todos marcados is_chat_agent ou com presença/sessões)
    online_agents = await _get_fresh_online_agents(db, only_available_status=False)
    online_map = {a["agent_id"]: a for a in online_agents}
    flagged_users = await db.users.find(
        {"$or": [{"is_chat_agent": True}, {"user_id": {"$in": list(per_agent.keys()) + list(online_map.keys())}}]},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1, "is_chat_agent": 1},
    ).to_list(200)

    agents_board = []
    for u in flagged_users:
        aid = u["user_id"]
        on = online_map.get(aid)
        st = per_agent.get(aid) or {}
        frt_l = st.get("frt_list") or []
        dur_l = st.get("dur_list") or []
        rat_l = st.get("ratings") or []
        agents_board.append({
            "agent_id": aid,
            "name": u.get("name") or u.get("email"),
            "email": u.get("email"),
            "role": u.get("role"),
            "is_chat_agent": bool(u.get("is_chat_agent")),
            "live_status": on["status"] if on else "offline",
            "active_chats": on["active_chats"] if on else st.get("active", 0),
            "max_concurrent": on["max_concurrent"] if on else DEFAULT_MAX_CONCURRENT,
            "total_period": st.get("total", 0),
            "closed_period": st.get("closed", 0),
            "avg_first_response_sec": round(sum(frt_l) / len(frt_l)) if frt_l else None,
            "avg_duration_sec": round(sum(dur_l) / len(dur_l)) if dur_l else None,
            "avg_rating": round(sum(rat_l) / len(rat_l), 2) if rat_l else None,
            "ratings_count": len(rat_l),
        })
    agents_board.sort(key=lambda x: (0 if x["live_status"] == "online" else (1 if x["live_status"] == "busy" else 2), -x["total_period"]))

    # 3. Histórico paginado com filtros
    query: Dict[str, Any] = {}
    if status and status != "all":
        query["status"] = status
    if agent_id:
        query["assigned_agent_id"] = agent_id
    if search and search.strip():
        rx = {"$regex": search.strip(), "$options": "i"}
        query["$or"] = [
            {"visitor_name": rx},
            {"visitor_email": rx},
            {"visitor_phone": rx},
            {"assigned_agent_name": rx},
            {"session_id": rx},
        ]

    total_filtered = await db.chat_sessions.count_documents(query)
    skip = (page - 1) * limit
    sessions_page = await db.chat_sessions.find(
        query,
        {"_id": 0, "visitor_token": 0},
    ).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)

    # Enriquecer com contagem de mensagens e métricas de tempo
    for s in sessions_page:
        c_dt = _parse_iso(s.get("created_at"))
        a_dt = _parse_iso(s.get("assigned_at")) or c_dt
        fr_dt = _parse_iso(s.get("first_response_at"))
        cl_dt = _parse_iso(s.get("closed_at"))
        s["first_response_sec"] = max(0, int((fr_dt - a_dt).total_seconds())) if (fr_dt and a_dt) else None
        s["duration_sec"] = max(0, int((cl_dt - c_dt).total_seconds())) if (cl_dt and c_dt) else None
        s["messages_count"] = int(s.get("message_seq") or 0)

    return {
        "kpis": {
            "total_period": total_period,
            "active_now": active_now,
            "queued_now": queued_now,
            "closed_period": closed_period,
            "online_agents_count": len(online_agents),
            "avg_first_response_sec": round(sum(frt_vals) / len(frt_vals)) if frt_vals else None,
            "avg_duration_sec": round(sum(dur_vals) / len(dur_vals)) if dur_vals else None,
            "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "ratings_count": len(ratings),
            "days": days,
        },
        "agents": agents_board,
        "sessions": sessions_page,
        "total": total_filtered,
        "page": page,
        "pages": max(1, (total_filtered + limit - 1) // limit),
    }


@admin_router.get("/sessions/{session_id}")
async def admin_chat_session_detail(session_id: str, request: Request, user: dict = Depends(_require_admin_user)):
    db = request.app.db
    sess = await db.chat_sessions.find_one({"session_id": session_id}, {"_id": 0, "visitor_token": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Atendimento não encontrado")
    msgs = await db.chat_messages.find({"session_id": session_id}, {"_id": 0}).sort("seq", 1).to_list(1000)

    customer_info = None
    if sess.get("user_id"):
        customer_info = await db.users.find_one(
            {"user_id": sess["user_id"]},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "phone": 1, "cpf": 1, "created_at": 1},
        )
    agent_info = None
    if sess.get("assigned_agent_id"):
        agent_info = await db.users.find_one(
            {"user_id": sess["assigned_agent_id"]},
            {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1},
        )

    c_dt = _parse_iso(sess.get("created_at"))
    a_dt = _parse_iso(sess.get("assigned_at")) or c_dt
    fr_dt = _parse_iso(sess.get("first_response_at"))
    cl_dt = _parse_iso(sess.get("closed_at"))
    sess["wait_sec"] = max(0, int((a_dt - c_dt).total_seconds())) if (a_dt and c_dt) else 0
    sess["first_response_sec"] = max(0, int((fr_dt - a_dt).total_seconds())) if (fr_dt and a_dt) else None
    sess["duration_sec"] = max(0, int((cl_dt - c_dt).total_seconds())) if (cl_dt and c_dt) else None

    return {
        "session": sess,
        "messages": msgs,
        "customer": customer_info,
        "agent": agent_info,
    }


def register_chat_routes(app, deps: Dict[str, Any]):
    _deps["get_current_user"] = deps["get_current_user"]
    _deps["get_optional_user"] = deps["get_optional_user"]
    _deps["is_admin_level"] = deps["is_admin_level"]
    _deps["jwt_secret"] = deps["jwt_secret"]
    _deps["jwt_algorithm"] = deps.get("jwt_algorithm", "HS256")
    app.include_router(router)
    app.include_router(admin_router)
