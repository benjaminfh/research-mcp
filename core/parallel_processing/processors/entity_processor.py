"""
Base processor with automatic entity management.

Provides default implementations of entity management methods using
the generic EntityDatabase, eliminating boilerplate code.
"""

from abc import abstractmethod
from typing import Dict, Any, Type, Optional
from sqlmodel import SQLModel, Session, select

from .base import Processor
from ..job_management.db_accessor import get_parallel_db


class EntityProcessor(Processor):
    """
    Base processor that automatically handles entity management.

    Subclasses only need to:
    1. Define their entity model (Paper, Image, etc.)
    2. Implement process(), get_metadata_model(), serialize_result(), validate_result()
    3. Optionally override entity management methods for custom behavior

    The database operations are handled automatically.
    """

    def __init__(self):
        """Initialize processor with SQLModel engine."""
        self.db = get_parallel_db()

        # Tables are created automatically by SQLModel.metadata.create_all()
        # which is called in get_parallel_db()


    def update_entity_after_processing(self, entity_id: str, result, session: Optional[Session] = None) -> None:
        """Update entity with processing results.

        Args:
            entity_id: ID of entity to update
            result: ProcessingResult object containing processing results to apply
            session: Optional SQLModel session. If provided, uses existing session.
                    If None, creates a new session (for backward compatibility).
        """
        entity_model = self.get_entity_model()

        # Use provided session or create new one
        if session is not None:
            # Use existing session - caller manages transaction
            self._update_entity_in_session(session, entity_model, entity_id, result)
        else:
            # Create new session for backward compatibility
            with Session(self.db.engine) as new_session:
                self._update_entity_in_session(new_session, entity_model, entity_id, result)
                new_session.commit()

    def _update_entity_in_session(self, session: Session, entity_model: Type[SQLModel], entity_id: str, result) -> None:
        """Update entity within an existing session."""
        # Fetch entity by primary key
        statement = select(entity_model).where(entity_model.identifier == entity_id)
        entity = session.exec(statement).first()

        if not entity:
            raise ValueError(f"Entity {entity_id} not found - cannot update after processing")

        # Update entity with processing results
        updated_data = self._apply_processing_results(entity, result)

        # Update entity fields
        for key, value in updated_data.items():
            if hasattr(entity, key):
                setattr(entity, key, value)

        session.add(entity)

    # Abstract methods that subclasses must implement

    @abstractmethod
    def get_entity_model(self) -> Type[SQLModel]:
        """Return the SQLModel for this processor's entity."""
        pass

    # Helper methods that subclasses can override

    def _apply_processing_results(self, entity: SQLModel, result) -> Dict[str, Any]:
        """
        Apply processing results to entity.

        Default implementation updates status based on success/failure.
        Subclasses can override for custom logic.

        Args:
            entity: The entity to update
            result: ProcessingResult object containing results

        Returns:
            Dictionary of updated entity fields
        """
        entity_dict = entity.model_dump()

        # Generic status update based on ProcessingResult
        if result.is_success:
            entity_dict["status"] = "COMPLETED"
            # Apply any result_data fields that match entity fields
            for key, value in result.result_data.items():
                if key in entity_dict and key not in ["status"]:
                    entity_dict[key] = value
        else:
            entity_dict["status"] = "ERROR"

        return entity_dict

