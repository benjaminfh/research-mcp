# Parallel Processing System Architecture

## Directory Structure

```
core/parallel_processing/
├── models/                     # Data models
│   ├── __init__.py
│   └── job_models.py          # ProcessingJob, JobStatus, JobType, EntityStatus
│
├── db_interfaces/             # Database interfaces
│   ├── __init__.py
│   ├── jobs_db.py            # Core job tracking (ParallelProcessingDB)
│   └── entity_accessor.py    # Generic entity CRUD (EntityTableAccessor)
│
├── processors/               # Processing implementations
│   ├── __init__.py
│   ├── base.py              # Abstract Processor interface
│   ├── entity_processor.py  # Base class with automatic entity management
│   ├── pdf_processor.py     # PDF processor with automatic entity management
│   └── mock_processor.py    # Mock processor for testing
│
├── worker.py                # Individual workers
├── worker_pool.py          # Worker pool management
├── queue_router.py         # Job routing logic
├── parallel_queue_manager.py  # Main orchestrator
├── config.py               # Configuration
└── queue_definitions.py    # Queue definitions
```

## Key Components

### 1. Database Interfaces (`db_interfaces/`)

**`jobs_db.py`** - Core job tracking database
- **Pure job management** - only handles ProcessingJob lifecycle
- Job queuing, status updates, completion tracking
- Entity-level locking for concurrent safety
- **No entity-specific logic** - clean separation of concerns

**`entity_accessor.py`** - Generic entity table accessor
- **Automatic CRUD** for any Pydantic model
- **Automatic table creation** from model schema
- **Automatic JSON handling** for complex fields
- **Zero manual SQL** required

### 2. Models (`models/`)

**`job_models.py`** - Core parallel processing models
- `ProcessingJob` - Individual job representation
- `JobStatus`, `JobType` - Job state enums
- `EntityStatus` - Unified entity + job status

### 3. Processors (`processors/`)

**`base.py`** - Abstract processor interface
- Defines the contract all processors must implement
- Includes both processing methods and entity management methods

**`entity_processor.py`** - Base class with automatic entity management
- **Inherit from this for new processors**
- Automatic database operations
- Default entity status checking
- Override methods for custom behavior

**Processor Architecture:**

All processors now use automatic entity management through EntityProcessor base class:
- Automatic table creation from Pydantic models
- Automatic CRUD operations via EntityTableAccessor
- Zero manual SQL required
- Simplified development and maintenance

## Creating New Processors

### Creating Entity-based Processors
```python
class MyProcessor(EntityProcessor):
    def get_entity_model(self):
        class MyEntity(BaseModel):
            entity_id: str
            data: str
            status: str = "pending"
        return MyEntity

    def process(self, job):
        return {"status": "success", "data": "processed"}

    # Optional: Override entity result processing
    def _apply_processing_results(self, entity, result):
        entity_dict = entity.model_dump()
        entity_dict["status"] = "completed" if result.get("status") == "success" else "error"
        return entity_dict
```

### Creating Simple Processors
```python
class MyProcessor(Processor):
    def process(self, job):
        return {"status": "success", "data": "processed"}

    def get_lock_key(self, job):
        return None  # No locking needed

    def get_metadata_model(self):
        return MyMetadata

    def serialize_result(self, result):
        return {"data": result.get("data", "")}

    def validate_result(self, result):
        return result.get("status") == "success"
```

## Usage Examples

```python
# Get database interfaces
from core.parallel_processing.db_interfaces import get_parallel_db, create_entity_accessor

# Get models
from core.parallel_processing.models import ProcessingJob, EntityStatus

# Create processors
from core.parallel_processing.processors.entity_processor import EntityProcessor

# Use the system
from core.parallel_processing import get_parallel_queue_manager
```

## Benefits

1. **Separation of Concerns**
   - Jobs database handles job lifecycle
   - Entity database handles domain data
   - Clear boundaries and responsibilities

2. **Automatic Entity Management**
   - Zero boilerplate for new processors
   - Consistent behavior across all entity types
   - Type-safe operations with Pydantic models

3. **Scalability**
   - Easy to add new entity types (Images, Videos, etc.)
   - Consistent patterns across all processors
   - Generic interfaces support any domain model

4. **Developer Experience**
   - New processors in ~20 lines instead of ~200
   - Focus on business logic, not database operations
   - Automatic table creation from models