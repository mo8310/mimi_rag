
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Project(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    project_id: str = Field(..., min_length=1)

    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True
    )

    @field_validator("project_id")
    @classmethod
    def validate_project_id(cls, value: str) -> str:
        if not value:
            raise ValueError("project_id must not be empty")
        return value

    @classmethod
    def get_indexes(cls):
        return [
            {
                "key": [("project_id", 1)],
                "unique": True,
                "name": "unique_project_id_index",
            }
        ]
