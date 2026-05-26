from datetime import date

import pytest
from pydantic import ValidationError

from knowflow.contracts.retrieval import NodeMetadata


class TestNodeMetadata:
    def test_validates_all_required_fields(self) -> None:
        metadata = NodeMetadata(
            doc_id="0f4a9b21",
            title="星环科技员工手册",
            source_path="documents/test.md",
            status="active",
            doc_type="policy",
            version="v1.0",
            updated_at=date.today(),
        )
        assert metadata.doc_id == "0f4a9b21"
        assert metadata.title == "星环科技员工手册"
        assert metadata.source_path == "documents/test.md"
        assert metadata.status == "active"
        assert metadata.doc_type == "policy"
        assert metadata.version == "v1.0"
        assert metadata.updated_at == date.today()

    def test_rejects_invalid_doc_id_pattern(self) -> None:
        with pytest.raises(ValidationError):
            NodeMetadata(
                doc_id="not-a-valid-id",
                title="Test",
                source_path="documents/test.md",
                status="active",
                doc_type="policy",
                version="v1.0",
                updated_at=date.today(),
            )

    def test_rejects_invalid_status(self) -> None:
        with pytest.raises(ValidationError):
            NodeMetadata(
                doc_id="0f4a9b21",
                title="Test",
                source_path="documents/test.md",
                status="unknown",
                doc_type="policy",
                version="v1.0",
                updated_at=date.today(),
            )

    def test_rejects_invalid_doc_type(self) -> None:
        with pytest.raises(ValidationError):
            NodeMetadata(
                doc_id="0f4a9b21",
                title="Test",
                source_path="documents/test.md",
                status="active",
                doc_type="invalid_type",
                version="v1.0",
                updated_at=date.today(),
            )

    def test_rejects_empty_title(self) -> None:
        with pytest.raises(ValidationError):
            NodeMetadata(
                doc_id="0f4a9b21",
                title="",
                source_path="documents/test.md",
                status="active",
                doc_type="policy",
                version="v1.0",
                updated_at=date.today(),
            )

    def test_rejects_empty_source_path(self) -> None:
        with pytest.raises(ValidationError):
            NodeMetadata(
                doc_id="0f4a9b21",
                title="Test",
                source_path="",
                status="active",
                doc_type="policy",
                version="v1.0",
                updated_at=date.today(),
            )

    def test_rejects_empty_version(self) -> None:
        with pytest.raises(ValidationError):
            NodeMetadata(
                doc_id="0f4a9b21",
                title="Test",
                source_path="documents/test.md",
                status="active",
                doc_type="policy",
                version="",
                updated_at=date.today(),
            )

    def test_model_dump_contains_all_seven_fields(self) -> None:
        metadata = NodeMetadata(
            doc_id="0f4a9b21",
            title="Test",
            source_path="documents/test.md",
            status="active",
            doc_type="policy",
            version="v1.0",
            updated_at=date.today(),
        )
        dump = metadata.model_dump(mode="json")
        assert set(dump.keys()) == {
            "doc_id",
            "title",
            "source_path",
            "status",
            "doc_type",
            "version",
            "updated_at",
        }

    def test_serializes_date_as_string_in_json_mode(self) -> None:
        metadata = NodeMetadata(
            doc_id="0f4a9b21",
            title="Test",
            source_path="documents/test.md",
            status="active",
            doc_type="policy",
            version="v1.0",
            updated_at=date(2026, 5, 24),
        )
        dump = metadata.model_dump(mode="json")
        assert dump["updated_at"] == "2026-05-24"

    def test_accepts_valid_doc_type_faq(self) -> None:
        metadata = NodeMetadata(
            doc_id="0f4a9b21",
            title="FAQ",
            source_path="documents/faq.md",
            status="active",
            doc_type="faq",
            version="v1.0",
            updated_at=date.today(),
        )
        assert metadata.doc_type == "faq"

    def test_accepts_valid_doc_type_api_reference(self) -> None:
        metadata = NodeMetadata(
            doc_id="0f4a9b21",
            title="API",
            source_path="documents/api.md",
            status="inactive",
            doc_type="api_reference",
            version="v1.0",
            updated_at=date.today(),
        )
        assert metadata.doc_type == "api_reference"

    def test_accepts_inactive_status(self) -> None:
        metadata = NodeMetadata(
            doc_id="0f4a9b21",
            title="Inactive Doc",
            source_path="documents/inactive.md",
            status="inactive",
            doc_type="other",
            version="v1.0",
            updated_at=date.today(),
        )
        assert metadata.status == "inactive"
