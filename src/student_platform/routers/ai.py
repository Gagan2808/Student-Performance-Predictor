"""AI Brain routes (``/api/ai``): an add-on next to the existing API, which it does not change.

* Uses the platform's existing login (``require_user``), CSRF check and rate limiter as they are.
* Reads only the logged-in student's own data, and only their latest prediction when they allow it.
* Writes only to the new ``ai_*`` tables. The AI model has no tools, so it cannot change anything itself.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ai_brain import Brain, NotConfiguredError, ProviderError, load_config
from ai_brain.brain import MAX_HISTORY_MESSAGES, MAX_MESSAGE_CHARS

from .. import ml_service
from ..ai_models import AiConversation, AiMemory, AiMessage, AiPreference
from ..db import get_db
from ..deps import require_user
from ..models import Prediction, User
from ..security import limiter

log = logging.getLogger("student_platform.ai")
router = APIRouter(prefix="/api/ai", tags=["ai-brain"])

MAX_MEMORIES = 50
MAX_CONVERSATIONS = 200
REMEMBER_PREFIX = "/remember"


@lru_cache(maxsize=1)
def get_brain() -> Brain:
    return Brain(load_config())


def reset_brain() -> None:
    get_brain.cache_clear()


# ------------------------------------------------------------------------------------------------- schemas
class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_MESSAGE_CHARS * 2)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation_id: int | None = None
    # Used only while memory is off: the browser keeps the current chat and sends its recent messages.
    history: list[HistoryItem] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES * 2)

    @field_validator("message")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Please type a message.")
        return v


class PreferencesIn(BaseModel):
    memory_enabled: bool | None = None
    share_predictions: bool | None = None
    language: Literal["auto", "en", "hi", "hinglish"] | None = None

    model_config = {"extra": "forbid"}


class MemoryIn(BaseModel):
    kind: Literal["preference", "instruction", "note"] = "note"
    content: str = Field(min_length=1, max_length=500)

    @field_validator("content")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Please write what to remember.")
        return v


# ------------------------------------------------------------------------------------------------- helpers
def _prefs(db: Session, user: User) -> AiPreference:
    prefs = db.get(AiPreference, user.id)
    if prefs is None:
        prefs = AiPreference(user_id=user.id, memory_enabled=False, share_predictions=False, language="auto")
    return prefs


def _prefs_out(prefs: AiPreference) -> dict:
    return {
        "memory_enabled": bool(prefs.memory_enabled),
        "share_predictions": bool(prefs.share_predictions),
        "language": prefs.language or "auto",
    }


def _memories(db: Session, user: User) -> list[AiMemory]:
    return db.query(AiMemory).filter(AiMemory.user_id == user.id).order_by(AiMemory.id).all()


def _memory_out(m: AiMemory) -> dict:
    return {"id": m.id, "kind": m.kind, "content": m.content, "created_at": m.created_at.isoformat()}


def _own_conversation(db: Session, user: User, conversation_id: int) -> AiConversation:
    conv = db.get(AiConversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    return conv


def _student_context(db: Session, user: User) -> str:
    """The student's latest prediction and what would help most (read-only)."""
    latest = db.query(Prediction).filter(Prediction.user_id == user.id).order_by(Prediction.created_at.desc()).first()
    if latest is None:
        return "The student hasn't made a prediction yet."
    lines = [
        f"Predicted final score {latest.predicted_score:.1f}/100, grade {latest.predicted_grade}, "
        f"chance of passing {latest.pass_probability * 100:.0f}% (made {latest.created_at:%d %b %Y}).",
        "Inputs: " + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in latest.inputs.items()) + ".",
    ]
    try:
        gains = sorted(ml_service.what_if_analysis(latest.inputs), key=lambda r: r["score_change"], reverse=True)
        helpful = [r for r in gains if r["score_change"] > 0.05][:3]
        if helpful:
            lines.append(
                "The platform's model says these changes would raise the score most: "
                + "; ".join(
                    f"{r['label']} from {r['from']:g} to {r['to']:g}: +{r['score_change']:.1f} points" for r in helpful
                )
                + "."
            )
    except Exception:  # noqa: BLE001 - advice still works without the what-if numbers
        log.exception("What-if analysis for the AI Brain failed")
    return "\n".join(lines)


