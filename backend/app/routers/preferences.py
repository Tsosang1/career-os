from datetime import datetime, timezone
from fastapi import APIRouter, Query
from pydantic import BaseModel
from app.services.gmail_worker import supabase

router = APIRouter(prefix="/preferences", tags=["preferences"])

DEFAULT_MORE = ["Software", "Developer", "Data", "AI", "Junior", "Python", "Full-Stack", "Graduate"]
DEFAULT_LESS = ["Senior", "Principal", "Manager"]


class PreferencesUpdate(BaseModel):
    user_id: str
    see_more_topics: list[str]
    see_less_topics: list[str]


def _compute_suggestions(user_id: str, active_more: list[str], active_less: list[str]) -> tuple[list[str], str]:
    apps_res = (
        supabase.table("applications")
        .select("role_title")
        .eq("user_id", user_id)
        .order("applied_at", desc=True)
        .limit(20)
        .execute()
    )
    roles = [r.get("role_title", "") for r in (apps_res.data or []) if r.get("role_title")]
    existing_lower = {t.lower() for t in (active_more + active_less)}

    candidates = [
        "Backend", "Frontend", "Android", "Kotlin", "Java", "SQL", "TypeScript",
        "Robotics", "Cloud", "DevOps", "Internship", "Trainee", "Dynamics 365",
    ]
    joined = " ".join(roles).lower()
    suggested = [c for c in candidates if c.lower() in joined and c.lower() not in existing_lower][:6]

    top_focus = ", ".join(active_more[:3]) if active_more else "your target roles"
    summary = f"Lately you've been targeting {top_focus} roles across {len(roles)} recent applications."
    return suggested, summary


@router.get("")
def get_preferences(user_id: str = Query(...)):
    res = (
        supabase.table("user_preferences")
        .select("*")
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if res.data:
        row = res.data[0]
        see_more = row.get("see_more_topics") or row.get("target_role_keywords") or DEFAULT_MORE
        see_less = row.get("see_less_topics") or DEFAULT_LESS
    else:
        see_more, see_less = DEFAULT_MORE, DEFAULT_LESS

    suggested, summary = _compute_suggestions(user_id, see_more, see_less)
    return {
        "see_more_topics": see_more,
        "see_less_topics": see_less,
        "suggested_topics": suggested,
        "ai_summary": summary,
    }


@router.put("")
def update_preferences(body: PreferencesUpdate):
    user_id = body.user_id
    clean_more = list(dict.fromkeys([t.strip() for t in body.see_more_topics if t.strip()]))
    clean_less = list(dict.fromkeys([t.strip() for t in body.see_less_topics if t.strip()]))
    suggested, summary = _compute_suggestions(user_id, clean_more, clean_less)

    supabase.table("user_preferences").upsert(
        {
            "user_id": user_id,
            "see_more_topics": clean_more,
            "see_less_topics": clean_less,
            "target_role_keywords": clean_more,
            "suggested_topics": suggested,
            "ai_summary": summary,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        on_conflict="user_id",
    ).execute()

    return {
        "see_more_topics": clean_more,
        "see_less_topics": clean_less,
        "suggested_topics": suggested,
        "ai_summary": summary,
    }
