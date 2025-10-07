"""
Custom SQLAlchemy TypeDecorators for JSON serialization.

Provides automatic serialization/deserialization of Pydantic models
when storing them in JSON columns in the database.
"""

from typing import Type, Optional, List, Dict, Any
from sqlalchemy import JSON
from sqlalchemy.types import TypeDecorator


class PydanticType(TypeDecorator):
    """SQLAlchemy type for storing Pydantic models as JSON."""
    impl = JSON
    cache_ok = True

    def __init__(self, pydantic_type: Type):
        super().__init__()
        self.pydantic_type = pydantic_type

    def process_bind_param(self, value, dialect) -> Optional[List[Dict]]:
        """Convert Pydantic model(s) to dict/JSON when writing to DB."""
        if value is None:
            return None

        # Handle lists of Pydantic models
        if isinstance(value, list):
            return [
                item.model_dump(mode="json") if hasattr(item, 'model_dump') else item
                for item in value
            ]

        # Handle single Pydantic model
        if hasattr(value, 'model_dump'):
            return value.model_dump(mode="json")

        return value

    def process_result_value(self, value, dialect):
        """Convert dict/JSON back to Pydantic model(s) when reading from DB."""
        if value is None:
            return []

        # Handle lists - reconstruct Pydantic objects on read
        if isinstance(value, list):
            return [
                self.pydantic_type(**item) if isinstance(item, dict) else item
                for item in value
            ]

        return value