import json
import re
from openai import OpenAI
from google import genai
from google.genai import types
from app.config import settings
from app.schemas import ParsedAtsEmail

groq_client = (
    OpenAI(
        api_key=settings.groq_api_key,
        base_url="https://api.groq.com/openai/v1",
        timeout=12.0,
        max_retries=0,
    )
    if settings.groq_api_key
    else None
)
gemini_client = genai.Client(api_key=settings.gemini_api_key)

NOISE_PATTERNS = re.compile(
    r"(new jobs matching|job alert|jobs you might be interested in|recommended jobs|top jobs for you|digest|reddit)",
    re.IGNORECASE,
)

REJECTION_PATTERNS = re.compile(
    r"(regret to inform|unable to offer you employment|unsuccessful|not been selected|not moving forward|position has been filled|isn['’]t progressing|not progressing|not to take your application further)",
    re.IGNORECASE,
)

CONFIRMATION_PATTERNS = re.compile(
    r"(your application for .+ has been sent|your application has been sent|thank you for applying|application received|received your application)",
    re.IGNORECASE,
)

BATCH_SYSTEM_PROMPT = """
You are an ATS email parser for a South African software engineering graduate job seeker.
You will receive a JSON array of emails with "index", "sender", "subject", and "snippet".
Return ONLY raw JSON (no markdown fences, no commentary) formatted as:
{"results": [{"index": 0, "is_job_related": true, "company_name": "Thoughtware", "role_title": "Junior Developer", "detected_status": "CLOSED", "confidence_score": 0.96, "summary": "Rejection notice from Thoughtware."}]}

Rules:
1. Ignore newsletters, digests, university admin emails, and job alerts -> is_job_related = false.
2. Valid detected_status values:
   - "APPLIED": application received / thank you for applying / thank you for your interest, OR sent job application emails (e.g. "Application: ICT2026" sent by the user to a company like NERSA -> extract the target company name and role)
   - "ASSESSMENT": online assessment, Sova, coding test, screening puzzle (e.g. MIP Holdings), HackerRank, Codility
   - "INTERVIEW": interview invite, phone screen, technical loop
   - "OFFER": job offer
   - "CLOSED": regret to inform, unable to offer employment, unsuccessful, not successful
3. Normalize company names cleanly (e.g., 'Thoughtware <recruitment@thoughtware.co.za>' -> 'Thoughtware', 'Capitec Careers' -> 'Capitec').
4. If "sender" is the user (outbound sent email), extract the target company from the "to" email domain or snippet (e.g., "mpho@edhost.co.za" -> "Edhost", "recruitment@nersa.org.za" -> "NERSA") and set detected_status = "APPLIED".
"""

def _extract_company_from_sender(sender: str) -> str:
    display = sender.split("<")[0].strip(" '\"")
    if display:
        return re.sub(r"\b(careers|recruitment|talent|hr|jobs|team)\b", "", display, flags=re.IGNORECASE).strip() or display
    domain_match = re.search(r"@([a-zA-Z0-9-]+)\.", sender)
    return domain_match.group(1).capitalize() if domain_match else "Unknown Company"

def _extract_role_from_subject(subject: str) -> str:
    cleaned = re.sub(r"^(application update|your application|re:|fwd:)\s*[-–:]\s*", "", subject, flags=re.IGNORECASE).strip()
    return cleaned[:90] if cleaned else "Graduate / Software Role"

def _parse_json_object(raw_text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)