def _check_rate(user: User) -> None:
    cfg = get_brain().cfg
    if not limiter.hit(f"ai-minute:{user.id}", cfg.max_per_minute, 60):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "You're sending messages very quickly. Wait a minute.")
    if not limiter.hit(f"ai-day:{user.id}", cfg.max_per_day, 86400):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "You've reached today's AI Brain limit. Try tomorrow.")


# ------------------------------------------------------------------------------------------------- routes
@router.get("/status")
def ai_status(refresh: bool = False, user: User = Depends(require_user)):
    data = get_brain().status(refresh=refresh and user.role == "admin")
    if user.role != "admin":  # students don't need server addresses or setup details
        data = {**data, "providers": [{k: p[k] for k in ("label", "kind", "ready")} for p in data["providers"]]}
        data["setup_help"] = (
            ["The AI Brain hasn't been set up on this server yet. Please ask your administrator."]
            if not data["available"]
            else []
        )
    return data


@router.get("/settings")
def get_preferences(user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _prefs_out(_prefs(db, user))


@router.put("/settings")
def update_preferences(body: PreferencesIn, user: User = Depends(require_user), db: Session = Depends(get_db)):
    prefs = _prefs(db, user)
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(prefs, key, value)
    db.add(prefs)
    db.commit()
    return _prefs_out(prefs)


@router.get("/memories")
def list_memories(user: User = Depends(require_user), db: Session = Depends(get_db)):
    return {"items": [_memory_out(m) for m in _memories(db, user)], "limit": MAX_MEMORIES}


@router.post("/memories", status_code=status.HTTP_201_CREATED)
def add_memory(body: MemoryIn, user: User = Depends(require_user), db: Session = Depends(get_db)):
    if not _prefs(db, user).memory_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Turn on memory first to let the AI Brain remember things.")
    if db.query(AiMemory).filter(AiMemory.user_id == user.id).count() >= MAX_MEMORIES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"You can keep up to {MAX_MEMORIES} notes. Delete one first.")
    m = AiMemory(user_id=user.id, kind=body.kind, content=body.content)
    db.add(m)
    db.commit()
    return _memory_out(m)


@router.delete("/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(memory_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    m = db.get(AiMemory, memory_id)
    if m is None or m.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Note not found.")
    db.delete(m)
    db.commit()


@router.get("/conversations")
def list_conversations(page: int = Query(1, ge=1), user: User = Depends(require_user), db: Session = Depends(get_db)):
    q = db.query(AiConversation).filter(AiConversation.user_id == user.id)
    total = q.count()
    items = q.order_by(AiConversation.updated_at.desc()).offset((page - 1) * 20).limit(20).all()
    return {
        "total": total,
        "items": [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat()} for c in items],
    }


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    conv = _own_conversation(db, user, conversation_id)
    messages = db.query(AiMessage).filter(AiMessage.conversation_id == conv.id).order_by(AiMessage.id).all()
    return {
        "id": conv.id,
        "title": conv.title,
        "messages": [
            {"role": m.role, "content": m.content, "provider": m.provider, "created_at": m.created_at.isoformat()}
            for m in messages
        ],
    }


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    conv = _own_conversation(db, user, conversation_id)
    db.query(AiMessage).filter(AiMessage.conversation_id == conv.id).delete()
    db.delete(conv)
    db.commit()


@router.delete("/data", status_code=status.HTTP_204_NO_CONTENT)
def delete_all_ai_data(user: User = Depends(require_user), db: Session = Depends(get_db)):
    """Wipes this student's AI Brain data only (chats, notes, choices). Nothing else is touched."""
    ids = [c.id for c in db.query(AiConversation.id).filter(AiConversation.user_id == user.id)]
    if ids:
        db.query(AiMessage).filter(AiMessage.conversation_id.in_(ids)).delete(synchronize_session=False)
    db.query(AiConversation).filter(AiConversation.user_id == user.id).delete(synchronize_session=False)
    db.query(AiMemory).filter(AiMemory.user_id == user.id).delete(synchronize_session=False)
    db.query(AiPreference).filter(AiPreference.user_id == user.id).delete(synchronize_session=False)
    db.commit()


