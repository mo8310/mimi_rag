from typing import Optional

from pydantic import BaseModel, Field


class DataChunk(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    chunk_text: str = Field(..., min_length=1)
    chunk_metadata: dict
    chunk_order: int = Field(..., ge=0)
    chunk_project_id: str