def build_system_prompt(user_prefs: dict | None = None) -> str:
    base = """
You are an ATS and recruitment email parser for a job seeker.
You will receive a JSON array of emails with "index", "sender", "to", "subject", and "snippet".
Return ONLY raw JSON (no markdown fences, no commentary) formatted as:
{"results": [{"index": 0, "is_job_related": true, "company_name": "Acme Corp", "role_title": "Operations Analyst", "detected_status": "CLOSED", "confidence_score": 0.96, "summary": "Rejection notice from Acme Corp."}]}

Rules:
1. Ignore newsletters, digests, marketing promos, and job alert digests -> is_job_related = false.
2. Valid detected_status values:
  - "APPLIED": application received / confirmation, OR outbound sent job application emails.
  - "ASSESSMENT": online assessment, psychometric test, skills test, case study, coding challenge, screening puzzle.
  - "INTERVIEW": interview invite, phone screen, recruiter call, panel invite.
  - "OFFER": job offer or contract.
  - "CLOSED": regret to inform, unsuccessful, not moving forward, position filled.
3. Normalize company names cleanly (strip "Careers", "Recruitment", "Talent", "HR").
4. If "sender" is the user (outbound sent email), extract the target company from the "to" email domain or snippet and set detected_status = "APPLIED".
"""
    if not user_prefs:
        return base

    more = ", ".join(user_prefs.get("see_more_topics") or [])
    less = ", ".join(user_prefs.get("see_less_topics") or [])
    return (
        f"{base}\n"
        f"User Algorithm Context (use to improve accuracy, never break JSON rules):\n"
        f"- Prioritize & recognize these target roles/fields: {more or 'General'}\n"
        f"- Treat non-application noise matching these topics as is_job_related=false: {less or 'None'}\n"
    )


def _get_active_gemini_models() -> list[str]:
    try:
        models = [
            m.name.replace("models/", "")
            for m in gemini_client.models.list()
            if m.name and "generateContent" in (m.supported_actions or [])
        ]
        ranked: list[str] = []
        for preferred in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash", "flash"):
            for m in models:
                if preferred in m.lower() and m not in ranked and "audio" not in m.lower():
                    ranked.append(m)
        return ranked[:3] or ["gemini-3.5-flash-lite"]
    except Exception:
        return ["gemini-3.5-flash-lite"]


