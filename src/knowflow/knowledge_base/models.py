from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str = Field(pattern=r"^[0-9a-f]{8}$")
    title: str = Field(min_length=1)
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: str = Field(min_length=1)
    updated_at: date


class RegisteredDocument(DocumentMetadata):
    source_path: str = Field(min_length=1)

    def node_metadata(self) -> dict[str, str]:
        return self.model_dump(mode="json")
