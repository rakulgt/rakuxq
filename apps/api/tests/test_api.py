import json
from dataclasses import replace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from rakuxq_api.api_keys import APIKeyStore
from rakuxq_api.domain import BoardPrediction, CellPrediction, Orientation
from rakuxq_api.engines.base import (
    AnalysisResult,
    EngineAnalysisError,
    EngineIdentity,
    EngineMove,
    EngineNotConfigured,
    EngineScore,
    EngineTimeout,
    analysis_to_dict,
)
from rakuxq_api.engines.pikafish import PikafishEngine
from rakuxq_api.engines.rules import grid_from_fen
from rakuxq_api.main import app
from rakuxq_api.metrics import PublicMetricsStore
from rakuxq_api.providers.base import RecognitionProvider
from rakuxq_api.service import RecognitionService

START_GRID = [
    list("rnbakabnr"),
    list("........."),
    list(".c.....c."),
    list("p.p.p.p.p"),
    list("........."),
    list("........."),
    list("P.P.P.P.P"),
    list(".C.....C."),
    list("........."),
    list("RNBAKABNR"),
]
START_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w"


class FixedProvider(RecognitionProvider):
    name = "fixed-api-test"

    def ready(self):
        return True

    def recognize(self, image, orientation):
        cells = [
            CellPrediction(rank, file, symbol, 0.999)
            for rank, row in enumerate(START_GRID)
            for file, symbol in enumerate(row)
        ]
        return BoardPrediction(
            grid=[row.copy() for row in START_GRID],
            cells=cells,
            orientation=Orientation.RED_BOTTOM,
            board_confidence=0.999,
            provider=self.name,
            model_version="test",
            metadata={
                "projected_king_centers": [
                    {"symbol": "k", "rank": 0, "file": 4, "x": 4.0, "y": 0.0},
                    {"symbol": "K", "rank": 9, "file": 4, "x": 4.0, "y": 9.0},
                ]
            },
        )


class PartialProvider(FixedProvider):
    name = "partial-api-test"

    def recognize(self, image, orientation):
        prediction = super().recognize(image, orientation)
        prediction.cells[9] = CellPrediction(
            rank=1,
            file=0,
            symbol=".",
            confidence=0.1,
            visible=False,
            assumed_empty=True,
            raw_symbol="x",
        )
        prediction.board_confidence = 0.4
        return prediction


class FixedAnalysisEngine:
    configured = True
    ready = True
    identity = EngineIdentity("Pikafish test", "test", "test", "abc123")

    def analyze(self, fen, movetime_ms, max_candidates=1):
        normalized_fen = fen if len(fen.split()) == 6 else f"{fen} - - 0 1"
        return AnalysisResult(
            status="completed",
            fen=normalized_fen,
            best_move=EngineMove("h2e2", "h2", "e2", "炮二平五"),
            ponder="h9g7",
            score=EngineScore("cp", 186, "red", "红优 186"),
            depth=18,
            seldepth=27,
            nodes=123456,
            time_ms=movetime_ms,
            nps=987654,
            pv=["h2e2", "h9g7"],
            pv_notation=["炮二平五", "马8进7"],
            engine=self.identity,
        )


class TwoCandidateEngine(FixedAnalysisEngine):
    def analyze(self, fen, movetime_ms, max_candidates=1):
        from dataclasses import replace

        from rakuxq_api.engines.base import MoveRecommendation

        result = super().analyze(fen, movetime_ms)
        return replace(result, recommendations=[
            MoveRecommendation(result.best_move, result.score, result.depth),
            MoveRecommendation(
                EngineMove("b2e2", "b2", "e2", "炮八平五"),
                EngineScore("cp", 100, "red", "红优 100"), result.depth,
            ),
        ])


client = TestClient(app)


