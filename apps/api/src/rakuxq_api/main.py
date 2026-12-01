from __future__ import annotations

import hashlib
import hmac
import logging
import sqlite3
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from anyio import CapacityLimiter, to_thread
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, BeforeValidator, ConfigDict, StrictBool, WithJsonSchema
from starlette.concurrency import run_in_threadpool

from . import __version__
from .api_keys import APIKeyStore, APIKeyValidation, TrialKeyCapacity, TrialKeyCooldown
from .audit import InteractionAuditMiddleware, InteractionAuditStore
from .config import Settings
from .domain import Orientation, RecognitionStatus, SideToMove, parse_side_to_move
from .engines import (
    EngineAnalysisError,
    EngineNotConfigured,
    EngineTimeout,
    InvalidEnginePosition,
    PikafishPool,
    analysis_to_dict,
    normalize_engine_fen,
)
from .engines.base import parse_max_candidates, search_budgets
from .geo import GeoIPCityResolver, GeoLocation
from .key_quota import APIKeyQuotaMiddleware
from .legal import COOKIE_NAME, DOCUMENTS, HASHES, RECEIPT_SECONDS, VERSION, ConsentStore
from .legal import document_html as legal_document_html
from .legal import metadata as legal_metadata
from .metrics import InvalidEventCursor, PublicMetricsStore
from .pc_compute import analyze_on_pc, resolve_pc_target
from .providers import OnnxRecognitionProvider, ProviderNotReady
from .providers.base import RecognitionFailed
from .service import RecognitionService, recognition_review_message

settings = Settings()
logger = logging.getLogger(__name__)
provider = OnnxRecognitionProvider(
    pose_model=settings.pose_model,
    layout_model=settings.layout_model,
    model_version=settings.model_version,
    intra_op_num_threads=settings.ort_intra_op_threads,
    portrait_fast_path_ratio=settings.portrait_fast_path_ratio,
)
service = RecognitionService(
    provider=provider,
    minimum_board_confidence=settings.minimum_board_confidence,
    minimum_cell_confidence=settings.minimum_cell_confidence,
    acceptance_confidence=settings.acceptance_confidence,
    minimum_strong_evidence_board_confidence=(
        settings.minimum_strong_evidence_board_confidence
    ),
    strong_evidence_occupied_confidence=(
        settings.strong_evidence_occupied_confidence
    ),
    strong_evidence_empty_confidence=settings.strong_evidence_empty_confidence,
    minimum_partial_board_confidence=settings.minimum_partial_board_confidence,
    minimum_partial_empty_confidence=settings.minimum_partial_empty_confidence,
    partial_acceptance_confidence=settings.partial_acceptance_confidence,
    minimum_recovered_board_confidence=(
        settings.minimum_recovered_board_confidence
    ),
    minimum_recovered_piece_confidence=(
        settings.minimum_recovered_piece_confidence
    ),
    recovered_acceptance_confidence=settings.recovered_acceptance_confidence,
)
api_key_store = APIKeyStore(settings.api_keys_db) if settings.api_keys_db else None
audit_store = (
    InteractionAuditStore(
        settings.audit_dir,
        settings.audit_retention_hours,
        settings.audit_max_total_bytes,
    )
    if settings.audit_dir
    else None
)
public_metrics_store = (
    PublicMetricsStore(
        settings.public_metrics_db,
        settings.public_event_hours,
        settings.public_event_max_rows,
    )
    if settings.public_metrics_db
    else None
)
geoip_resolver = GeoIPCityResolver(settings.geoip_city_db)
legal_store = ConsentStore(settings.legal_consents_db) if settings.legal_consents_db else None
analysis_engine = PikafishPool(
    settings.engine_path,
    settings.engine_network,
    workers=settings.engine_workers,
    threads=settings.engine_threads,
    hash_mb=settings.engine_hash_mb,
    command_timeout_ms=settings.engine_command_timeout_ms,
    version=settings.engine_version,
    candidate_max_loss_cp=settings.engine_candidate_max_loss_cp,
)
static_root = Path(__file__).with_name("static")


CandidateCount = Annotated[
    int, BeforeValidator(parse_max_candidates),
    WithJsonSchema({
        "anyOf": [{"type": "integer", "enum": [1, 2]},
                  {"type": "string", "enum": ["auto", "1", "2", ""]}, {"type": "null"}],
        "description": "Omit or auto for primary only; 2 requests an optional alternative.",
    }),
]


