# Contributing to Research MCP Server

Thank you for considering contributing to Research MCP Server! This document provides guidelines and instructions for contributing.

## Code of Conduct

This project adheres to a code of conduct that all contributors are expected to follow. Please be respectful and constructive in all interactions.

## How Can I Contribute?

### Reporting Bugs

Before creating bug reports, please check existing issues to avoid duplicates. When creating a bug report, include:

- **Clear title** describing the issue
- **Detailed description** of the problem
- **Steps to reproduce** the behavior
- **Expected vs actual behavior**
- **Environment details** (OS, Python version, etc.)
- **Relevant logs or error messages**

### Suggesting Enhancements

Enhancement suggestions are tracked as GitHub issues. When creating an enhancement suggestion, include:

- **Clear title** describing the enhancement
- **Detailed description** of the proposed functionality
- **Use cases** explaining why this would be useful
- **Possible implementation** approach (if you have ideas)

### Pull Requests

1. **Fork the repository** and create your branch from `master`
2. **Follow the development setup** instructions below
3. **Make your changes** following the code style guidelines
4. **Add tests** for new functionality
5. **Update documentation** as needed
6. **Ensure all tests pass** before submitting
7. **Create a pull request** with a clear description

## Development Setup

### Prerequisites

- Python 3.12+ (3.13 recommended)
- Virtual environment tool (venv, conda, etc.)
- Git

### Initial Setup

```bash
# Clone your fork
git clone https://github.com/YOUR_USERNAME/research-mcp.git
cd research-mcp

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy environment template
cp .env.example .env
# Edit .env with your configuration
```

### Required Configuration

At minimum, configure these in your `.env`:

```bash
# Required for basic functionality
MIRROR_URLS=https://example-mirror.com
OPENALEX_EMAIL=your.email@example.com
S2_API_KEY=your_semantic_scholar_api_key

# Storage paths
MCP_STORAGE_BASE=~/.mcp-data
DATABASE_PATH=~/.mcp-data/papers.db
```

### Running the Server

```bash
# Local development (stdio mode)
python research_server.py

# Or with FastMCP
fastmcp run research_server.py
```

## Code Style Guidelines

### Python Style

- Follow [PEP 8](https://pep8.org/) style guide
- Use type hints for function parameters and return values
- Maximum line length: 100 characters
- Use meaningful variable and function names

### Imports

- All imports at the top of the file
- Group imports: standard library, third-party, local
- Use absolute imports when possible

```python
# Standard library
import os
from typing import Dict, List

# Third-party
from pydantic import BaseModel
from fastmcp import FastMCP

# Local
from core.config import DATABASE_PATH
from tools.base import PaperRepositoryBase
```

### Async/Await

- Use `async/await` for I/O operations
- Prefer async functions for network requests
- Use `asyncio` best practices

### Documentation

- Include docstrings for all public functions and classes
- Use Google-style docstrings

```python
async def search_papers(query: str, limit: int = 10) -> SearchResult:
    """
    Search for academic papers using the given query.

    Args:
        query: Natural language search query
        limit: Maximum number of results to return

    Returns:
        SearchResult object containing matching papers

    Raises:
        ValueError: If query is empty or limit is invalid
    """
    pass
```

### Error Handling

- Handle errors gracefully
- Log errors with appropriate context
- Don't silently catch exceptions
- Provide meaningful error messages

```python
try:
    result = await fetch_paper(identifier)
except PaperNotFoundError as e:
    logger.error(f"Paper not found: {identifier}", exc_info=True)
    raise
```

## Testing

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific test file
pytest tests/unit/test_openalex.py

# Run with verbose output
pytest -v
```

### Writing Tests

- Write tests for new functionality
- Include both positive and negative test cases
- Test edge cases and error conditions
- Use meaningful test names

```python
def test_search_with_valid_query_returns_results():
    """Test that search returns results for valid queries."""
    result = search_papers("machine learning")
    assert len(result.papers) > 0
    assert all(p.title for p in result.papers)

def test_search_with_empty_query_raises_error():
    """Test that search raises ValueError for empty queries."""
    with pytest.raises(ValueError):
        search_papers("")
```

### Test Coverage

- Aim for >80% test coverage for new code
- Cover critical paths and error handling
- Don't test third-party library internals

## Adding New Features

### New Data Sources

If adding a new paper repository:

1. Create new module in `tools/yoursource/`
2. Implement `PaperRepositoryBase` interface
3. Add configuration in `core/config.py`
4. Register in `tools/searcher.py`
5. Add tests in `tests/unit/test_yoursource.py`
6. Update README with new source documentation

### New Processors

If adding a new parallel processor:

1. Create processor in `core/parallel_processing/processors/`
2. Extend `EntityProcessor` base class
3. Register in queue router
4. Add tests
5. Document usage

## Commit Messages

Write clear, concise commit messages:

```
Add support for ArXiv full-text search

- Implement ArXiv API wrapper
- Add configuration for ArXiv endpoints
- Include tests for search functionality
- Update documentation
```

Format:
- First line: Brief summary (50 chars max)
- Blank line
- Detailed explanation if needed
- List specific changes with bullet points

## Pull Request Process

1. **Update documentation** for any changed functionality
2. **Add tests** that verify your changes work
3. **Ensure all tests pass** locally before submitting
4. **Update CHANGELOG.md** with your changes
5. **Request review** from maintainers
6. **Address feedback** promptly and professionally

### PR Description Template

```markdown
## Description
Brief description of what this PR does

## Type of Change
- [ ] Bug fix
- [ ] New feature
- [ ] Breaking change
- [ ] Documentation update

## Testing
How was this tested?

## Checklist
- [ ] Code follows project style guidelines
- [ ] Self-reviewed the code
- [ ] Commented complex sections
- [ ] Updated documentation
- [ ] Added tests that prove fix/feature works
- [ ] All tests pass locally
- [ ] Updated CHANGELOG.md
```

## Questions?

If you have questions about contributing, please:

1. Check existing documentation
2. Search closed issues
3. Open a new issue with the "question" label

## License

By contributing, you agree that your contributions will be licensed under the MIT License.