@pytest.mark.parametrize("path,time_field,headers", [
    ("/v1/analyses", "movetime_ms", {}),
    ("/v1/solutions", "time_ms", {}),
    ("/api/lab/analyses", "movetime_ms", {"Origin": "http://testserver"}),
])
def test_analysis_routes_preserve_best_move_and_add_two_candidate_text(path, time_field, headers):
    with patch("rakuxq_api.main.analysis_engine", TwoCandidateEngine()):
        response = client.post(path, headers=headers, json={
            "fen": START_FEN, time_field: 3000, "max_candidates": 2,
        })
    assert response.status_code == 200
    payload = response.json()
    assert payload["best_move"]["iccs"] == "h2e2"
    assert len(payload["recommendations"]) == 2
    assert payload["recommendations"][1]["move"]["notation"] == "炮八平五"
    assert payload["display_text"] == "首选：炮二平五 红优 186；备选：炮八平五 红优 100"


def test_fused_solve_returns_two_candidates_in_the_existing_shortcut_text():
    with (
        patch("rakuxq_api.main.service", RecognitionService(FixedProvider())),
        patch("rakuxq_api.main.analysis_engine", TwoCandidateEngine()),
    ):
        response = client.post(
            "/v1/solve", files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red", "max_candidates": "2"},
        )
    payload = response.json()
    assert response.status_code == 200 and payload["analysis_status"] == "completed"
    assert payload["display_text"] == payload["analysis"]["display_text"]
    assert "首选：炮二平五" in payload["display_text"]
    assert "备选：炮八平五" in payload["display_text"]


def test_public_homepage_and_empty_metrics_are_available_without_api_key():
    homepage = client.get("/")
    metrics = client.get("/api/public/stats")
    events = client.get("/api/public/events?limit=50")

    assert homepage.status_code == 200
    assert "让现实中的每一个" in homepage.text
    assert "3aka3/9/9/4C4/4n4/9/9/4C4/9/4K4 w" in homepage.text
    assert homepage.text.count('<use href="#star') == 14
    assert "/static/styles.css?v=0.5.3a2" in homepage.text
    assert "<span>简化 FEN</span><span>推荐招法</span>" in homepage.text
    assert "拍下棋局 · 读懂局面 · 推荐好棋" in homepage.text
    assert "仅供非商业研究与娱乐，请勿用于赌棋" in homepage.text
    assert "简洁 FEN" not in homepage.text
    assert "平均视觉识别耗时" in homepage.text
    assert "来源国家" in homepage.text
    assert "/static/vendor/xiangqi.min.js?v=f9019ac" in homepage.text
    assert 'id="interactive-pieces"' in homepage.text
    assert 'id="position-playground"' in homepage.text
    assert 'role="group" aria-labelledby="board-title board-description"' in homepage.text
    assert 'id="board-undo"' in homepage.text
    assert 'id="board-open"' in homepage.text
    assert "/developers" in homepage.text
    assert 'href="/lab"' in homepage.text
    assert metrics.status_code == 200
    assert metrics.json()["recent_window_hours"] == 720
    assert metrics.json()["max_retained_events"] == 100_000
    assert metrics.json()["shortcut_url"] is None
    assert events.status_code == 200
    assert events.json()["events"] == []


def test_lab_and_fixed_prefix_fen_url_are_publicly_accessible():
    lab = client.get("/lab")
    direct = client.get(
        "/fen/2Rak4/4a4/5rn2/p3p3p/6p2/2P6/"
        "P3P1c1P/CC4N1B/4A2r1/2B1KA3%20w"
    )

    assert lab.status_code == 200
    assert direct.status_code == 200
    assert "RakuXQ Lab" in lab.text
    assert 'id="lab-board"' in lab.text
    assert 'id="lab-new"' in lab.text
    assert 'id="lab-menu-drawer"' in lab.text
    assert 'id="engine-red"' in lab.text
    assert 'id="lab-variation"' in lab.text
    assert 'id="rail-move-list"' in lab.text
    assert 'id="position-editor"' in lab.text
    assert 'id="import-file"' in lab.text
    assert 'id="red-assist"' in lab.text
    assert "网站内研究永久免费，无需 API Key" in lab.text
    assert 'id="engine-key-apply"' not in lab.text
    lab_script = client.get("/static/lab.js").text
    assert "/static/lab-core.js" in lab_script
    assert "/static/lab-auto.js?v=0.5.4a1" in lab_script
    assert 'fetch("/api/lab/analyses"' in lab_script
    assert 'byId("lab-new").addEventListener("click", () => startNewGame(START_FEN' in lab_script
    assert "new-game-dialog" not in lab_script


