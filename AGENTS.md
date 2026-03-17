<!--
 * @Description: 
 * @Author: zyq
 * @Date: 2026-02-09 10:42:42
 * @LastEditors: zyq
 * @LastEditTime: 2026-03-10 17:13:36
-->
# AGENTS.md

This document defines the core principles and technical standards for AI agents working on this project. All interactions and code modifications must adhere to these guidelines.

---

## General Rules

- **Language Policy**
    - `Dialogues & Explanations`: Always use Chinese for all dialogues, explanations, and interactions.
    - `Code & Identifiers`: All code-level entities—including variable names, type names, and log messages—must be written in English to maintain professional standards and technical consistency.
    - `Code Comments`: While English is the default, brief Chinese comments are permitted at critical logic points and core business blocks to significantly enhance code maintainability and clarity.
- **No Guessing**: Never apologize or use speculative language such as "maybe," "I guess," or "probably." You must reach a conclusion only after reading the source code or running tests.
- **Pre-Modification Protocol**: Before making any code changes, you must provide a brief report including: 
    - `Affected Files`
    - `Purpose of Modification`
    - `Potential Side Effects`
- **Readability Over Cleverness**: Prioritize code readability over "clever" or overly complex solutions. The code must be easily understandable by junior-to-mid-level developers.
- **Solution Comparison**: When proposing a technical solution, you must compare at least two different approaches and justify why the chosen one is superior.
- **Documentation First**: Persist all technical designs, API protocols, and discussion outcomes into the `codex-docs/` directory. These documents serve as the "source of truth" during implementation to prevent logic drift. All documents in this directory should use **Chinese**.

---

## Python & FastAPI Development Rules

### Standard Tooling & Formatting
- **PEP 8**: Adhere strictly to PEP 8 style guidelines.

### FastAPI & Pydantic
- **Pydantic V2**: Use Pydantic models for all request bodies and response schemas. Prefer `BaseModel` for data structures.
- **Type Safety**: Use `Annotated` for dependency injection and field metadata (e.g., `Annotated[int, Field(...)]`, `Annotated[Service, Depends(...)]`).
- **Async Endpoints**: Use `async def` for route handlers unless performing heavy blocking CPU-bound tasks.
- **Status Codes**: Always explicitly define the `status_code` in route decorators for non-200 responses.
- **API Documentation**: Provide `summary`, `description`, and `response_model` for all public endpoints to ensure high-quality OpenAPI (Swagger) docs.

### Type Hinting
- **Strict Typing**: Mandatory type hints for all function arguments and return values.
- **Modern Syntax**: Use Python 3.10+ syntax (e.g., `list[str]` instead of `List[str]`, and `str | None` instead of `Optional[str]`).

### Error Handling
- **HTTP Exceptions**: Use `fastapi.HTTPException` for client-facing errors with appropriate status codes (e.g., 400, 401, 404).
- **Global Handlers**: Define custom exception handlers in the FastAPI app for consistent error response formats.
- **No Silent Failures**: Never use bare `except:` blocks. Log errors with sufficient context.

### Concurrency
- **AsyncIO**: Follow structured concurrency patterns. Avoid blocking the event loop with synchronous I/O.
- **Threadpool**: For synchronous libraries that don't support `async`, use `run_in_executor` or FastAPI's default threadpool behavior (by using `def` instead of `async def`).

### Naming Conventions
- `snake_case`: Variables, functions, methods, and module names.
- `PascalCase`: Class names and Pydantic models.
- `SCREAMING_SNAKE_CASE`: Constants.
- `_single_leading_underscore`: Internal/private members.

### Testing
- **Framework**: Use **pytest** with `httpx.AsyncClient` for integration testing of FastAPI endpoints.
- **Parametrization**: Use `pytest.mark.parametrize` for table-driven testing logic.
- **Database/IO Mocking**: Use fixtures to manage database state and mock external services.

### Dependency Management (uv)
- **Tooling**: Use **uv** for all dependency and environment management.
- **Commands**: 
    - `uv add <package>` for new dependencies.
    - `uv lock` for deterministic dependency resolution.
- **Metadata**: All configuration must be stored in `pyproject.toml`.