class AnalysisRequest(BaseModel):
    fen: str
    movetime_ms: int | None = None
    max_candidates: CandidateCount = 1


class SolutionRequest(BaseModel):
    fen: str
    time_ms: int | None = None
    max_candidates: CandidateCount = 1


class LegalAcceptanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str
    terms_sha256: str
    privacy_sha256: str
    accepted: StrictBool
    training_license: StrictBool


LAB_MAX_MOVETIME_MS = 10_000


def _renewal_detail() -> dict[str, object]:
    return {
        "wechat": settings.renewal_wechat,
        "price_cny": settings.renewal_price_cny,
        "period_days": settings.renewal_period_days,
    }


def _trial_fingerprint(request: Request) -> str:
    if not settings.trial_key_pepper_file:
        raise HTTPException(status_code=503, detail="Temporary keys are unavailable.")
    try:
        pepper = Path(settings.trial_key_pepper_file).read_bytes().strip()
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Temporary keys are unavailable.") from exc
    if len(pepper) < 32:
        raise HTTPException(status_code=503, detail="Temporary keys are unavailable.")
    client_address = request.headers.get("x-real-ip")
    if not client_address:
        client_address = request.client.host if request.client else "unknown"
    return hmac.new(pepper, client_address.encode("utf-8"), hashlib.sha256).hexdigest()


def require_api_key(
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> APIKeyValidation:
    if not settings.require_api_key:
        return APIKeyValidation("active", key_id="self-hosted", label="self-hosted")
    if api_key_store is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "API_KEY_STORE_UNAVAILABLE", "message": "Authentication unavailable."},
        )
    supplied = x_api_key
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    validation = api_key_store.validate(supplied)
    if validation.status == "active":
        return validation
    if validation.status == "expired":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "API_KEY_EXPIRED",
                "message": (
                    f"API key expired. Contact WeChat {settings.renewal_wechat} to renew."
                ),
                "renewal": _renewal_detail(),
            },
        )
    if validation.status == "revoked":
        raise HTTPException(
            status_code=403,
            detail={"code": "API_KEY_REVOKED", "message": "API key revoked."},
        )
    if validation.status == "store_unavailable":
        raise HTTPException(
            status_code=503,
            detail={"code": "API_KEY_STORE_UNAVAILABLE", "message": "Authentication unavailable."},
        )
    raise HTTPException(
        status_code=401,
        detail={
            "code": "API_KEY_REQUIRED" if validation.status == "missing" else "API_KEY_INVALID",
            "message": "Provide a valid API key in Authorization: Bearer or X-API-Key.",
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_engine_api_key(
    validation: Annotated[APIKeyValidation, Depends(require_api_key)],
) -> APIKeyValidation:
    if not settings.require_api_key:
        return validation
    if validation.key_id not in settings.engine_allowed_key_ids:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ENGINE_ACCESS_DENIED",
                "message": "This API key does not include private engine access.",
            },
        )
    return validation


def require_lab_same_origin(request: Request) -> None:
    """Keep the free Lab channel browser-local without weakening remote API auth."""
    origin = request.headers.get("origin")
    host = request.headers.get("host", "").lower()
    forwarded_proto = request.headers.get("x-forwarded-proto")
    expected_scheme = (forwarded_proto or request.url.scheme).split(",", 1)[0].strip()
    fetch_site = request.headers.get("sec-fetch-site")
    try:
        parsed_origin = urlsplit(origin or "")
    except ValueError:
        parsed_origin = urlsplit("")
    if (
        not origin
        or parsed_origin.scheme != expected_scheme
        or parsed_origin.netloc.lower() != host
        or (fetch_site and fetch_site != "same-origin")
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "LAB_SAME_ORIGIN_REQUIRED",
                "message": "Free engine analysis is available from the RakuXQ Lab page.",
            },
        )


