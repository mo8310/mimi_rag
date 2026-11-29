from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional
from bson import ObjectId
from datetime import datetime

class Asset(BaseModel):
    id: Optional[ObjectId] = Field(default=None, alias="_id")
    asset_name: str = Field(..., min_length=1)
    asset_type: str = Field(..., min_length=1)
    asset_size : int = Field(ge=0,default=None)
    asset_pushed_at: datetime = Field(default_factory=datetime.utcnow)
    asset_config: dict = Field(default=None)
    asset_project_id: ObjectId
    
    class Config:
        arbitrary_types_allowed = True
        

    @classmethod
    def get_indexes(cls):
        return [
            {
                "key": [("asset_project_id", 1)],
                "unique": False,
                "name": "asset_project_id_index_1",
            },
            {
                "key": [("asset_project_id", 1), ("asset_name", 1)],
                "unique": True,
                "name": "asset_project_id_name_index_1",
            }
        ]