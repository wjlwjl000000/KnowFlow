import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from knowflow.knowledge_base.models import DocumentMetadata, RegisteredDocument


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate source_path: {key}")
        result[key] = value
    return result


class DocumentRegistry:
    def __init__(self, path: Path, documents: dict[str, RegisteredDocument]) -> None:
        self._path = path
        self._documents = documents

    @classmethod
    def load(cls, path: str | Path) -> "DocumentRegistry":
        registry_path = Path(path)
        with registry_path.open(encoding="utf-8") as registry_file:
            raw_documents = json.load(registry_file, object_pairs_hook=_reject_duplicate_keys)

        documents: dict[str, RegisteredDocument] = {}
        doc_ids: set[str] = set()
        for source_path, raw_metadata in raw_documents.items():
            metadata = DocumentMetadata.model_validate(raw_metadata)
            if metadata.doc_id in doc_ids:
                raise ValueError(f"duplicate doc_id: {metadata.doc_id}")
            doc_ids.add(metadata.doc_id)
            document = RegisteredDocument(
                **metadata.model_dump(), source_path=source_path
            )
            cls._validate_source_path(registry_path, source_path)
            documents[source_path] = document
        return cls(registry_path, documents)

    def list(self) -> list[RegisteredDocument]:
        return list(self._documents.values())

    def get(self, source_path: str) -> RegisteredDocument:
        return self._documents[source_path]

    def add(self, source_path: str, **metadata_without_doc_id: object) -> RegisteredDocument:
        if source_path in self._documents:
            raise ValueError(f"source_path already registered: {source_path}")

        doc_id = uuid4().hex[:8]
        if any(document.doc_id == doc_id for document in self._documents.values()):
            raise ValueError(f"duplicate doc_id: {doc_id}")

        metadata = DocumentMetadata.model_validate(
            {**metadata_without_doc_id, "doc_id": doc_id}
        )
        document = RegisteredDocument(**metadata.model_dump(), source_path=source_path)
        updated_documents = {**self._documents, source_path: document}
        self._write(updated_documents)
        self._documents = updated_documents
        return document

    def update(self, source_path: str, **changes: object) -> RegisteredDocument:
        if "doc_id" in changes:
            raise ValueError("doc_id cannot be changed")

        current = self.get(source_path)
        metadata = DocumentMetadata.model_validate(
            {**current.model_dump(mode="json", exclude={"source_path"}), **changes}
        )
        document = RegisteredDocument(**metadata.model_dump(), source_path=source_path)
        updated_documents = {**self._documents, source_path: document}
        self._write(updated_documents)
        self._documents = updated_documents
        return document

    def _write(self, documents: dict[str, RegisteredDocument]) -> None:
        payload: dict[str, dict[str, object]] = {}
        doc_ids: set[str] = set()
        for source_path, document in documents.items():
            metadata = DocumentMetadata.model_validate(
                document.model_dump(mode="json", exclude={"source_path"})
            )
            RegisteredDocument(**metadata.model_dump(), source_path=source_path)
            self._validate_source_path(self._path, source_path)
            if metadata.doc_id in doc_ids:
                raise ValueError(f"duplicate doc_id: {metadata.doc_id}")
            doc_ids.add(metadata.doc_id)
            payload[source_path] = metadata.model_dump(mode="json")

        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                json.dump(payload, temporary_file, ensure_ascii=False, indent=2)
                temporary_file.write("\n")
            os.replace(temporary_path, self._path)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()

    @staticmethod
    def _validate_source_path(registry_path: Path, source_path: str) -> None:
        relative_source_path = Path(source_path)
        if relative_source_path.is_absolute():
            raise ValueError(f"source_path must be relative: {source_path}")

        registry_directory = registry_path.parent.resolve()
        document_path = (registry_directory / relative_source_path).resolve()
        if not document_path.is_relative_to(registry_directory):
            raise ValueError(f"source_path is outside registry directory: {source_path}")
        if not document_path.is_file():
            raise ValueError(f"source_path file does not exist: {source_path}")
