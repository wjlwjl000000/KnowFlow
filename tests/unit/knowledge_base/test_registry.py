import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from knowflow.knowledge_base.registry import DocumentRegistry


def metadata(doc_id: str, status: str = "active") -> dict[str, str]:
    return {
        "doc_id": doc_id,
        "title": "Employee Handbook",
        "status": status,
        "doc_type": "policy",
        "version": "v1.0",
        "updated_at": "2026-05-24",
    }


def write_registry(path: Path, contents: dict[str, dict[str, str]]) -> None:
    path.write_text(json.dumps(contents), encoding="utf-8")


def write_document(registry_path: Path, source_path: str) -> None:
    document_path = registry_path.parent / source_path
    document_path.parent.mkdir(parents=True, exist_ok=True)
    document_path.write_text("# Document\n", encoding="utf-8")


def test_node_metadata_includes_source_path_derived_from_json_key(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)

    registry = DocumentRegistry.load(path)

    assert registry.get(source_path).node_metadata()["source_path"] == source_path


def test_list_includes_active_and_inactive_documents_in_loaded_order(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_document(path, "documents/active.md")
    write_document(path, "documents/inactive.md")
    write_registry(
        path,
        {
            "documents/active.md": metadata("0f4a9b21"),
            "documents/inactive.md": metadata("b73c1e6a", status="inactive"),
        },
    )

    registry = DocumentRegistry.load(path)

    assert [document.source_path for document in registry.list()] == [
        "documents/active.md",
        "documents/inactive.md",
    ]


def test_get_raises_key_error_for_unknown_source_path(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_registry(path, {"documents/active.md": metadata("0f4a9b21")})
    write_document(path, "documents/active.md")

    registry = DocumentRegistry.load(path)

    with pytest.raises(KeyError):
        registry.get("documents/missing.md")


def test_update_preserves_existing_doc_id(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)
    registry = DocumentRegistry.load(path)

    updated = registry.update(source_path, title="Revised Employee Handbook")

    assert updated.doc_id == "0f4a9b21"
    assert updated.title == "Revised Employee Handbook"
    assert json.loads(path.read_text(encoding="utf-8"))[source_path]["doc_id"] == "0f4a9b21"


def test_load_rejects_invalid_doc_id(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_registry(path, {"documents/employee_handbook.md": metadata("not-an-id")})

    with pytest.raises(ValidationError):
        DocumentRegistry.load(path)


def test_load_rejects_source_path_persisted_in_metadata_value(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    raw_metadata = {**metadata("0f4a9b21"), "source_path": source_path}
    write_registry(path, {source_path: raw_metadata})
    write_document(path, source_path)

    with pytest.raises(ValidationError):
        DocumentRegistry.load(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", ""),
        ("title", "   "),
        ("title", "\t"),
        ("version", ""),
        ("version", "   "),
        ("version", "\t"),
    ],
)
def test_load_rejects_empty_required_metadata_fields(
    tmp_path: Path, field: str, value: str
):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    raw_metadata = metadata("0f4a9b21")
    raw_metadata[field] = value
    write_registry(path, {source_path: raw_metadata})
    write_document(path, source_path)

    with pytest.raises(ValidationError):
        DocumentRegistry.load(path)


def test_load_rejects_empty_source_path(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_registry(path, {"": metadata("0f4a9b21")})

    with pytest.raises(ValidationError):
        DocumentRegistry.load(path)


def test_load_rejects_duplicate_source_path_key_in_json_text(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    raw_metadata = json.dumps(metadata("0f4a9b21"))
    path.write_text(
        f'{{"{source_path}": {raw_metadata}, "{source_path}": {raw_metadata}}}',
        encoding="utf-8",
    )
    write_document(path, source_path)

    with pytest.raises(ValueError, match="duplicate source_path"):
        DocumentRegistry.load(path)


def test_load_rejects_missing_source_path_file(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_registry(path, {"documents/missing.md": metadata("0f4a9b21")})

    with pytest.raises(ValueError, match="does not exist"):
        DocumentRegistry.load(path)


def test_load_rejects_source_path_that_is_a_directory(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents"
    (tmp_path / source_path).mkdir()
    write_registry(path, {source_path: metadata("0f4a9b21")})

    with pytest.raises(ValueError, match="file"):
        DocumentRegistry.load(path)


def test_load_rejects_absolute_source_path(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = str(tmp_path / "absolute.md")
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)

    with pytest.raises(ValueError, match="relative"):
        DocumentRegistry.load(path)


def test_load_rejects_source_path_outside_registry_directory(tmp_path: Path):
    registry_directory = tmp_path / "registry"
    registry_directory.mkdir()
    path = registry_directory / "documents.json"
    source_path = "../outside.md"
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)

    with pytest.raises(ValueError, match="outside"):
        DocumentRegistry.load(path)


def test_load_rejects_duplicate_doc_id(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_document(path, "documents/one.md")
    write_document(path, "documents/two.md")
    write_registry(
        path,
        {
            "documents/one.md": metadata("0f4a9b21"),
            "documents/two.md": metadata("0f4a9b21"),
        },
    )

    with pytest.raises(ValueError, match="duplicate doc_id"):
        DocumentRegistry.load(path)


def test_add_persists_metadata_without_source_path_and_generates_doc_id(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_registry(path, {})
    registry = DocumentRegistry.load(path)
    source_path = "documents/new_policy.md"
    write_document(path, source_path)

    added = registry.add(
        source_path,
        title="New Policy",
        status="active",
        doc_type="policy",
        version="v1.0",
        updated_at="2026-05-25",
    )

    stored = json.loads(path.read_text(encoding="utf-8"))[source_path]
    assert added.source_path == source_path
    assert stored["doc_id"] == added.doc_id
    assert "source_path" not in stored
    assert len(added.doc_id) == 8
    assert all(character in "0123456789abcdef" for character in added.doc_id)


def test_add_rejects_duplicate_source_path(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)
    registry = DocumentRegistry.load(path)

    with pytest.raises(ValueError, match="already registered"):
        registry.add(
            source_path,
            title="New Policy",
            status="active",
            doc_type="policy",
            version="v1.0",
            updated_at="2026-05-25",
        )


def test_add_rejects_missing_source_path_file(tmp_path: Path):
    path = tmp_path / "documents.json"
    write_registry(path, {})
    registry = DocumentRegistry.load(path)

    with pytest.raises(ValueError, match="does not exist"):
        registry.add(
            "documents/missing.md",
            title="New Policy",
            status="active",
            doc_type="policy",
            version="v1.0",
            updated_at="2026-05-25",
        )


def test_loaded_document_cannot_be_mutated_through_registry_views(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)
    registry = DocumentRegistry.load(path)

    for document in (registry.get(source_path), registry.list()[0]):
        with pytest.raises(ValidationError, match="frozen"):
            document.title = ""


def test_add_rejects_mutated_invalid_metadata_before_writing(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    original_contents = {source_path: metadata("0f4a9b21")}
    write_registry(path, original_contents)
    write_document(path, source_path)
    registry = DocumentRegistry.load(path)
    object.__setattr__(registry.get(source_path), "title", "")
    write_document(path, "documents/new_policy.md")

    with pytest.raises(ValidationError):
        registry.add(
            "documents/new_policy.md",
            title="New Policy",
            status="active",
            doc_type="policy",
            version="v1.0",
            updated_at="2026-05-25",
        )

    assert json.loads(path.read_text(encoding="utf-8")) == original_contents


def test_update_rejects_mutated_duplicate_doc_id_before_writing(tmp_path: Path):
    path = tmp_path / "documents.json"
    original_contents = {
        "documents/one.md": metadata("0f4a9b21"),
        "documents/two.md": metadata("b73c1e6a"),
    }
    write_registry(path, original_contents)
    write_document(path, "documents/one.md")
    write_document(path, "documents/two.md")
    registry = DocumentRegistry.load(path)
    object.__setattr__(registry.get("documents/two.md"), "doc_id", "0f4a9b21")

    with pytest.raises(ValueError, match="duplicate doc_id"):
        registry.update("documents/one.md", title="Revised Employee Handbook")

    assert json.loads(path.read_text(encoding="utf-8")) == original_contents


def test_update_rejects_doc_id_change(tmp_path: Path):
    path = tmp_path / "documents.json"
    source_path = "documents/employee_handbook.md"
    write_registry(path, {source_path: metadata("0f4a9b21")})
    write_document(path, source_path)
    registry = DocumentRegistry.load(path)

    with pytest.raises(ValueError, match="doc_id"):
        registry.update(source_path, doc_id="b73c1e6a")
