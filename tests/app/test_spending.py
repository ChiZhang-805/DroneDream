"""Offline spending reservations; no real credentials, calls, or billing claims."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from dronedream_agent_core.model_harness.spending import (
    INPUT_RATE,
    OUTPUT_RATE,
    SpendingError,
    create_budget,
    reserve_request,
)


def budget(tmp_path, monkeypatch, *, ceiling="1", spent="0"):
    path = tmp_path / "spending.sqlite3"
    create_budget(path, ceiling_usd=ceiling, spent_usd=spent)
    monkeypatch.setenv("DRONEDREAM_API_BUDGET", str(path))
    return path


def reserve(**changes):
    return reserve_request(SimpleNamespace(name="openai", model="gpt-5.4", base_url=None),
                           {"input": "local fixture", "max_output_tokens": 1152, **changes})


def spent(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT spent FROM budget").fetchone()[0]


def response(*, incoming=100, outgoing=10, **changes):
    return SimpleNamespace(id="response-fixture", usage=SimpleNamespace(
        input_tokens=incoming, output_tokens=outgoing), **changes)


@pytest.mark.parametrize("key", ["max_output_tokens", "max_completion_tokens"])
def test_only_short_verdict_can_fit_remaining_budget(tmp_path, monkeypatch, key):
    from dronedream_agent_core.contracts import CompletionAssessment
    from dronedream_agent_core.model_harness.model_port import _reserve_call

    path = budget(tmp_path, monkeypatch, ceiling="0.10")
    settings = SimpleNamespace(name="openai", model="gpt-5.4", base_url=None)
    request = {key: 1152, "input": "complete evidence"}
    with pytest.raises(SpendingError, match="MODEL_BUDGET_EXHAUSTED"):
        _reserve_call(settings, request, object)
    assert spent(path) == 0 and request[key] == 1152
    _reserve_call(settings, request, CompletionAssessment)
    assert request[key] == 640 and request["input"] == "complete evidence"
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT output_bound FROM reservations").fetchall() == [(640,)]
    before = spent(path)
    with pytest.raises(SpendingError, match="MODEL_BUDGET_EXHAUSTED"):
        _reserve_call(settings, {**request, key: 1152}, CompletionAssessment)
    assert spent(path) == before <= 100_000_000


def test_restarts_and_concurrent_calls_share_the_ceiling(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch, ceiling="0.30", spent="0.05")

    def attempt(_):
        try:
            return reserve()
        except SpendingError as error:
            assert str(error) == "MODEL_BUDGET_EXHAUSTED"
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        reservations = list(pool.map(attempt, range(4)))
    assert sum(item is not None for item in reservations) == 2
    assert 50_000_000 < spent(path) <= 300_000_000
    with pytest.raises(FileExistsError):
        create_budget(path, ceiling_usd="10", spent_usd="0")


def test_unknown_usage_and_timeout_never_refund(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch)
    reservation = reserve()
    before = spent(path)
    reservation.settle(SimpleNamespace(usage=None))
    assert spent(path) == before
    reserve()  # A retry is another physical request with another reservation.
    assert spent(path) == before * 2


def test_metered_usage_refunds_once_and_binds_response_context(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch)
    reservation = reserve()
    bound = spent(path)
    reservation.settle(response())
    actual = 100 * INPUT_RATE + 10 * OUTPUT_RATE
    assert spent(path) == actual < bound
    chained = reserve(previous_response_id="response-fixture")
    assert chained is not None and spent(path) > bound
    with pytest.raises(SpendingError, match="RESERVATION_INVALID"):
        reservation.settle(response())


def test_unknown_restored_context_cannot_escape_the_bound(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch)
    with pytest.raises(SpendingError, match="CONTEXT_UNKNOWN"):
        reserve(previous_response_id="foreign-response")
    assert spent(path) == 0


def test_images_reserve_patch_budget_even_when_compressed_tiny(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch)
    reserve(input=[{"type": "input_image", "image_url": "data:image/png;base64,fixture"}])
    assert spent(path) > (16_384 + 12_000) * INPUT_RATE + 1152 * OUTPUT_RATE


def test_exceeded_bound_closes_future_calls(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch)
    reservation = reserve()
    with pytest.raises(SpendingError, match="BOUND_EXCEEDED"):
        reservation.settle(response(incoming=1_000_000))
    assert spent(path) >= 1_000_000_000
    with pytest.raises(SpendingError, match="EXHAUSTED"):
        reserve()


def test_chat_usage_is_accounted_before_output_validation(tmp_path, monkeypatch):
    path = budget(tmp_path, monkeypatch)
    reservation = reserve(max_completion_tokens=1152)
    reservation.settle(SimpleNamespace(usage=SimpleNamespace(prompt_tokens=70,
                                                             completion_tokens=20)), chat=True)
    assert spent(path) == 70 * INPUT_RATE + 20 * OUTPUT_RATE


@pytest.mark.parametrize("changes", [
    {"name": "other"}, {"model": "unpriced"}, {"base_url": "https://example.invalid/v1"},
])
def test_unpriced_provider_is_rejected_before_dispatch(tmp_path, monkeypatch, changes):
    path = budget(tmp_path, monkeypatch)
    settings = {"name": "openai", "model": "gpt-5.4", "base_url": None, **changes}
    with pytest.raises(SpendingError, match="UNPRICED"):
        reserve_request(SimpleNamespace(**settings), {"max_output_tokens": 1152})
    assert spent(path) == 0


@pytest.mark.parametrize("style", ["responses", "chat-completions"])
def test_actual_port_never_dispatches_or_retries_an_unfunded_request(tmp_path, monkeypatch, style):
    from pydantic import BaseModel

    from dronedream_agent_core.model_harness.model_port import (
        ModelInvocationError,
        ProviderSettings,
        StructuredModelPort,
    )

    class Reply(BaseModel):
        summary: str

    path = budget(tmp_path, monkeypatch, ceiling="0.01")
    port = StructuredModelPort("openai", api_key="offline-test-only", settings=ProviderSettings(
        name="openai", model="gpt-5.4", base_url=None,
        api_key_env="UNUSED_TEST_KEY", api_style=style))

    def forbidden(**kwargs):
        raise AssertionError("An unfunded request reached transport")

    monkeypatch.setattr(port, "_request_client", lambda generation: SimpleNamespace(
        responses=SimpleNamespace(parse=forbidden, create=forbidden),
        chat=SimpleNamespace(completions=SimpleNamespace(create=forbidden))))
    try:
        with pytest.raises(ModelInvocationError, match="MODEL_BUDGET_EXHAUSTED") as caught:
            port.call(role="intent_parser", output_type=Reply, instructions="Offline fixture",
                      input_artifact={"task": "test"})
        assert caught.value.attempts_used == 1
        assert spent(path) == 0
    finally:
        port.close()


@pytest.mark.parametrize("protocol", ["input", "messages"])
def test_frames_reserve_patches_without_billing_transport(tmp_path, monkeypatch, protocol):
    path = budget(tmp_path, monkeypatch, ceiling="0.40")
    url = "data:image/png;base64," + "A" * 140000
    image = ({"type": "input_image", "image_url": url} if protocol == "input"
             else {"type": "image_url", "image_url": {"url": url, "detail": "auto"}})
    reserve(**{protocol: [{"role": "user", "content": [image] * 3}]})
    assert (16384 + 3 * 12000) * INPUT_RATE + 1152 * OUTPUT_RATE <= spent(path) < 300000000
    assert image["image_url"] == (url if protocol == "input" else {"url": url, "detail": "auto"})


def test_image_like_text_is_still_charged_as_text(tmp_path, monkeypatch):
    budget(tmp_path, monkeypatch, ceiling="0.4")
    part = {"type": "input_text", "text": "data:image/png;base64," + "A" * 140000}
    with pytest.raises(SpendingError, match="EXHAUSTED"):
        reserve(input=[{"role": "user", "content": [part]}])


@pytest.mark.parametrize("detail,bound", [("auto", 3000), ("high", 3000), ("original", 12000),
                                          ("low", 12000), ("unknown", 12000)])
def test_openai_inline_png_bound_preserves_highest_unknown_rate(tmp_path, monkeypatch,
                                                              detail, bound):
    path = budget(tmp_path, monkeypatch)
    image = {"type": "image_url", "image_url": {
        "url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB", "detail": detail}}
    reserve(messages=[{"role": "user", "content": [image]}])
    estimated = (spent(path) - 1152 * OUTPUT_RATE) / INPUT_RATE
    assert 16384 + bound < estimated < 16384 + bound + 2000
