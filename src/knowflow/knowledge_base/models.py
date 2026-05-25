from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class DocumentMetadata(BaseModel):
    doc_id: str = Field(pattern=r"^[0-9a-f]{8}$")
    title: str
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: str
    updated_at: date


class RegisteredDocument(DocumentMetadata):
    source_path: str

    def node_metadata(self) -> dict[str, str]:
        return self.model_dump(mode="json")
