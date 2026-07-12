# HobbyFi AI Copilot Backend - Technical Report

## 1. Executive Summary

The HobbyFi AI Copilot backend is a FastAPI-based CRM assistant designed for venue managers and business owners. Its purpose is to let vendors query CRM data and request operational changes using natural language while preserving strict security, approval, and audit requirements.

The architecture described in `Architure_v2.md` is implemented as a single modular backend service. The implemented system contains API endpoints, JWT authentication, intent detection, tool routing, read tools, write-planning tools, approval handling, Redis-backed memory/cache behavior, PostgreSQL persistence, ChromaDB knowledge retrieval integration, and RabbitMQ-backed background publishing with local-safe fallbacks.

The most important architectural principle is that read operations and write operations are deliberately separated. Read requests can be executed immediately after authentication, authorization, prompt-safety checks, rate limiting, and intent classification. Write requests never directly mutate state. They first generate an execution plan, store it with a short expiration, and require an explicit approval or rejection from the same vendor and session before execution.

## 2. Project Scope

### In Scope

- Natural-language read queries for revenue, memberships, bookings, attendance, analytics, and knowledge-base content.
- Natural-language write requests that generate approval plans.
- Explicit vendor approval workflow for state-changing actions.
- JWT-based vendor authentication.
- Role-based authorization for write access and resource-level access.
- Redis-backed caching, session memory, rate limiting, and approval-plan storage.
- PostgreSQL data model for CRM entities and audit logs.
- ChromaDB retrieval wrapper for knowledge-base search.
- RabbitMQ publishing for notifications and audit/background jobs.
- Consistent API error format and request metadata.

### Out of Scope or Partially Implemented

- Full production LLM orchestration is optional because the code falls back to rule-based intent detection when no Mistral API key is configured.
- Knowledge ingestion, chunking, and embedding generation are not implemented.
- Full CRM update execution is currently a placeholder that accepts the operation but does not update arbitrary CRM fields.
- Staff assignment planning is described in the architecture document but is not implemented in the current tool router.
- Production-grade observability, migrations, and complete end-to-end test coverage are not yet present.

## 3. Technology Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| API framework | FastAPI | HTTP API, OpenAPI docs, dependency injection, request validation |
| Runtime | Python | Backend service and agent/tool implementation |
| Validation | Pydantic v2 | Request/response schemas and settings validation |
| Database ORM | SQLAlchemy async | PostgreSQL data access |
| Primary database | PostgreSQL | System-of-record CRM data and audit logs |
| Cache/session layer | Redis | Cache, rate limit buckets, locks, memory, approval plans |
| Local fallback cache | In-process dictionary | Development/fallback behavior when Redis is unavailable |
| Queue | RabbitMQ via aio-pika | Notifications, audit jobs, email, analytics background jobs |
| LLM provider | Mistral Small | Optional live LLM-based intent classification |
| Agent libraries | LangChain/LangGraph | Optional graph/tool orchestration foundation |
| Vector store | ChromaDB | Knowledge-base semantic retrieval |
| Auth | JWT/PyJWT | Bearer-token authentication |
| Testing | Pytest/FastAPI TestClient | Basic endpoint and OpenAPI tests |

## 3.1 Running with Docker

1. Ensure Docker is installed and running.
2. From the repository root, start the service and dependencies:

```bash
docker compose up --build
```

3. When the stack is ready, the API is available at:

```text
http://localhost:8000
```

4. To stop the containers:

```bash
docker compose down
```

> This assumes the provided `docker-compose.yml` defines PostgreSQL, Redis, RabbitMQ, and the FastAPI service.

## 4. Repository Structure

```text
app/
  api/
    copilot.py          API endpoints for query, write_query, approve_plan, history
    deps.py             Vendor matching and rate-limit dependencies
  agents/
    intent.py           LLM/rule-based intent detection
    router.py           Tool selection and dispatch
    supervisor.py       Main orchestration layer
    response.py         Response text and plan explanation formatting
  core/
    config.py           Environment-driven settings
    errors.py           AppError and uniform error responses
    logging.py          Logging setup
    security.py         JWT auth, roles, prompt-injection checks, PII masking
  db/
    models.py           SQLAlchemy CRM and audit models
    session.py          Async database session factory
    create_db.py        Table creation helper
  retrieval/
    pipeline.py         ChromaDB knowledge retrieval wrapper
  services/
    audit.py            Audit event creation and persistence/publishing
    cache.py            Redis and local fallback cache
    jobs.py             RabbitMQ job publisher
    memory.py           Conversation history storage
    rate_limit.py       Token-bucket rate limiter
  tools/
    read_tools.py       Revenue, membership, booking, attendance, analytics tools
    write_tools.py      CRM update, membership extension, booking cancellation, notification tools
    utils.py            Date parsing and permission helpers
tests/
  test_dev_login.py     Basic auth/OpenAPI tests
```

