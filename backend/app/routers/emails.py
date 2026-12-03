from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from app.schemas import SyncRequest, SyncResponse
from app.services.gmail_worker import run_gmail_sync, supabase

router = APIRouter(prefix="/emails", tags=["emails"])


class ConfirmStagedRequest(BaseModel):
    user_id: str
    company_name: str
    role_title: str
    status: str = "APPLIED"


class DismissStagedRequest(BaseModel):
    user_id: str


@router.post("/sync", response_model=SyncResponse)
def sync_emails(payload: SyncRequest):
    try:
        result = run_gmail_sync(user_id=payload.user_id, max_results=payload.max_results)
        return SyncResponse(**result)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Sync failed: {exc}")


@router.get("/staged")
def get_staged_events(user_id: str = Query(...)):
    res = (
        supabase.table("application_events")
        .select(
            "id, gmail_message_id, detected_status, raw_subject, raw_snippet, "
            "suggested_company, suggested_role, confidence_score, created_at"
        )
        .eq("user_id", user_id)
        .eq("is_verified", False)
        .eq("dismissed", False)
        .order("created_at", desc=True)
        .limit(30)
        .execute()
    )
    return {"events": res.data or []}


@router.post("/staged/{event_id}/confirm")
def confirm_staged_event(event_id: str, body: ConfirmStagedRequest):
    user_id = body.user_id
    ev_res = (
        supabase.table("application_events")
        .select("id, gmail_message_id")
        .eq("id", event_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not ev_res.data:
        raise HTTPException(status_code=404, detail="Staged event not found")

    msg_id = ev_res.data[0].get("gmail_message_id", "")
    email_link = f"https://mail.google.com/mail/u/0/#all/{msg_id}" if msg_id else None

    # Reuse existing card if company + role already exist; otherwise insert
    existing = (
        supabase.table("applications")
        .select("id")
        .eq("user_id", user_id)
        .ilike("company_name", body.company_name.strip())
        .ilike("role_title", f"%{body.role_title.strip()[:30]}%")
        .limit(1)
        .execute()
    )

    if existing.data:
        app_id = existing.data[0]["id"]
        supabase.table("applications").update(
            {"status": body.status, "portal_url": email_link}
        ).eq("id", app_id).execute()
    else:
        created = (
            supabase.table("applications")
            .insert(
                {
                    "user_id": user_id,
                    "company_name": body.company_name.strip(),
                    "role_title": body.role_title.strip() or "Software Role",
                    "status": body.status,
                    "source": "Gmail Sync (Confirmed)",
                    "portal_url": email_link,
                    "applied_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            .execute()
        )
        app_id = created.data[0]["id"]

    supabase.table("application_events").update(
        {"is_verified": True, "application_id": app_id}
    ).eq("id", event_id).execute()

    return {"ok": True, "application_id": app_id}


@router.post("/staged/{event_id}/dismiss")
def dismiss_staged_event(event_id: str, body: DismissStagedRequest):
    supabase.table("application_events").update({"dismissed": True}).eq(
        "id", event_id
    ).eq("user_id", body.user_id).execute()
    return {"ok": True}