def _lab_analysis_time(requested: int | None) -> int:
    value = settings.engine_default_movetime_ms if requested is None else requested
    if value < 50 or value > LAB_MAX_MOVETIME_MS:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "LAB_ANALYSIS_TIME_INVALID",
                "message": (
                    "Lab movetime_ms must be between 50 and "
                    f"{LAB_MAX_MOVETIME_MS} milliseconds"
                ),
            },
        )
    return value


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Keep the existing single vision lane without blocking the event loop.
    # The limiter belongs to this lifespan, not a previous test/server loop.
    _app.state.recognition_limiter = CapacityLimiter(1)
    if settings.require_api_key and api_key_store is not None:
        api_key_store.initialize()
    if provider.ready():
        provider.warmup()
    if audit_store is not None:
        audit_store.prune()
    if public_metrics_store is not None:
        public_metrics_store.initialize()
        if settings.audit_dir:
            public_metrics_store.import_audit_directory(settings.audit_dir)
    geoip_resolver.initialize()
    if analysis_engine.configured:
        try:
            analysis_engine.start()
        except EngineAnalysisError:
            logger.exception("Pikafish engine startup failed; vision endpoints remain available")
    try:
        yield
    finally:
        analysis_engine.close()
        geoip_resolver.close()


app = FastAPI(
    title="RakuXQ Vision API",
    version=__version__,
    description="Turn Xiangqi board images into reviewable, engine-ready FEN.",
    lifespan=lifespan,
)
app.add_middleware(
    APIKeyQuotaMiddleware,
    store_getter=lambda: api_key_store,
    enabled=lambda: settings.require_api_key,
)
app.add_middleware(
    InteractionAuditMiddleware,
    store_getter=lambda: audit_store,
    key_store_getter=lambda: api_key_store,
    require_api_key=settings.require_api_key,
    max_request_bytes=settings.max_upload_bytes + 1024 * 1024,
)
app.mount("/static", StaticFiles(directory=static_root), name="static")


async def _read_image(image: UploadFile) -> bytes:
    allowed = {"image/jpeg", "image/png", "image/webp"}
    if image.content_type not in allowed:
        raise HTTPException(status_code=415, detail="unsupported image content type")
    data = await image.read(settings.max_upload_bytes + 1)
    if not data:
        raise HTTPException(status_code=400, detail="empty image")
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="image exceeds upload limit")
    return data


def _run(
    data: bytes,
    side_to_move: SideToMove,
    orientation: Orientation,
    location: GeoLocation | None = None,
):
    try:
        result = service.recognize(data, side_to_move, orientation)
        if public_metrics_store is not None:
            public_metrics_store.record(result, location=location)
        return result
    except ProviderNotReady as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RecognitionFailed as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _recognize(
    data: bytes, side_to_move: SideToMove, orientation: Orientation,
    location: GeoLocation | None,
):
    return await to_thread.run_sync(
        partial(_run, data, side_to_move, orientation, location),
        limiter=getattr(app.state, "recognition_limiter", None),
    )


def _request_location(request: Request) -> GeoLocation | None:
    host = request.headers.get("host", "").split(":", 1)[0].lower()
    candidates: list[str | None] = []
    if host == "xq-fast.rakubank.com":
        candidates.append(request.headers.get("cf-connecting-ip"))
    candidates.append(request.headers.get("x-real-ip"))
    if request.client is not None:
        candidates.append(request.client.host)
    for candidate in candidates:
        location = geoip_resolver.lookup(candidate)
        if location is not None:
            return location
    return None