## 5. High-Level Architecture

The system follows the layered architecture proposed in `Architure_v2.md`:

```mermaid
flowchart TD
    UI["Vendor Portal UI"] --> API["FastAPI Copilot API"]
    API --> Guard["Auth, RBAC, Rate Limit, Prompt Safety"]
    Guard --> Agent["Supervisor Agent"]
    Agent --> Intent["Intent Detector"]
    Intent --> Router["Tool Router"]
    Router --> ReadTools["Read Tools"]
    Router --> WriteTools["Write Planning Tools"]
    ReadTools --> DB["PostgreSQL"]
    ReadTools --> Redis["Redis Cache"]
    Router --> KB["Knowledge Retrieval Pipeline"]
    KB --> Chroma["ChromaDB"]
    WriteTools --> Plans["Approval Plans in Redis"]
    Plans --> Approval["Approval Endpoint"]
    Approval --> DB
    Approval --> Audit["Audit Service"]
    Audit --> Rabbit["RabbitMQ"]
```

The service is intentionally a single backend application rather than a distributed multi-agent or microservice system. This keeps deployment simple and makes approval, audit, and permission behavior easier to reason about.

## 6. Request Lifecycle

### 6.1 Read Query Lifecycle

1. The client sends `POST /api/v1/copilot/query`.
2. FastAPI validates the request body using `QueryRequest`.
3. `get_principal` validates the JWT bearer token and creates a `Principal`.
4. The API confirms that the JWT vendor matches the request `vendor_id`.
5. Prompt-injection patterns are checked before orchestration.
6. Vendor and session rate limits are enforced.
7. A session lock is acquired to prevent simultaneous conflicting requests.
8. `SupervisorAgent.handle_read` detects the intent.
9. Low-confidence or ambiguous intents return `clarification_required`.
10. Read intents are routed to the corresponding tool.
11. The tool validates access, checks cache, queries PostgreSQL when needed, and returns structured data.
12. The response generator creates user-facing text.
13. The conversation turn is appended to session memory.
14. The lock is released and a `QueryResponse` is returned.

### 6.2 Write Query Lifecycle

1. The client sends `POST /api/v1/copilot/write_query`.
2. Authentication, vendor matching, write-role enforcement, prompt safety, rate limiting, and session locking are applied.
3. `SupervisorAgent.handle_write` detects the write intent.
4. The tool router invokes the appropriate write tool.
5. The write tool creates an `ExecutionPlan`; it does not mutate data.
6. The plan is stored under a generated `plan_id` with a 5-minute TTL.
7. A pending audit entry is published/logged.
8. The response returns the execution plan, expiry time, and explanation.

### 6.3 Approval Lifecycle

1. The client sends `POST /api/v1/copilot/approve_plan`.
2. Authentication, vendor matching, write-role enforcement, and rate limiting are applied.
3. The plan is loaded from Redis/local cache.
4. The system verifies that the approving vendor and session match the original plan.
5. If the action is `reject`, the plan is deleted and rejection is audited.
6. If the action is `approve`, the plan is executed.
7. The plan is deleted after execution.
8. An approval audit entry is stored/published.
9. The endpoint returns execution details and an audit reference.

## 7. API Design

### 7.1 Health and Authentication

- `GET /health`
  - Returns service health: `{ "status": "ok" }`.

- `POST /auth/dev-login`
  - Generates a development JWT with `vendor_id=dev-vendor` and `role=manager`.
  - Useful for local Swagger testing.

### 7.2 Copilot Endpoints

- `POST /api/v1/copilot/query`
  - Handles read-only natural-language queries.
  - Supports conversation context through `conversation_context`.
  - Returns intent, structured data, natural-language response text, execution time, and cache status.

- `POST /api/v1/copilot/write_query`
  - Handles state-changing natural-language requests.
  - Generates an approval plan and never directly mutates data.
  - Requires manager or vendor-owner role.

- `POST /api/v1/copilot/approve_plan`
  - Approves or rejects a generated plan.
  - Requires the same vendor and session that generated the plan.
  - Deletes the plan after approval or rejection.

- `GET /api/v1/copilot/history`
  - Returns recent session conversation history from Redis/local memory.

### 7.3 Error Format

All application errors use a consistent shape:

```json
{
  "error": "invalid_input",
  "message": "Human-readable message",
  "suggestion": "Suggested next action",
  "request_id": "req_xxxxxxxx",
  "timestamp": "2026-07-12T00:00:00Z"
}
```

This is aligned with the architecture requirement that errors should be user-friendly and traceable.

## 8. Agent and Intent Architecture

The `SupervisorAgent` is the main orchestration point. It owns intent detection and delegates execution to the tool router.

The intent detector has two modes:

- Mistral-based classification when `MISTRAL_API_KEY` is configured.
- Rule-based fallback when the LLM is unavailable or returns low confidence.

The confidence threshold is `0.85`, matching the architecture document. If detection fails below this threshold, read requests ask for clarification and write requests return an invalid-input error asking the user to clarify the entity/change.

Supported read intents:

- `revenue_query`
- `membership_query`
- `booking_query`
- `attendance_query`
- `analytics_query`
- `knowledge_base_query`

Supported write intents:

- `crm_update`
- `membership_extension`
- `booking_cancellation`
- `notification_dispatch`

The architecture document also mentions `staff_assignment`, but this is not currently wired in `ToolRouter`.

## 9. Tool Layer

### 9.1 Read Tools

#### Revenue Tool

The revenue tool handles payment/revenue questions. It supports filters such as time range, sport, venue, and payment method. It validates resource access, checks Redis/local cache, queries the `payments` table, groups revenue by sport, and returns top payment methods.

Cache behavior:

- Cache key includes vendor, time range, sport, venue, and payment method.
- TTL is one hour.
- If database access fails and cached data exists, cached data is returned with a disclaimer.

#### Membership Tool

The membership tool supports active members, expiring memberships, and renewal candidates. It joins `memberships` with `users` to return member names and membership status.

Cache behavior:

- TTL is five minutes.
- Query type, user ID, and membership ID are part of the cache key.

#### Booking Tool

The booking tool returns bookings for a date range and optional filters including sport, venue, user, and status. It joins `bookings` with `users` and returns schedule, status, and cancellation information.

Cache behavior:

- Today's bookings use a shorter 10-minute TTL.
- Other booking ranges use a one-hour TTL.
- Cached bookings are used as fallback during database failure.

#### Attendance Tool

The attendance tool returns attendance records by date, sport, and venue. It caches historical attendance for 24 hours and returns an empty result if no attendance data is available or retrieval fails.

#### Analytics Tool

The analytics tool supports:

- `attendance_rate`
- `trial_conversion`
- `churn_rate`

Current implementation calculates attendance rate and churn rate from database records. Trial conversion currently returns `0.0`, which should be treated as a placeholder. Analytics are cached for one day.

### 9.2 Knowledge Retrieval Tool

Knowledge-base queries are handled through `KnowledgeRetrievalPipeline`, not by direct agent access to ChromaDB. This matches the blueprint's retrieval isolation requirement.

Pipeline behavior:

- Normalizes the user query.
- Checks a seven-day cache.
- Connects to ChromaDB through configured host/port.
- Queries the configured collection.
- Ranks retrieved chunks by score.
- Builds a context string from returned documents.
- Returns an unavailable message if ChromaDB cannot be reached.

Knowledge ingestion is not part of this project.

### 9.3 Write Planning Tools

#### Membership Extension Tool

Generates a plan to extend a member's active membership. It validates duration between 1 and 365 days, attempts to resolve a user by name, fetches the active membership if available, calculates the new end date, and returns rollback guidance.

On approval, the executor updates the active membership `end_date` and commits the transaction.

#### Booking Cancellation Tool

Generates a plan to cancel a specific booking. A booking ID is required. On approval, it updates the booking status to `cancelled`.

#### Notification Tool

Generates a plan for notification dispatch. It requires at least one recipient and enforces a 500-character message limit. On approval, it publishes a notification job to RabbitMQ if available.

#### CRM Update Tool

Generates a plan for updating a user, membership, or booking entity. It validates entity type, entity ID, and update fields. Current approval execution returns an accepted response but does not yet apply arbitrary database updates.

## 10. Data Model

The database models represent the CRM domain:

- `vendors`: Vendor accounts.
- `users`: Vendor-owned customers/members.
- `memberships`: User memberships by sport/status/date range.
- `bookings`: Scheduled bookings with venue, sport, times, and status.
- `attendance`: Attendance records linked to users/bookings.
- `payments`: Payment/revenue records.
- `vendor_preferences`: Long-term vendor settings and report preferences.
- `audit_logs`: Immutable-style audit events for state-changing operations.

Important implementation choices:

