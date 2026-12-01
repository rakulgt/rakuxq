from __future__ import annotations

import os
from dataclasses import dataclass


def _boolean(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _comma_separated(name: str) -> tuple[str, ...]:
    return tuple(
        value
        for item in os.getenv(name, "").split(",")
        if (value := item.strip())
    )


@dataclass(frozen=True, slots=True)
class Settings:
    pose_model: str = os.getenv("RAKUXQ_POSE_MODEL", "../../models/pose.onnx")
    layout_model: str = os.getenv("RAKUXQ_LAYOUT_MODEL", "../../models/layout.onnx")
    model_version: str = os.getenv("RAKUXQ_MODEL_VERSION", "cchess-baseline-2025-03-19")
    max_upload_bytes: int = int(os.getenv("RAKUXQ_MAX_UPLOAD_BYTES", str(12 * 1024 * 1024)))
    minimum_board_confidence: float = float(
        os.getenv("RAKUXQ_MIN_BOARD_CONFIDENCE", "0.45")
    )
    minimum_cell_confidence: float = float(
        os.getenv("RAKUXQ_MIN_CELL_CONFIDENCE", "0.75")
    )
    acceptance_confidence: float = float(
        os.getenv("RAKUXQ_ACCEPTANCE_CONFIDENCE", "0.45")
    )
    minimum_strong_evidence_board_confidence: float = float(
        os.getenv("RAKUXQ_MIN_STRONG_EVIDENCE_BOARD_CONFIDENCE", "0.30")
    )
    strong_evidence_occupied_confidence: float = float(
        os.getenv("RAKUXQ_STRONG_EVIDENCE_OCCUPIED_CONFIDENCE", "0.90")
    )
    strong_evidence_empty_confidence: float = float(
        os.getenv("RAKUXQ_STRONG_EVIDENCE_EMPTY_CONFIDENCE", "0.80")
    )
    ort_intra_op_threads: int = int(os.getenv("RAKUXQ_ORT_INTRA_OP_THREADS", "2"))
    portrait_fast_path_ratio: float = float(
        os.getenv("RAKUXQ_PORTRAIT_FAST_PATH_RATIO", "1.5")
    )
    minimum_partial_board_confidence: float = float(
        os.getenv("RAKUXQ_MIN_PARTIAL_BOARD_CONFIDENCE", "0.30")
    )
    minimum_partial_empty_confidence: float = float(
        os.getenv("RAKUXQ_MIN_PARTIAL_EMPTY_CONFIDENCE", "0.30")
    )
    partial_acceptance_confidence: float = float(
        os.getenv("RAKUXQ_PARTIAL_ACCEPTANCE_CONFIDENCE", "0.30")
    )
    minimum_recovered_board_confidence: float = float(
        os.getenv("RAKUXQ_MIN_RECOVERED_BOARD_CONFIDENCE", "0.30")
    )
    minimum_recovered_piece_confidence: float = float(
        os.getenv("RAKUXQ_MIN_RECOVERED_PIECE_CONFIDENCE", "0.45")
    )
    recovered_acceptance_confidence: float = float(
        os.getenv("RAKUXQ_RECOVERED_ACCEPTANCE_CONFIDENCE", "0.30")
    )
    require_api_key: bool = _boolean("RAKUXQ_REQUIRE_API_KEY")
    api_keys_db: str = os.getenv("RAKUXQ_API_KEYS_DB", "")
    renewal_wechat: str = os.getenv("RAKUXQ_RENEWAL_WECHAT", "lgtqcn")
    renewal_price_cny: int = int(os.getenv("RAKUXQ_RENEWAL_PRICE_CNY", "39"))
    renewal_period_days: int = int(os.getenv("RAKUXQ_RENEWAL_PERIOD_DAYS", "365"))
    audit_dir: str = os.getenv("RAKUXQ_AUDIT_DIR", "")
    audit_retention_hours: int = int(os.getenv("RAKUXQ_AUDIT_RETENTION_HOURS", "12"))
    audit_max_total_bytes: int = int(
        os.getenv("RAKUXQ_AUDIT_MAX_TOTAL_BYTES", str(2 * 1024 * 1024 * 1024))
    )
    public_metrics_db: str = os.getenv("RAKUXQ_PUBLIC_METRICS_DB", "")
    legal_consents_db: str = os.getenv("RAKUXQ_LEGAL_CONSENTS_DB", "")
    public_event_hours: int = int(os.getenv("RAKUXQ_PUBLIC_EVENT_HOURS", "720"))
    public_event_max_rows: int = int(
        os.getenv("RAKUXQ_PUBLIC_EVENT_MAX_ROWS", "100000")
    )
    geoip_city_db: str = os.getenv("RAKUXQ_GEOIP_CITY_DB", "")
    shortcut_url: str = os.getenv("RAKUXQ_SHORTCUT_URL", "")
    trial_key_pepper_file: str = os.getenv("RAKUXQ_TRIAL_KEY_PEPPER_FILE", "")
    trial_key_minutes: int = int(os.getenv("RAKUXQ_TRIAL_KEY_MINUTES", "6"))
    trial_key_active_limit: int = int(os.getenv("RAKUXQ_TRIAL_KEY_ACTIVE_LIMIT", "100"))
    engine_path: str = os.getenv("RAKUXQ_ENGINE_PATH", "")
    engine_network: str = os.getenv("RAKUXQ_ENGINE_NETWORK", "")
    engine_version: str = os.getenv("RAKUXQ_ENGINE_VERSION", "unknown")
    engine_allowed_key_ids: tuple[str, ...] = _comma_separated(
        "RAKUXQ_ENGINE_ALLOWED_KEY_IDS"
    )
    pc_targets_file: str = os.getenv("RAKUXQ_PC_TARGETS_FILE", "")
    engine_threads: int = int(os.getenv("RAKUXQ_ENGINE_THREADS", "1"))
    engine_workers: int = int(os.getenv("RAKUXQ_ENGINE_WORKERS", "1"))
    engine_hash_mb: int = int(os.getenv("RAKUXQ_ENGINE_HASH_MB", "64"))
    engine_candidate_max_loss_cp: int = int(
        os.getenv("RAKUXQ_ENGINE_CANDIDATE_MAX_LOSS_CP", "150")
    )
    engine_default_movetime_ms: int = int(
        os.getenv("RAKUXQ_ENGINE_DEFAULT_MOVETIME_MS", "3000")
    )
    engine_max_movetime_ms: int = int(
        os.getenv("RAKUXQ_ENGINE_MAX_MOVETIME_MS", "10000")
    )
    engine_command_timeout_ms: int = int(
        os.getenv("RAKUXQ_ENGINE_COMMAND_TIMEOUT_MS", "5000")
    )