@router.post("/chat")
def chat(body: ChatIn, user: User = Depends(require_user), db: Session = Depends(get_db)):
    brain = get_brain()
    prefs = _prefs(db, user)
    message = body.message

    # "/remember ..." saves a note directly, without asking the model.
    if message.lower().startswith(REMEMBER_PREFIX):
        note = message[len(REMEMBER_PREFIX) :].strip(" :")
        if not note:
            reply = "Write what to remember after /remember, for example: /remember I prefer answers in Hinglish."
        elif not prefs.memory_enabled:
            reply = 'Memory is off, so I can\'t remember that. Turn on "Remember me" in the AI Brain settings first.'
        elif db.query(AiMemory).filter(AiMemory.user_id == user.id).count() >= MAX_MEMORIES:
            reply = f"I can keep up to {MAX_MEMORIES} notes. Delete an old one in Memory first."
        else:
            db.add(AiMemory(user_id=user.id, kind="note", content=note[:500]))
            db.commit()
            reply = f'Saved to memory: "{note[:500]}". You can see or delete it under Memory.'
        return {"reply": reply, "command": True, "conversation_id": body.conversation_id, "saved": False}

    _check_rate(user)
    conv: AiConversation | None = None
    previous_topics: list[str] = []
    memories: list[dict] = []
    if prefs.memory_enabled:
        if body.conversation_id is not None:
            conv = _own_conversation(db, user, body.conversation_id)
            stored = (
                db.query(AiMessage)
                .filter(AiMessage.conversation_id == conv.id)
                .order_by(AiMessage.id.desc())
                .limit(MAX_HISTORY_MESSAGES)
                .all()
            )
            history = [{"role": m.role, "content": m.content} for m in reversed(stored)]
        else:
            history = []
        others = (
            db.query(AiConversation.title)
            .filter(AiConversation.user_id == user.id, AiConversation.id != (conv.id if conv else -1))
            .order_by(AiConversation.updated_at.desc())
            .limit(5)
        )
        previous_topics = [t for (t,) in others if t]
        memories = [{"kind": m.kind, "content": m.content} for m in _memories(db, user)]
    else:
        history = [h.model_dump() for h in body.history]

    try:
        result = brain.reply(
            [*history, {"role": "user", "content": message}],
            language_preference=prefs.language or "auto",
            first_name=user.full_name.split(" ")[0],
            memories=memories,
            student_context=_student_context(db, user) if prefs.share_predictions else "",
            previous_topics=previous_topics,
        )
    except NotConfiguredError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except ProviderError as exc:
        log.warning("AI Brain: no provider answered: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    if prefs.memory_enabled:
        now = datetime.now(UTC)
        if conv is None:
            conv = AiConversation(user_id=user.id, title=" ".join(message.split())[:80], created_at=now)
            db.add(conv)
            db.flush()
        conv.updated_at = now
        db.add(AiMessage(conversation_id=conv.id, role="user", content=message, created_at=now))
        db.add(
            AiMessage(
                conversation_id=conv.id,
                role="assistant",
                content=result.text,
                provider=result.provider,
                model=result.model,
                created_at=now,
            )
        )
        _prune(db, user)
        db.commit()

    return {
        "reply": result.text,
        "command": False,
        "provider": result.provider,
        "model": result.model,
        "language": result.language,
        "fell_back": result.fell_back,
        "refused": result.refused,
        "notices": result.notices,
        "conversation_id": conv.id if conv else None,
        "saved": conv is not None,
    }


def _prune(db: Session, user: User) -> None:
    old = (
        db.query(AiConversation.id)
        .filter(AiConversation.user_id == user.id)
        .order_by(AiConversation.updated_at.desc())
        .offset(MAX_CONVERSATIONS)
        .all()
    )
    ids = [i for (i,) in old]
    if ids:
        db.query(AiMessage).filter(AiMessage.conversation_id.in_(ids)).delete(synchronize_session=False)
        db.query(AiConversation).filter(AiConversation.id.in_(ids)).delete(synchronize_session=False)