def _normalize_side_to_move(value: str) -> SideToMove:
    try:
        return parse_side_to_move(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _analysis_time(requested: int | None, max_candidates: int = 1) -> int:
    value = settings.engine_default_movetime_ms if requested is None else requested
    if value < 50 or value > settings.engine_max_movetime_ms:
        raise HTTPException(
            status_code=422,
            detail=(
                "movetime_ms must be between 50 and "
                f"{settings.engine_max_movetime_ms} milliseconds"
            ),
        )
    return search_budgets(value, max_candidates)[0]


def _solution_payload(
    result, requested_time_ms: int | None, max_candidates: int = 1,
) -> dict[str, object]:
    payload = analysis_to_dict(result)
    full_fen = result.fen
    payload["status"] = "accepted"
    payload["analysis_status"] = result.status
    payload["fen"] = " ".join(full_fen.split()[:2])
    payload["full_fen"] = full_fen
    payload["side_to_move"] = "red" if full_fen.split()[1] == "w" else "black"
    primary_budget, alternative_budget = search_budgets(
        _analysis_time(requested_time_ms, max_candidates), max_candidates,
    )
    search = payload.get("search")
    search_details = search if isinstance(search, dict) else {
        "primary_budget_ms": primary_budget,
        "alternative_budget_ms": alternative_budget,
        "total_budget_ms": primary_budget + alternative_budget,
    }
    payload["search"] = {
        **search_details,
        "requested_time_ms": requested_time_ms,
        "effective_time_ms": search_details["total_budget_ms"],
        "primary_budget_capped": (
            requested_time_ms is not None and requested_time_ms > primary_budget
        ),
        "default_applied": requested_time_ms is None,
        "actual_time_ms": result.time_ms,
        "max_candidates": max_candidates,
    }
    return payload


def _run_analysis(fen_value: str, movetime_ms: int | None, max_candidates: int = 1):
    try:
        normalized_fen = normalize_engine_fen(fen_value)
        return analysis_engine.analyze(
            normalized_fen, _analysis_time(movetime_ms, max_candidates), max_candidates,
        )
    except InvalidEnginePosition as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except EngineNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "ENGINE_NOT_CONFIGURED", "message": str(exc)},
        ) from exc
    except EngineTimeout as exc:
        raise HTTPException(
            status_code=504,
            detail={"code": "ENGINE_TIMEOUT", "message": str(exc)},
        ) from exc
    except EngineAnalysisError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "ENGINE_ANALYSIS_FAILED", "message": str(exc)},
        ) from exc


@app.get("/healthz")
def healthz():
    ready = provider.ready()
    authentication_ready = not settings.require_api_key or (
        api_key_store is not None and api_key_store.ready()
    )
    return {
        "status": "ok" if ready and authentication_ready else "degraded",
        "version": __version__,
        "provider": provider.name,
        "provider_ready": ready,
        "authentication_required": settings.require_api_key,
        "authentication_ready": authentication_ready,
        "engine_configured": analysis_engine.configured,
        "engine_ready": analysis_engine.ready,
        "engine": asdict(analysis_engine.identity) if analysis_engine.identity else None,
        "geoip_ready": geoip_resolver.ready,
    }


@app.get("/", include_in_schema=False)
def homepage() -> FileResponse:
    return FileResponse(static_root / "index.html", media_type="text/html")


@app.get("/lab", include_in_schema=False)
@app.get("/lab/", include_in_schema=False)
def position_lab() -> FileResponse:
    return FileResponse(static_root / "lab.html", media_type="text/html")


@app.get("/fen/{fen_value:path}", include_in_schema=False)
def fen_position(fen_value: str) -> FileResponse:
    # Validation is intentionally performed by the lab UI so malformed shared links
    # receive a useful, interactive error instead of an opaque web-server 404.
    del fen_value
    return FileResponse(static_root / "lab.html", media_type="text/html")


@app.get("/developers", include_in_schema=False)
def developer_guide() -> FileResponse:
    return FileResponse(static_root / "developers.html", media_type="text/html")


def _legal_page(name: str) -> HTMLResponse:
    return HTMLResponse(legal_document_html(name), headers={
        "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        "Referrer-Policy": "no-referrer",
    })


@app.get("/terms", include_in_schema=False)
@app.get("/legal/1.0/terms", include_in_schema=False)
def terms_page() -> HTMLResponse:
    return _legal_page("terms")


@app.get("/privacy", include_in_schema=False)
@app.get("/legal/1.0/privacy", include_in_schema=False)
def privacy_page() -> HTMLResponse:
    return _legal_page("privacy")


@app.get("/legal/versions", include_in_schema=False)
def legal_versions() -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>协议历史版本 · RakuXQ</title>'
        '<link rel="icon" href="/static/favicon.svg">'
        '<link rel="stylesheet" href="/static/legal.css?v=0.5.7a1">'
        '<body class="legal-page"><main class="legal-document"><h1>协议历史版本</h1>'
        '<p>版本1.0 · 2026年10月21日生效；不追溯取得未确认用户的训练授权。</p>'
        '<ul class="legal-version-list"><li><a href="/legal/1.0/terms">服务与训练授权</a>'
        ' · <a href="/legal/1.0/privacy">隐私与数据说明</a></li></ul>'
        '<a href="/">返回首页</a></main></body></html>',
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/legal/1.0/{name}.txt", include_in_schema=False)
def legal_text(name: str) -> PlainTextResponse:
    if name not in DOCUMENTS:
        raise HTTPException(status_code=404, detail="Document not found")
    return PlainTextResponse(DOCUMENTS[name], headers={
        "Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f'attachment; filename="rakuxq-{name}-1.0.txt"',
    })