- Vendor ownership is represented by `vendor_id` on domain tables.
- Common lookup fields are indexed, including vendor, dates, sport, venue, and status-related fields.
- Audit fields are stored as JSONB where flexible payloads are needed.
- UUID-like string IDs are generated in application code.

## 11. Memory, Caching, and Rate Limiting

### 11.1 Conversation Memory

Conversation memory is stored under:

```text
session:{vendor_id}:{session_id}:conversation
```

Only the last five turns are retained, and the TTL is 30 minutes. This supports short multi-turn workflows and the history endpoint.

### 11.2 Approval Plan Storage

Approval plans are stored under:

```text
approval_plan:{plan_id}
```

Plans expire after five minutes. Expired plans cannot be approved and must be regenerated.

### 11.3 Redis Fallback

`CacheService` first tries Redis. If Redis is unavailable, it temporarily disables Redis connection attempts and uses an in-process dictionary with TTL support. This is useful for local development and graceful degradation, but it is not a production substitute because local memory is not shared across multiple app instances.

### 11.4 Rate Limiting

The rate limiter uses a Redis/local token-bucket model.

Configured limits:

- 100 requests per minute per vendor.
- 50 requests per minute per session.
- 10 knowledge-base queries per minute per vendor.

## 12. Security and Guardrails

### 12.1 Authentication

All copilot endpoints require a JWT bearer token. The token must include:

- `vendor_id`
- `role`
- `sub`
- `exp`

Invalid, missing, expired, or malformed tokens return `401`.

### 12.2 Authorization

Roles:

- `vendor_owner`: Full access.
- `manager`: Write-capable role.
- `staff`: Read-only for write workflow purposes.

Write operations require a non-staff role. Resource access checks enforce assigned venue and sport restrictions for non-owner users when such assignments are present.

### 12.3 Prompt-Injection Protection

Incoming queries are rejected when they match unsafe instruction patterns such as:

- ignoring previous instructions
- overriding the system
- bypassing approval/security
- asking for passwords
- executing alternate instructions

This is a lightweight but useful first line of defense. It should be expanded in production with structured LLM guardrails and more comprehensive logging.

### 12.4 PII Masking

The audit service masks phone numbers and email addresses in before/after value maps before persistence or publishing. This limits accidental PII leakage in audit records.

### 12.5 Approval Safety

Write safety is the strongest part of the design:

- Write requests produce reviewable plans.
- Plans expire quickly.
- Approval must come from the same vendor and session.
- Rejections are audited.
- Execution results include an audit ID.

## 13. Audit and Background Jobs

Audit logging is handled by `AuditService`. It creates an audit payload and publishes it to the `audit` queue. If a database session is provided, it also attempts to persist the audit row to PostgreSQL.

RabbitMQ is intentionally limited to background jobs:

- `notifications`
- `email`
- `audit`
- `analytics`

The `JobPublisher` enforces this allowed queue list. If RabbitMQ is unavailable, the system logs that the job was recorded locally. This supports development resilience but should be strengthened for production because local logging does not guarantee durable delivery.

## 14. Operational Behavior

### Configuration

Configuration is controlled through environment variables and `.env`:

- `JWT_SECRET`
- `DATABASE_URL`
- `REDIS_URL`
- `RABBITMQ_URL`
- `MISTRAL_API_KEY`
- `MISTRAL_MODEL`
- `CHROMA_HOST`
- `CHROMA_PORT`
- `CHROMA_COLLECTION`

Defaults are provided for local development.

### Local Services

The included `docker-compose.yml` starts:

- PostgreSQL 16 on port `5432`
- Redis 7 on port `6379`

RabbitMQ and ChromaDB are configurable but not included in the current Compose file.

### Observability

The application adds:

- `X-Request-ID`
- `X-Response-Time-Ms`

It also centralizes structured error bodies. The architecture document calls for request, agent, tool, audit, and error logging. The current implementation has some logging around RabbitMQ/audit/retrieval failure paths, but full structured observability is still an improvement area.

## 15. Testing Status

Current tests cover:

- Development login returns a bearer token.
- OpenAPI exposes the bearer auth security scheme.

Recommended additional tests:

- Query endpoint with valid and invalid JWTs.
- Prompt-injection rejection.
- Rate-limit behavior.
- Read-tool cache hit/miss behavior.
- Write plan creation and expiry.
- Approval from mismatched vendor/session.
- Membership extension database update.
- Booking cancellation database update.
- Audit persistence/publish behavior.
- Knowledge retrieval fallback when ChromaDB is unavailable.

## 16. Architecture-to-Implementation Mapping

