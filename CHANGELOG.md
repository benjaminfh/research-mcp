# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2025-10-01

### Initial Open Source Release

First public release of Research MCP Server - a production-ready Model Context Protocol (MCP) server for academic paper search and retrieval.

#### Added
- **Multi-Source Search**: Query 250M+ papers across OpenAlex, Semantic Scholar, ArXiv, PDF Mirrors, and Unpaywall
- **Parallel Processing**: Background PDF processing with worker pools and job queues
- **Enterprise Security**: JWT authentication and secure token validation
- **Smart Text Extraction**: Docling-powered PDF processing with structured content extraction
- **Production Ready**: HTTP/stdio transport modes with systematic logging
- **MCP Tools**:
  - `search`: Natural language search across multiple academic repositories
  - `fetch`: Retrieve full paper content with automatic PDF processing
- **Deployment Support**:
  - Automated Vultr deployment scripts
  - Systemd service configuration
  - SSL/TLS certificate management
  - Environment-based configuration
- **Documentation**:
  - Comprehensive README with setup instructions
  - Contributing guidelines
  - Security policy
  - Deployment guide

#### Features
- **Search Orchestrator**: Intelligent ranking and filtering of results
- **Background Prefetching**: Automatic prefetch of top results for faster access
- **Entity Management**: Automatic CRUD operations for papers and jobs
- **Configuration Validation**: Startup validation with detailed error messages
- **Multiple Repository Support**:
  - OpenAlex (250M+ papers)
  - Semantic Scholar (200M+ papers with AI-enhanced metadata)
  - ArXiv (2M+ preprints)
  - PDF Mirrors (configurable mirror network)
  - Unpaywall (50M+ open access papers)
  - Local Files (cached content)

#### Technical Details
- Python 3.12+ support (tested with 3.13)
- FastMCP framework for MCP protocol implementation
- SQLite database for paper and job management
- Async/await architecture for high performance
- Comprehensive test suite with pytest
- Type hints throughout codebase

---

## Release Notes

This is the first public release of Research MCP Server. The codebase has been battle-tested in production use and is ready for wider adoption.

### Breaking Changes
None (initial release)

### Migration Guide
N/A (initial release)

### Known Issues
None at release time

### Future Roadmap
- Enhanced caching strategies
- Additional paper repositories
- Advanced search filters
- Performance optimizations
- GraphQL API support

---

[1.0.0]: https://github.com/benjaminfh/research-mcp/releases/tag/v1.0.0
