"""Send FEN analysis to an authorized engine over a loopback reverse tunnel."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from http.client import HTTPConnection
from http.client import HTTPException as HTTPProtocolError
from pathlib import Path

from fastapi import HTTPException

from .engines import InvalidEnginePosition, normalize_engine_fen

_MAX_RESPONSE_BYTES = 256 * 1024


@dataclass(frozen=True, slots=True)
class PCComputeTarget:
    port: int
    api_key: str = field(repr=False)


def resolve_pc_target(pc: str, config_path: str, caller_key_id: str | None) -> PCComputeTarget:
    if re.fullmatch(r"PC[1-9][0-9]{0,5}", pc) is None:
        raise HTTPException(422, detail={"code": "INVALID_PC", "message": "Unknown pc value."})
    if not config_path or caller_key_id is None:
        raise HTTPException(403, detail={"code": "PC_ACCESS_DENIED"})
    try:
        registry = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
        if not isinstance(registry, dict):
            raise ValueError("PC target registry must be an object")
        binding = registry.get(pc)
        if binding is None:
            raise HTTPException(403, detail={"code": "PC_ACCESS_DENIED"})
        if not isinstance(binding, dict):
            raise ValueError("PC target binding must be an object")
        caller_ids = binding.get("caller_key_ids")
        port = binding.get("port")
        api_key = binding.get("api_key")
        if (
            not isinstance(caller_ids, list)
            or not all(isinstance(key_id, str) and key_id for key_id in caller_ids)
            or type(port) is not int
            or not 1024 <= port <= 65535
            or not isinstance(api_key, str)
            or re.fullmatch(r"[!-~]+", api_key) is None
        ):
            raise ValueError("PC target binding is invalid")
        if caller_key_id not in caller_ids:
            raise HTTPException(403, detail={"code": "PC_ACCESS_DENIED"})
        return PCComputeTarget(port, api_key)
    except (OSError, ValueError):
        # Neither the registry path nor its contents belong in an API error.
        raise HTTPException(503, detail={"code": "PC_CONFIGURATION_UNAVAILABLE"}) from None


def analyze_on_pc(
    target: PCComputeTarget, fen: str, movetime_ms: int, max_candidates: int,
) -> dict[str, object]:
    try:
        normalized_fen = normalize_engine_fen(fen)
    except InvalidEnginePosition as exc:
        raise HTTPException(422, detail={"code": exc.code}) from exc

    connection = HTTPConnection("127.0.0.1", target.port, timeout=15)
    try:
        connection.request(
            "POST", "/v1/analyses",
            body=json.dumps({
                "fen": normalized_fen, "movetime_ms": movetime_ms, "max_candidates": max_candidates,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-API-Key": target.api_key},
        )
        response = connection.getresponse()
        status = response.status
        body = response.read(_MAX_RESPONSE_BYTES + 1)
    except TimeoutError:
        raise HTTPException(504, detail={"code": "PC_TIMEOUT"}) from None
    except OSError:
        raise HTTPException(503, detail={"code": "PC_OFFLINE"}) from None
    except HTTPProtocolError:
        raise HTTPException(502, detail={"code": "PC_RESPONSE_INVALID"}) from None
    finally:
        connection.close()

    if status == 504:
        raise HTTPException(504, detail={"code": "PC_TIMEOUT"})
    if status == 503:
        raise HTTPException(503, detail={"code": "PC_NOT_READY"})
    if status not in (200, 422):
        raise HTTPException(502, detail={"code": "PC_ANALYSIS_FAILED"})
    try:
        payload = json.loads(body) if len(body) <= _MAX_RESPONSE_BYTES else None
    except (ValueError, RecursionError):
        payload = None

    if status == 422:
        detail = payload.get("detail") if isinstance(payload, dict) else None
        code = detail.get("code") if isinstance(detail, dict) else None
        if code in ("SIDE_TO_MOVE_CONFLICT", "INVALID_XIANGQI_FEN"):
            raise HTTPException(422, detail={"code": code})
    elif isinstance(payload, dict) and _valid_analysis(payload, normalized_fen):
        return payload

    raise HTTPException(502, detail={"code": "PC_RESPONSE_INVALID"})


def _valid_analysis(payload: dict[str, object], normalized_fen: str) -> bool:
    if payload.get("fen") != normalized_fen or not isinstance(payload.get("display_text"), str):
        return False
    move = payload.get("best_move")
    if payload.get("status") == "terminal":
        return move is None
    return (
        payload.get("status") == "completed"
        and isinstance(move, dict)
        and isinstance(move.get("iccs"), str)
        and bool(move["iccs"])
    )