@app.get("/api/legal/status", include_in_schema=False)
def legal_status(request: Request) -> JSONResponse:
    accepted = False
    try:
        if legal_store is not None:
            accepted = legal_store.accepted(request.cookies.get(COOKIE_NAME))
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail="Legal confirmation unavailable") from exc
    return JSONResponse({**legal_metadata(), "accepted": accepted,
                         "acceptance_required": settings.require_api_key or legal_store is not None,
                         "acceptance_available": legal_store is not None},
                        headers={"Cache-Control": "no-store", "Vary": "Cookie"})


def _save_legal_acceptance(
    payload: LegalAcceptanceRequest, request: Request, key_id: str | None = None,
) -> JSONResponse:
    if not payload.accepted or not payload.training_license:
        raise HTTPException(status_code=422, detail="Explicit acceptance is required")
    if (payload.version != VERSION or payload.terms_sha256 != HASHES["terms"]
            or payload.privacy_sha256 != HASHES["privacy"]):
        raise HTTPException(status_code=409, detail="Policy changed; read the current version")
    if legal_store is None:
        raise HTTPException(status_code=503, detail="Legal confirmation unavailable")
    previous = request.cookies.get(COOKIE_NAME)
    try:
        token = previous if key_id is None and legal_store.accepted(previous) else None
        if token is None:
            token = legal_store.accept(key_id)
    except (sqlite3.Error, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Legal confirmation unavailable") from exc
    response = JSONResponse({**legal_metadata(), "accepted": True}, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    })
    response.set_cookie(COOKIE_NAME, token, max_age=RECEIPT_SECONDS, httponly=True,
                        secure=settings.require_api_key or request.url.scheme == "https",
                        samesite="strict", path="/")
    return response


@app.post("/api/legal/acceptances", include_in_schema=False)
def accept_browser_terms(
    payload: LegalAcceptanceRequest, request: Request,
    _same_origin: Annotated[None, Depends(require_lab_same_origin)],
) -> JSONResponse:
    return _save_legal_acceptance(payload, request)


@app.post("/v1/legal/acceptance", include_in_schema=False)
def accept_api_terms(
    payload: LegalAcceptanceRequest, request: Request,
    validation: Annotated[APIKeyValidation, Depends(require_api_key)],
) -> JSONResponse:
    return _save_legal_acceptance(payload, request, validation.key_id)


@app.get("/api/public/stats", include_in_schema=False)
def public_stats() -> JSONResponse:
    if public_metrics_store is None:
        snapshot: dict[str, object] = {
            "generated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace(
                "+00:00", "Z"
            ),
            "recent_window_hours": settings.public_event_hours,
            "max_retained_events": settings.public_event_max_rows,
            "retained_events": 0,
            "lifetime": {
                "successful": 0,
                "accepted": 0,
                "review_required": 0,
                "acceptance_rate": 0.0,
                "first_seen_at": None,
                "last_seen_at": None,
            },
            "recent": {
                "successful": 0,
                "accepted": 0,
                "review_required": 0,
                "acceptance_rate": 0.0,
                "average_duration_ms": 0,
                "located": 0,
            },
            "hourly": [],
            "daily": [],
            "locations": [],
            "events": [],
        }
    else:
        snapshot = public_metrics_store.snapshot()
    shortcut_url = settings.shortcut_url.strip()
    snapshot["shortcut_url"] = (
        shortcut_url
        if shortcut_url.startswith("https://www.icloud.com/shortcuts/")
        else None
    )
    return JSONResponse(snapshot, headers={"Cache-Control": "public, max-age=5"})


@app.get("/api/public/events", include_in_schema=False)
def public_events(cursor: str | None = None, limit: int = 50) -> JSONResponse:
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    if public_metrics_store is None:
        payload: dict[str, object] = {
            "generated_at": datetime.now(UTC).isoformat(timespec="milliseconds").replace(
                "+00:00", "Z"
            ),
            "recent_window_hours": settings.public_event_hours,
            "max_retained_events": settings.public_event_max_rows,
            "retained_events": 0,
            "page_size": limit,
            "offset": 0,
            "events": [],
            "has_more": False,
            "next_cursor": None,
        }
    else:
        try:
            payload = public_metrics_store.event_page(limit=limit, cursor=cursor)
        except InvalidEventCursor as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


