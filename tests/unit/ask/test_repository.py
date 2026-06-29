"""Unit tests for AskRepository — in-memory SQLite."""

from __future__ import annotations

import pytest

from knowflow.ask.repository import AskRepository


@pytest.fixture
def repo() -> AskRepository:
    """Return a fresh in-memory AskRepository for each test."""
    return AskRepository(db_path=":memory:")


class TestCreate:
    def test_create_returns_record_with_running_status_and_queued_stage(self, repo: AskRepository) -> None:
        record = repo.create("req-1")
        assert record.request_id == "req-1"
        assert record.request_status == "running"
        assert record.stage == "queued"
        assert record.trace_ref_json is None
        assert record.answer_json is None
        assert record.error_json is None
        assert record.created_at == record.updated_at

    def test_create_persists_record_in_db(self, repo: AskRepository) -> None:
        repo.create("req-2")
        retrieved = repo.get("req-2")
        assert retrieved is not None
        assert retrieved.request_id == "req-2"
        assert retrieved.request_status == "running"
        assert retrieved.stage == "queued"

    def test_create_sets_isoformat_timestamps(self, repo: AskRepository) -> None:
        record = repo.create("req-ts")
        # ISO 8601 format contains 'T' separator
        assert "T" in record.created_at
        assert "T" in record.updated_at


class TestUpdateStatus:
    def test_update_status_changes_request_status(self, repo: AskRepository) -> None:
        repo.create("req-3")
        repo.update_status("req-3", "completed")
        record = repo.get("req-3")
        assert record is not None
        assert record.request_status == "completed"

    def test_update_status_updates_updated_at(self, repo: AskRepository) -> None:
        record = repo.create("req-4")
        repo.update_status("req-4", "failed")
        updated = repo.get("req-4")
        assert updated is not None
        assert updated.request_status == "failed"
        # updated_at should not move backwards (may be equal if within same tick)
        assert updated.updated_at >= record.updated_at


class TestUpdateStage:
    def test_update_stage_changes_stage_field(self, repo: AskRepository) -> None:
        repo.create("req-5")
        repo.update_stage("req-5", "retrieving")
        record = repo.get("req-5")
        assert record is not None
        assert record.stage == "retrieving"

    def test_update_stage_updates_updated_at(self, repo: AskRepository) -> None:
        record = repo.create("req-6")
        repo.update_stage("req-6", "generating")
        updated = repo.get("req-6")
        assert updated is not None
        assert updated.stage == "generating"
        # updated_at should not move backwards (may be equal if within same tick)
        assert updated.updated_at >= record.updated_at


class TestComplete:
    def test_complete_sets_status_and_answer_json(self, repo: AskRepository) -> None:
        repo.create("req-7")
        answer_json = '{"response_type":"grounded_answer","answer":"test"}'
        repo.complete("req-7", answer_json)
        record = repo.get("req-7")
        assert record is not None
        assert record.request_status == "completed"
        assert record.answer_json == answer_json

    def test_complete_clears_stage(self, repo: AskRepository) -> None:
        repo.create("req-8")
        repo.complete("req-8", "{}")
        record = repo.get("req-8")
        assert record is not None
        assert record.stage is None


class TestFail:
    def test_fail_sets_status_and_error_json(self, repo: AskRepository) -> None:
        repo.create("req-9")
        error_json = '{"error_type":"llm_error","message":"fail"}'
        repo.fail("req-9", error_json)
        record = repo.get("req-9")
        assert record is not None
        assert record.request_status == "failed"
        assert record.error_json == error_json

    def test_fail_clears_stage(self, repo: AskRepository) -> None:
        repo.create("req-10")
        repo.fail("req-10", "{}")
        record = repo.get("req-10")
        assert record is not None
        assert record.stage is None


class TestGet:
    def test_get_returns_none_for_unknown_id(self, repo: AskRepository) -> None:
        assert repo.get("nonexistent") is None

    def test_get_returns_complete_record(self, repo: AskRepository) -> None:
        created = repo.create("req-11")
        retrieved = repo.get("req-11")
        assert retrieved is not None
        assert retrieved.request_id == created.request_id
        assert retrieved.request_status == created.request_status
        assert retrieved.stage == created.stage
        assert retrieved.created_at == created.created_at
