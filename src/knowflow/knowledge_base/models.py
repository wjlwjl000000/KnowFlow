from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    doc_id: str = Field(pattern=r"^[0-9a-f]{8}$")
    title: NonEmptyText
    status: Literal["active", "inactive"]
    doc_type: Literal["policy", "process", "faq", "api_reference", "other"]
    version: NonEmptyText
    updated_at: date


class RegisteredDocument(DocumentMetadata):
    source_path: str = Field(min_length=1)

    def node_metadata(self) -> dict[str, str]:
        return self.model_dump(mode="json")