def _classify_chunk(chunk: list[dict], user_prefs: dict | None = None) -> dict[int, ParsedAtsEmail]:
    import time

    chunk_results: dict[int, ParsedAtsEmail] = {}
    compact_payload = json.dumps(
        [
            {
                "index": e["index"],
                "sender": e["sender"][:80],
                "to": e.get("to", "")[:80],
                "subject": e["subject"][:140],
                "snippet": e["snippet"][:220],
            }
            for e in chunk
        ],
        ensure_ascii=False,
    )

    if groq_client:
        try:
            excluded = ("whisper", "guard", "tts", "orpheus", "canopylabs", "safeguard")
            all_ids = [
                m.id for m in groq_client.models.list().data
                if not any(x in m.id.lower() for x in excluded)
            ]
            # Order by highest free-tier TPM/RPD buckets first
            priority_keys = ("llama-4-scout", "gpt-oss-20b", "qwen", "llama-3.3-70b", "llama-3.1-8b")
            active_models: list[str] = []
            for key in priority_keys:
                for mid in all_ids:
                    if key in mid.lower() and mid not in active_models:
                        active_models.append(mid)
            for mid in all_ids:
                if mid not in active_models:
                    active_models.append(mid)
        except Exception:
            active_models = ["openai/gpt-oss-20b", "llama-3.1-8b-instant"]

        for model_name in active_models[:3]:
            try:
                completion = groq_client.chat.completions.create(
                    model=model_name,
                    messages=[
                        {"role": "system", "content": build_system_prompt(user_prefs)},
                        {"role": "user", "content": compact_payload},
                    ],
                )
                raw = completion.choices[0].message.content or "{}"
                parsed_json = _parse_json_object(raw)
                for row in parsed_json.get("results", []):
                    idx = int(row["index"])
                    chunk_results[idx] = ParsedAtsEmail(
                        is_job_related=bool(row.get("is_job_related", False)),
                        company_name=row.get("company_name"),
                        role_title=row.get("role_title"),
                        detected_status=row.get("detected_status"),
                        confidence_score=float(row.get("confidence_score", 0.0)),
                        summary=row.get("summary", ""),
                    )
                print(f"[Parser] Groq ({model_name}) succeeded for {len(chunk)} emails!", flush=True)
                return chunk_results
            except Exception as exc:
                print(f"[Parser] Groq {model_name} failed: {exc}", flush=True)

    # Multi-model Gemini fallback with brief retry on 503 high demand
    for gemini_model in _get_active_gemini_models():
        try:
            response = gemini_client.models.generate_content(
                model=gemini_model,
                contents=compact_payload,
                config=types.GenerateContentConfig(
                    system_instruction=build_system_prompt(user_prefs),
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
            parsed_json = _parse_json_object(response.text or "{}")
            for row in parsed_json.get("results", []):
                idx = int(row["index"])
                chunk_results[idx] = ParsedAtsEmail(
                    is_job_related=bool(row.get("is_job_related", False)),
                    company_name=row.get("company_name"),
                    role_title=row.get("role_title"),
                    detected_status=row.get("detected_status"),
                    confidence_score=float(row.get("confidence_score", 0.0)),
                    summary=row.get("summary", ""),
                )
            print(f"[Parser] Gemini ({gemini_model}) fallback succeeded!", flush=True)
            return chunk_results
        except Exception as exc:
            print(f"[Parser] Gemini {gemini_model} failed: {exc}", flush=True)
            time.sleep(1.5)

    return chunk_results


def classify_email_batch(emails: list[dict], user_prefs: dict | None = None) -> dict[int, ParsedAtsEmail]:
    import time

    results: dict[int, ParsedAtsEmail] = {}
    to_classify = []

    for item in emails:
        text = f"{item['sender']} {item['subject']} {item['snippet']}"
        if REJECTION_PATTERNS.search(text):
            company = _extract_company_from_sender(item["sender"])
            role = _extract_role_from_subject(item["subject"])
            role_in_snippet = re.search(r"role of\s+(.+?)\s+at\s+", item["snippet"], re.IGNORECASE)
            if role_in_snippet:
                role = role_in_snippet.group(1).strip()
            results[item["index"]] = ParsedAtsEmail(
                is_job_related=True,
                company_name=company,
                role_title=role,
                detected_status="CLOSED",
                confidence_score=0.96,
                summary=f"Application update ({role}) from {company}.",
            )
        elif CONFIRMATION_PATTERNS.search(text):
            company = _extract_company_from_sender(item["sender"])
            pnet_role = re.search(r"application for\s+(.+?)\s+has been sent", text, re.IGNORECASE)
            role = pnet_role.group(1).strip() if pnet_role else _extract_role_from_subject(item["subject"])
            results[item["index"]] = ParsedAtsEmail(
                is_job_related=True,
                company_name=company,
                role_title=role,
                detected_status="APPLIED",
                confidence_score=0.95,
                summary=f"Application confirmation ({role}) via {company}.",
            )
        elif NOISE_PATTERNS.search(text):
            results[item["index"]] = ParsedAtsEmail(is_job_related=False)
        else:
            to_classify.append(item)

    if not to_classify:
        return results

    CHUNK_SIZE = 12
    for start in range(0, len(to_classify), CHUNK_SIZE):
        chunk = to_classify[start : start + CHUNK_SIZE]
        print(f"[Parser] Batch-classifying chunk {start // CHUNK_SIZE + 1} ({len(chunk)} emails)...", flush=True)
        results.update(_classify_chunk(chunk, user_prefs=user_prefs))
        if start + CHUNK_SIZE < len(to_classify):
            time.sleep(4.0)

    return results

def classify_ats_email(sender: str, subject: str, snippet: str) -> ParsedAtsEmail:
    batch = classify_email_batch([
        {"index": 0, "sender": sender, "subject": subject, "snippet": snippet}
    ])
    return batch.get(0, ParsedAtsEmail(is_job_related=False))