@app.post("/api/public/trial-keys", include_in_schema=False)
def issue_trial_key(request: Request) -> JSONResponse:
    if api_key_store is None:
        raise HTTPException(status_code=503, detail="Temporary keys are unavailable.")
    try:
        plaintext, expires_at = api_key_store.issue_trial(
            _trial_fingerprint(request),
            minutes=settings.trial_key_minutes,
            active_limit=settings.trial_key_active_limit,
        )
    except TrialKeyCooldown as exc:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "TRIAL_KEY_ALREADY_ACTIVE",
                "message": "A temporary key was already issued to this client.",
                "retry_after_seconds": exc.retry_after_seconds,
            },
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except TrialKeyCapacity as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "TRIAL_KEY_CAPACITY_REACHED", "message": "Please try again later."},
        ) from exc
    return JSONResponse(
        {
            "api_key": plaintext,
            "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
            "expires_in_seconds": settings.trial_key_minutes * 60,
            "authorization": f"Bearer {plaintext}",
            "notice": "Shown once. Test uploads follow the 12-hour quality-audit policy.",
        },
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Pragma": "no-cache",
            "Referrer-Policy": "no-referrer",
        },
    )


@app.post("/v1/recognitions")
async def recognize(
    request: Request,
    image: Annotated[UploadFile, File()],
    _api_key: Annotated[APIKeyValidation, Depends(require_api_key)],
    side_to_move: Annotated[str, Form()] = SideToMove.AUTO.value,
    orientation: Annotated[Orientation, Form()] = Orientation.AUTO,
):
    data = await _read_image(image)
    return asdict(
        await _recognize(
            data,
            _normalize_side_to_move(side_to_move),
            orientation,
            _request_location(request),
        )
    )