def test_public_developer_guide_is_available_without_api_key():
    response = client.get("/developers")

    assert response.status_code == 200
    assert "6 分钟临时 Key" in response.text
    assert "/v1/recognitions" in response.text
    assert "/v1/solutions" in response.text
    assert "前炮进二 红方 KO(2)" in response.text


def test_health_reports_not_ready_provider_as_degraded():
    missing_provider = FixedProvider()
    with (
        patch.object(missing_provider, "ready", return_value=False),
        patch("rakuxq_api.main.provider", missing_provider),
    ):
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["provider_ready"] is False
    assert response.json()["status"] == "degraded"


def test_shortcuts_endpoint_returns_plain_fen():
    fake_service = RecognitionService(FixedProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/fen",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["x-rakuxq-provider"] == "fixed-api-test"
    assert response.headers["x-rakuxq-model-version"] == "test"
    assert response.headers["x-rakuxq-request-id"].startswith("rec_")
    assert response.headers["server-timing"].startswith("auth;dur=")
    assert ", receive;dur=" in response.headers["server-timing"]
    assert ", app;dur=" in response.headers["server-timing"]
    assert response.text == (
        "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w"
    )


def test_json_endpoint_accepts_url_ready_percent_20w_alias():
    fake_service = RecognitionService(FixedProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/recognitions",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "%20w"},
        )

    assert response.status_code == 200
    assert response.json()["side_to_move"] == "red"
    assert response.json()["fen"].endswith(" w")
    assert response.json()["full_fen"].endswith(" w - - 0 1")


def test_fen_endpoint_accepts_url_ready_percent_20b_alias():
    fake_service = RecognitionService(FixedProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/fen",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "%20b"},
        )

    assert response.status_code == 200
    assert response.text.endswith(" b")


def test_json_endpoint_auto_side_uses_bottom_red_king():
    fake_service = RecognitionService(FixedProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/recognitions",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "auto"},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["side_to_move"] == "red"
    assert response.json()["fen"].endswith(" w")
    assert "SIDE_TO_MOVE_INFERRED_FROM_BOTTOM_KING" in response.json()["warnings"]


def test_shortcuts_endpoint_discloses_assumed_empty_cells():
    fake_service = RecognitionService(PartialProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/fen",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red"},
        )

    assert response.status_code == 200
    assert "UNSEEN_CELLS_ASSUMED_EMPTY" in response.headers["x-rakuxq-warnings"]
    assert response.headers["x-rakuxq-assumed-empty-cells"] == "1,0"
    assert response.headers["x-rakuxq-assumed-empty-details"] == "1,0:out_of_frame"


def test_shortcuts_endpoint_defaults_missing_side_to_auto():
    fake_service = RecognitionService(FixedProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/fen",
            files={"image": ("board.png", b"image", "image/png")},
        )

    assert response.status_code == 200
    assert response.text.endswith(" w")
    assert "SIDE_TO_MOVE_INFERRED_FROM_BOTTOM_KING" in response.headers[
        "x-rakuxq-warnings"
    ]


def test_json_endpoint_treats_empty_side_as_auto():
    fake_service = RecognitionService(FixedProvider())
    with patch("rakuxq_api.main.service", fake_service):
        response = client.post(
            "/v1/recognitions",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": ""},
        )

    assert response.status_code == 200
    assert response.json()["side_to_move"] == "red"
    assert response.json()["fen"].endswith(" w")


def test_json_endpoint_treats_unknown_or_unrecognized_side_as_auto():
    fake_service = RecognitionService(FixedProvider())
    for supplied in ("unknown", "anything", "红方还是黑方"):
        with patch("rakuxq_api.main.service", fake_service):
            response = client.post(
                "/v1/recognitions",
                files={"image": ("board.png", b"image", "image/png")},
                data={"side_to_move": supplied},
            )

        assert response.status_code == 200
        assert response.json()["side_to_move"] == "red"
        assert response.json()["fen"].endswith(" w")


def test_upload_rejects_non_image_content_type():
    response = client.post(
        "/v1/fen",
        files={"image": ("board.txt", b"not an image", "text/plain")},
        data={"side_to_move": "red"},
    )

    assert response.status_code == 415


def test_analysis_endpoint_returns_red_perspective_integer_score():
    fake_engine = FixedAnalysisEngine()
    with patch("rakuxq_api.main.analysis_engine", fake_engine):
        response = client.post(
            "/v1/analyses",
            json={
                "fen": (
                    "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/"
                    "P1P1P1P1P/1C5C1/9/RNBAKABNR w"
                ),
                "movetime_ms": 250,
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["best_move"] == {
        "iccs": "h2e2",
        "from": "h2",
        "to": "e2",
        "notation": "炮二平五",
    }
    assert payload["score"]["value"] == 186
    assert payload["score"]["display"] == "红优 186"
    assert payload["time_ms"] == 250


def test_lab_analysis_is_free_for_same_origin_browser_requests():
    fake_engine = FixedAnalysisEngine()
    with patch("rakuxq_api.main.analysis_engine", fake_engine):
        response = client.post(
            "/api/lab/analyses",
            headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
            json={"fen": START_FEN, "movetime_ms": 1000},
        )

    assert response.status_code == 200
    assert response.json()["best_move"]["notation"] == "炮二平五"
    assert response.headers["cache-control"] == "no-store, max-age=0"
    assert "/api/lab/analyses" not in client.get("/openapi.json").json()["paths"]


def test_lab_analysis_rejects_non_browser_and_cross_origin_requests():
    for headers in ({}, {"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"}):
        response = client.post(
            "/api/lab/analyses",
            headers=headers,
            json={"fen": START_FEN, "movetime_ms": 1000},
        )
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "LAB_SAME_ORIGIN_REQUIRED"


def test_lab_analysis_rejects_requests_outside_compatibility_range():
    response = client.post(
        "/api/lab/analyses",
        headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
        json={"fen": START_FEN, "movetime_ms": 10001},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "LAB_ANALYSIS_TIME_INVALID"


def test_solution_endpoint_defaults_to_three_seconds_and_returns_display_text():
    fake_engine = FixedAnalysisEngine()
    with patch("rakuxq_api.main.analysis_engine", fake_engine):
        response = client.post(
            "/v1/solutions",
            json={"fen": START_FEN},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "accepted"
    assert payload["fen"] == START_FEN
    assert payload["full_fen"] == f"{START_FEN} - - 0 1"
    assert payload["side_to_move"] == "red"
    assert payload["best_move"]["notation"] == "炮二平五"
    assert payload["score"]["value"] == 186
    assert payload["display_text"] == "炮二平五 红优 186"
    assert payload["search"] == {
        "primary_budget_ms": 3000,
        "alternative_budget_ms": 0,
        "total_budget_ms": 3000,
        "requested_time_ms": None,
        "effective_time_ms": 3000,
        "primary_budget_capped": False,
        "default_applied": True,
        "actual_time_ms": 3000,
        "max_candidates": 1,
    }


def test_solution_endpoint_accepts_custom_search_time():
    fake_engine = FixedAnalysisEngine()
    with patch("rakuxq_api.main.analysis_engine", fake_engine):
        response = client.post(
            "/v1/solutions",
            json={"fen": START_FEN.replace(" w", " b"), "time_ms": 5000},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["side_to_move"] == "black"
    assert payload["search"]["effective_time_ms"] == 5000
    assert payload["search"]["primary_budget_ms"] == 5000
    assert payload["search"]["primary_budget_capped"] is False
    assert payload["search"]["default_applied"] is False


def test_solution_serializes_both_real_engine_stages_without_losing_the_primary():
    from test_engine_staged import StagedEngine, pair, primary

    with patch("rakuxq_api.main.analysis_engine", StagedEngine([primary(), pair()])):
        response = client.post("/v1/solutions", json={"fen": START_FEN, "max_candidates": 2})
    payload = response.json()
    assert response.status_code == 200
    assert payload["depth"] == 25 and payload["score"]["value"] == 80
    assert payload["search"]["strategy"] == "primary_then_alternative"
    assert payload["search"]["primary_budget_ms"] == 3000
    assert payload["search"]["total_budget_ms"] == 4000
    assert payload["search"]["comparison_primary_score"]["value"] == 75
    assert payload["search"]["actual_time_ms"] >= 200
    assert [r["depth"] for r in payload["recommendations"]] == [25, 17]


def test_solution_endpoint_rejects_search_time_over_limit():
    fake_engine = FixedAnalysisEngine()
    with patch("rakuxq_api.main.analysis_engine", fake_engine):
        response = client.post(
            "/v1/solutions",
            json={"fen": START_FEN, "time_ms": 10001},
        )

    assert response.status_code == 422


@pytest.mark.parametrize("form", [{}, {"pc": "cloud"}])
def test_solve_endpoint_combines_recognition_and_engine_analysis(form):
    fake_service = RecognitionService(FixedProvider())
    fake_engine = FixedAnalysisEngine()
    with (
        patch("rakuxq_api.main.service", fake_service),
        patch("rakuxq_api.main.analysis_engine", fake_engine),
    ):
        response = client.post(
            "/v1/solve",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red", "movetime_ms": "300", **form},
        )

    assert response.status_code == 200
    assert response.headers["x-rakuxq-compute-target"] == "cloud"
    payload = response.json()
    assert payload["status"] == "accepted"
    assert payload["fen"].endswith(" w")
    assert payload["recognition"]["status"] == "accepted"
    assert payload["analysis"]["best_move"]["iccs"] == "h2e2"
    assert payload["analysis"]["score"]["display"] == "红优 186"
    assert payload["display_text"] == "炮二平五 红优 186"


def test_solve_uses_only_the_authorized_pc_and_preserves_the_fen_if_it_goes_offline(tmp_path):
    from rakuxq_api import main

    store = APIKeyStore(tmp_path / "keys.db")
    allowed_id, allowed_key, _ = store.create("pc caller")
    other_id, other_key, _ = store.create("cloud caller")
    registry = tmp_path / "pcs.json"
    registry.write_text(json.dumps({
        "PC1": {"port": 18042, "caller_key_ids": [allowed_id], "api_key": "test-worker"},
    }), encoding="utf-8")

    full_fen = f"{START_FEN} - - 0 1"
    expected = analysis_to_dict(FixedAnalysisEngine().analyze(full_fen, 300))
    settings = replace(main.settings, require_api_key=True, pc_targets_file=str(registry),
                       engine_allowed_key_ids=(allowed_id, other_id))
    with (
        patch.object(main, "api_key_store", store),
        patch.object(main, "settings", settings),
        patch.object(main, "service", RecognitionService(FixedProvider())),
        patch.object(main, "analysis_engine") as cloud_engine,
        patch("rakuxq_api.pc_compute.HTTPConnection") as connection_class,
    ):
        transport = connection_class.return_value
        worker_response = transport.getresponse.return_value
        worker_response.status = 200
        worker_response.read.return_value = json.dumps(expected).encode("utf-8")
        with TestClient(app) as private_client:
            request = {
                "files": {"image": ("board.png", b"image", "image/png")},
                "data": {"pc": "PC1", "side_to_move": "red", "movetime_ms": "300"},
            }
            denied = private_client.post("/v1/solve", headers={"X-API-Key": other_key}, **request)
            assert denied.status_code == 403
            transport.request.assert_not_called()
            success = private_client.post(
                "/v1/solve", headers={"X-API-Key": allowed_key}, **request,
            )
            assert success.status_code == 200
            assert success.headers["X-RakuXQ-Compute-Target"] == "PC1"
            assert success.json()["analysis"] == expected
            connection_class.assert_called_once_with("127.0.0.1", 18042, timeout=15)
            assert transport.request.call_args.args == ("POST", "/v1/analyses")
            assert json.loads(transport.request.call_args.kwargs["body"]) == {
                "fen": full_fen, "movetime_ms": 300, "max_candidates": 1,
            }
            assert transport.request.call_args.kwargs["headers"]["X-API-Key"] == "test-worker"

            transport.request.side_effect = ConnectionRefusedError
            offline = private_client.post(
                "/v1/solve", headers={"X-API-Key": allowed_key}, **request,
            )
            assert offline.json()["status"] == "partial_success"
            assert offline.json()["fen"] == START_FEN
            assert offline.json()["error"]["code"] == "PC_OFFLINE"
            assert "X-RakuXQ-Compute-Target" not in offline.headers
            cloud_engine.analyze.assert_not_called()


def test_solve_saves_only_move_notation_to_the_public_event(tmp_path):
    store = PublicMetricsStore(tmp_path / "metrics.sqlite3")
    store.initialize()
    with (
        patch("rakuxq_api.main.service", RecognitionService(FixedProvider())),
        patch("rakuxq_api.main.analysis_engine", FixedAnalysisEngine()),
        patch("rakuxq_api.main.public_metrics_store", store),
    ):
        response = client.post(
            "/v1/solve", files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red"},
        )
    assert response.status_code == 200
    event = store.event_page()["events"][0]
    assert event["recommended_move"] == "炮二平五"
    assert store.snapshot()["lifetime"]["successful"] == 1


def test_recommendation_storage_failure_does_not_discard_the_solve_response(tmp_path):
    store = PublicMetricsStore(tmp_path / "metrics.sqlite3")
    store.initialize()
    with (
        patch("rakuxq_api.main.service", RecognitionService(FixedProvider())),
        patch("rakuxq_api.main.analysis_engine", FixedAnalysisEngine()),
        patch("rakuxq_api.main.public_metrics_store", store),
        patch.object(store, "record_best_move", side_effect=OSError("unavailable")),
    ):
        response = client.post(
            "/v1/solve", files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red"},
        )
    assert response.status_code == 200
    assert response.json()["display_text"] == "炮二平五 红优 186"


def test_solve_endpoint_always_returns_display_text_when_review_is_required():
    fake_service = RecognitionService(
        FixedProvider(),
        minimum_board_confidence=1.0,
        acceptance_confidence=1.0,
        minimum_strong_evidence_board_confidence=1.0,
    )
    fake_engine = FixedAnalysisEngine()
    with (
        patch("rakuxq_api.main.service", fake_service),
        patch("rakuxq_api.main.analysis_engine", fake_engine),
    ):
        response = client.post(
            "/v1/solve",
            files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red", "movetime_ms": "300"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "review_required"
    assert payload["analysis"] is None
    assert "棋盘定位尚不可靠" in payload["display_text"]


@pytest.mark.parametrize("weak_symbol,expected", [(".", "个别空位"), ("P", "个别棋子")])
def test_solve_review_explains_empty_or_piece_gate_without_starting_engine(weak_symbol, expected):
    class WeakCellProvider(FixedProvider):
        def recognize(self, image, orientation):
            result = super().recognize(image, orientation)
            index = next(i for i, cell in enumerate(result.cells) if cell.symbol == weak_symbol)
            result.cells[index] = replace(result.cells[index], confidence=0.52)
            return result

    with (
        patch("rakuxq_api.main.service", RecognitionService(WeakCellProvider())),
        patch.object(FixedAnalysisEngine, "analyze") as analyze,
        patch("rakuxq_api.main.analysis_engine", FixedAnalysisEngine()),
    ):
        response = client.post(
            "/v1/solve", files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red"},
        )
    payload = response.json()
    assert response.status_code == 200
    assert payload["status"] == "review_required"
    assert payload["fen"] == START_FEN
    assert expected in payload["display_text"]
    assert "重新拍照" not in payload["display_text"]
    assert payload["analysis_status"] == "not_started"
    analyze.assert_not_called()


@pytest.mark.parametrize("side", ["black", "auto", "", None])
def test_solve_keeps_recognition_on_mover_conflict_without_switching_sides(side):
    class CheckedProvider(FixedProvider):
        def recognize(self, image, orientation):
            result = super().recognize(image, orientation)
            result.grid = grid_from_fen("5k3/9/9/9/9/9/4r4/9/9/4K4 b")
            result.cells = [
                CellPrediction(r, f, s, 0.999)
                for r, row in enumerate(result.grid) for f, s in enumerate(row)
            ]
            result.metadata["projected_king_centers"] = [
                {"symbol": "k", "rank": 0, "file": 5, "x": 5.0, "y": 9.0},
                {"symbol": "K", "rank": 9, "file": 4, "x": 4.0, "y": 0.0},
            ]
            return result

    with (
        patch("rakuxq_api.main.service", RecognitionService(CheckedProvider())),
        patch.object(FixedAnalysisEngine, "analyze") as analyze,
        patch("rakuxq_api.main.analysis_engine", FixedAnalysisEngine()),
    ):
        response = client.post(
            "/v1/solve", files={"image": ("board.png", b"image", "image/png")},
            data={} if side is None else {"side_to_move": side},
        )
    payload = response.json()
    assert response.status_code == 200
    assert payload["status"] == "review_required"
    assert payload["recognition"]["status"] == "accepted"
    assert payload["recognition"]["grid"]
    assert payload["fen"].endswith(" b")
    assert payload["analysis"] is None
    assert payload["analysis_status"] == "invalid_position"
    assert payload["error"]["code"] == "SIDE_TO_MOVE_CONFLICT"
    assert "行棋方与将军状态冲突" in payload["display_text"]
    analyze.assert_not_called()


@pytest.mark.parametrize(
    "failure,code,http_status",
    [(EngineAnalysisError("failed"), "ENGINE_ANALYSIS_FAILED", 502),
     (EngineTimeout("timeout"), "ENGINE_TIMEOUT", 504),
     (EngineNotConfigured("missing"), "ENGINE_NOT_CONFIGURED", 503)],
)
def test_solve_retains_fen_and_readable_message_when_analysis_fails(failure, code, http_status):
    with (
        patch("rakuxq_api.main.service", RecognitionService(FixedProvider())),
        patch.object(FixedAnalysisEngine, "analyze", side_effect=failure),
        patch("rakuxq_api.main.analysis_engine", FixedAnalysisEngine()),
    ):
        response = client.post(
            "/v1/solve", files={"image": ("board.png", b"image", "image/png")},
            data={"side_to_move": "red"},
        )
    payload = response.json()
    assert response.status_code == 200
    assert payload["status"] == "partial_success"
    assert payload["fen"] == START_FEN
    assert payload["recognition"]["status"] == "accepted"
    assert payload["analysis"] is None
    assert payload["error"] == {
        "code": code, "http_status": http_status, "message": payload["display_text"],
    }
    assert "局面已识别" in payload["display_text"]


def test_fen_solution_conflict_returns_422_with_a_specific_code():
    response = client.post(
        "/v1/solutions", json={"fen": "5k3/9/9/9/9/9/4r4/9/9/4K4 b"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "SIDE_TO_MOVE_CONFLICT"


@pytest.mark.parametrize("route", ["/v1/solutions", "/v1/analyses", "/api/lab/analyses"])
def test_terminal_results_have_a_winner_and_display_text(route):
    with patch("rakuxq_api.main.analysis_engine", PikafishEngine("", "")):
        response = client.post(
            route,
            headers={"Origin": "http://testserver"},
            json={"fen": "4k4/3RR4/9/9/9/9/9/9/9/5K3 b"},
        )
    assert response.status_code == 200
    payload = response.json()
    assert payload["best_move"] is None
    assert payload["position"]["terminal_reason"] == "checkmate"
    assert payload["position"]["winner"] == "red"
    assert payload["display_text"] == "黑方已将死，红方获胜。"
    assert payload["status"] == ("accepted" if route == "/v1/solutions" else "terminal")