| Blueprint Area | Implementation Status | Notes |
| --- | --- | --- |
| Single Supervisor Agent | Implemented | `SupervisorAgent` orchestrates intent, routing, memory, and response creation |
| Intent Detector | Implemented | Mistral optional, rule fallback present |
| Confidence threshold 0.85 | Implemented | Low confidence triggers clarification/error |
| Tool Router | Implemented | Read/write tool routing in `agents/router.py` |
| Revenue Tool | Implemented | Includes DB query, cache, fallback |
| Membership Tool | Implemented | Active/expiring/renewal query types |
| Booking Tool | Implemented | Date/filter query support |
| Attendance Tool | Implemented | Date/sport/venue support |
| Analytics Tool | Partially implemented | Attendance/churn calculated; trial conversion placeholder |
| Knowledge Pipeline | Implemented | Consumer-only ChromaDB wrapper |
| CRM Update Tool | Partially implemented | Plan generation exists; generic DB update execution missing |
| Notification Tool | Implemented | Plan + RabbitMQ publish on approval |
| Staff Assignment Tool | Not implemented | Mentioned in blueprint but absent from router |
| Approval Workflow | Implemented | Same vendor/session, 5-minute expiry |
| JWT Auth | Implemented | Bearer-token dependency |
| RBAC | Implemented | Staff cannot write; venue/sport checks included |
| Audit Logging | Implemented | Queue publish plus optional DB persistence |
| Rate Limiting | Implemented | Token bucket through cache service |
| Redis Memory | Implemented | Conversation history and plan storage |
| RabbitMQ Background Jobs | Implemented with fallback | Compose does not include RabbitMQ |
| ChromaDB | Implemented with fallback | Compose does not include ChromaDB |
| Monitoring/Logging | Partial | Request headers and some logs; no full observability stack |

## 17. Key Strengths

- Clear separation between read execution and write approval.
- Simple single-service architecture that is appropriate for a take-home implementation and easy to run locally.
- Consistent error response format.
- Practical fallback behavior for Redis, RabbitMQ, ChromaDB, and Mistral.
- Modular tool design makes domain tools easy to test and extend.
- Approval plans are short-lived and bound to vendor/session context.
- PostgreSQL models match the CRM domain described in the architecture document.

## 18. Risks and Gaps

### Production Secret Risk

`JWT_SECRET` has a weak default value for local development. Production deployment must require a strong secret and fail startup if a default secret is used.

### Local Cache Fallback in Multi-Instance Deployments

The in-process cache fallback is helpful locally but unsafe as a production replacement for Redis because session locks, rate limits, and approval plans would not be shared between instances.

### Generic CRM Updates Are Not Executed

The CRM update workflow currently produces an acceptance result without applying arbitrary updates. This should be completed before advertising generic CRM update support.

### Limited Test Coverage

Current tests only verify development login and OpenAPI bearer configuration. Core workflow tests are needed for confidence.

### Audit Durability

If RabbitMQ is unavailable, audit publishing is only logged. Production systems should guarantee durable audit persistence before or alongside state-changing execution.

### Knowledge Search Dependency

ChromaDB is configured but not provided in Docker Compose. The system degrades gracefully, but real knowledge-base functionality requires a running ChromaDB instance and pre-indexed collection.

### LLM Output Parsing

The Mistral intent detector expects valid JSON from the LLM. Production use should add stricter schema-constrained generation or robust extraction/retry handling.

## 19. Recommended Next Steps

1. Add full integration tests for the read, write, approval, rejection, and expired-plan flows.
2. Implement actual database updates for `crm_update` with field allowlists and before/after audit values.
3. Add RabbitMQ and ChromaDB to local Compose or clearly document optional setup.
4. Require a secure JWT secret in non-local environments.
5. Add database migrations with Alembic instead of relying only on `create_db.py`.
6. Improve audit durability so approved writes cannot complete without a durable audit record.
7. Expand analytics implementation for trial conversion and trend comparison.
8. Add structured logging for intent detection, tool execution, cache status, and approval decisions.
9. Add OpenAPI examples for all copilot endpoints.
10. Implement or remove `staff_assignment` from the public architecture/API claims.

## 20. Conclusion

The project is a strong implementation of the `Architure_v2.md` blueprint for a vendor-facing CRM AI copilot. It successfully captures the most important system constraints: natural-language interaction, modular tool execution, strict separation of reads and writes, explicit approval for state changes, audit traceability, and safe degradation for optional infrastructure.

The implementation is best described as a functional backend foundation rather than a complete production system. The core architecture is sound, but production readiness depends on deeper tests, stronger audit guarantees, secure deployment configuration, completed CRM update execution, and fuller observability.