@app.get("/v1/key-status")
def key_status(
    validation: Annotated[APIKeyValidation, Depends(require_api_key)],
):
    quota = api_key_store.quota(validation.key_id) if (
        settings.require_api_key and api_key_store and validation.key_id
    ) else None
    return JSONResponse(
        {"status": "active", "quota": quota},
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.post("/v1/analyses")
def analyze_position(
    payload: AnalysisRequest,
    _api_key: Annotated[APIKeyValidation, Depends(require_engine_api_key)],
):
    return analysis_to_dict(_run_analysis(payload.fen, payload.movetime_ms, payload.max_candidates))


@app.post("/api/lab/analyses", include_in_schema=False)
def analyze_lab_position(
    payload: AnalysisRequest,
    _same_origin: Annotated[None, Depends(require_lab_same_origin)],
):
    result = _run_analysis(
        payload.fen, _lab_analysis_time(payload.movetime_ms), payload.max_candidates,
    )
    return JSONResponse(
        analysis_to_dict(result),
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.post("/v1/solutions")
def solve_position(
    payload: SolutionRequest,
    _api_key: Annotated[APIKeyValidation, Depends(require_engine_api_key)],
):
    result = _run_analysis(payload.fen, payload.time_ms, payload.max_candidates)
    return _solution_payload(result, payload.time_ms, payload.max_candidates)


@app.post("/v1/solve")
async def solve(
    request: Request,
    response: Response,
    image: Annotated[UploadFile, File()],
    _api_key: Annotated[APIKeyValidation, Depends(require_engine_api_key)],
    side_to_move: Annotated[str, Form()] = SideToMove.AUTO.value,
    orientation: Annotated[Orientation, Form()] = Orientation.AUTO,
    movetime_ms: Annotated[int | None, Form()] = None,
    max_candidates: Annotated[str | None, Form()] = None,
    pc: Annotated[str, Form()] = "cloud",
):
    try:
        count = parse_max_candidates(max_candidates)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    budget = _analysis_time(movetime_ms, count)
    target = None if pc == "cloud" else resolve_pc_target(
        pc, settings.pc_targets_file, _api_key.key_id if settings.require_api_key else None,
    )
    data = await _read_image(image)
    recognition = await _recognize(
        data,
        _normalize_side_to_move(side_to_move),
        orientation,
        _request_location(request),
    )
    recognition_payload = asdict(recognition)
    if recognition.status != RecognitionStatus.ACCEPTED or recognition.full_fen is None:
        return {
            "status": recognition.status,
            "fen": recognition.fen,
            "display_text": recognition_review_message(recognition),
            "recognition": recognition_payload,
            "analysis": None,
            "analysis_status": "not_started",
        }
    # Invalid request parameters still use HTTP 422. Once recognition succeeds,
    # analysis failures retain that result for Shortcuts and the audit trail.
    try:
        if target is None:
            analysis = await run_in_threadpool(
                _run_analysis, recognition.full_fen, movetime_ms, count,
            )
            analysis_payload = analysis_to_dict(analysis)
        else:
            analysis_payload = await run_in_threadpool(
                analyze_on_pc, target, recognition.full_fen, budget, count,
            )
    except HTTPException as exc:
        detail: dict[str, object] = exc.detail if isinstance(exc.detail, dict) else {}
        code = str(detail.get("code", "ENGINE_ANALYSIS_FAILED"))
        invalid = exc.status_code == 422
        if code == "SIDE_TO_MOVE_CONFLICT":
            display = "局面已识别，但行棋方与将军状态冲突。请核对轮到谁走及棋子位置。"
        elif invalid:
            display = "局面已识别，但暂不符合解题条件。请核对棋子位置与行棋方。"
        elif code == "PC_OFFLINE":
            display = f"局面已识别，{pc} 当前离线。请等主机连上后重试。"
        elif code == "PC_TIMEOUT":
            display = f"局面已识别，{pc} 本次出招超时。请稍后重试。"
        else:
            display = "局面已识别，解题暂未完成。请使用返回的 FEN 重试分析。"
        return {
            "status": "review_required" if invalid else "partial_success",
            "fen": recognition.fen,
            "display_text": display,
            "recognition": recognition_payload,
            "analysis": None,
            "analysis_status": "invalid_position" if invalid else "failed",
            "error": {"code": code, "message": display, "http_status": exc.status_code},
        }
    response.headers["X-RakuXQ-Compute-Target"] = pc
    best_move = analysis_payload.get("best_move")
    analysis_fen = analysis_payload.get("fen")
    if (public_metrics_store is not None and isinstance(best_move, dict)
            and isinstance(analysis_fen, str)):
        try:
            public_metrics_store.record_best_move(
                recognition.request_id, analysis_fen, best_move.get("notation")
            )
        except (OSError, sqlite3.Error):
            logger.warning("Unable to attach recommendation to anonymous event")
    return {
        "status": recognition.status,
        "fen": recognition.fen,
        "display_text": analysis_payload["display_text"],
        "recognition": recognition_payload,
        "analysis": analysis_payload,
        "analysis_status": analysis_payload["status"],
    }


@app.post("/v1/fen", response_class=PlainTextResponse)
async def fen(
    request: Request,
    image: Annotated[UploadFile, File()],
    _api_key: Annotated[APIKeyValidation, Depends(require_api_key)],
    side_to_move: Annotated[str, Form()] = SideToMove.AUTO.value,
    orientation: Annotated[Orientation, Form()] = Orientation.AUTO,
):
    data = await _read_image(image)
    result = await _recognize(
        data,
        _normalize_side_to_move(side_to_move),
        orientation,
        _request_location(request),
    )
    if result.status != RecognitionStatus.ACCEPTED or result.fen is None:
        raise HTTPException(
            status_code=422,
            detail={
                "request_id": result.request_id,
                "status": result.status,
                "piece_placement": result.piece_placement,
                "warnings": result.warnings,
            },
        )
    prediction = result.prediction
    return PlainTextResponse(
        result.fen,
        headers={
            "X-RakuXQ-Request-Id": result.request_id,
            "X-RakuXQ-Provider": prediction.provider if prediction else "none",
            "X-RakuXQ-Model-Version": prediction.model_version if prediction else "none",
            "X-RakuXQ-Warnings": ",".join(result.warnings) or "none",
            "X-RakuXQ-Assumed-Empty-Cells": ";".join(
                f"{cell.rank},{cell.file}" for cell in result.assumed_empty_cells
            )
            or "none",
            "X-RakuXQ-Assumed-Empty-Details": ";".join(
                f"{cell.rank},{cell.file}:{cell.reason}"
                for cell in result.assumed_empty_cells
            )
            or "none",
        },
    )
