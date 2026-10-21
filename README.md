<<<<<<< HEAD
# 🤖 LLM-Powered DevOps Assistant for CI/CD Failure Analysis

> Automatically classify Jenkins build failures with Claude AI, post rich Slack alerts, and explore failure history through a React dashboard — all in one self-hosted service.

![Architecture](docs/architecture.png)

---

## ✨ Features

| Feature | Details |
|---|---|
| **AI Classification** | Claude (Haiku → Sonnet tiered routing) classifies failures into 10 categories |
| **Structured Output** | Anthropic tool-use / JSON schema — no fragile regex parsing |
| **Few-shot Prompting** | 3 labeled examples + chain-of-thought reasoning via LangChain |
| **RAG Context** | ChromaDB retrieves top-3 similar past failures before each LLM call |
| **Cost Tracking** | Token usage and USD cost logged per request in the DB |
| **Async Queue** | Celery + Redis for non-blocking processing of large logs |
| **Slack Alerts** | Rich Block Kit messages with category, root cause, suggested fix |
| **Jenkins Comments** | Posts analysis summary as a build description via REST API |
| **React Dashboard** | Vite + React table + recharts bar chart + area trend chart |
| **SQLite fallback** | Works out of the box locally — no Postgres required |
| **🆕 WebSocket Live Feed** | Dashboard gets instant push when analysis completes (no polling) |
| **🆕 Failure Deduplication** | SHA-256 log hashing — skips LLM if same failure seen in last 24h |
| **🆕 Trend Chart** | 30-day area chart showing daily failure spikes |
| **🆕 Auto-Retry** | Automatically rebuilds Jenkins jobs for `NETWORK_TIMEOUT` at high confidence |
| **🆕 Cost Widget + Toasts** | Monthly spend card + slide-in toast pop-up on new analysis |

---

## 🏗️ Architecture

```
Jenkins Pipeline
     │ POST /analyze-failure
     ▼
FastAPI (port 8000)
     │
     ├── Celery Worker (Redis broker)   ← async for large logs
     │        │
     │   LogProcessor                  ← strip noise, truncate
     │        │
     │   RetrievalClient (ChromaDB)    ← top-3 similar failures
     │        │
     │   LLMClient (Claude)            ← Haiku → Sonnet if confidence < 0.7
     │        │
     │   PostgreSQL / SQLite            ← persist FailureRecord
     │        │
     │   Slack / Jenkins               ← notifications
     │
     └── GET /failures → React Dashboard (port 5173)
```

---

## 🚀 Quick Start (Local, No Docker)

### Prerequisites
- Python 3.12+
- Node.js 20+ (for the dashboard)

### 1. Clone and configure

```bash
git clone https://github.com/your-org/llm-devops-assistant.git
cd llm-devops-assistant
cp .env.example .env
```

Edit `.env` and fill in at minimum:

```env
ANTHROPIC_API_KEY=sk-ant-...       # Required for LLM calls
SQLITE_FALLBACK=true               # Use SQLite locally (no Postgres needed)
CELERY_ENABLED=false               # Run inline (no Redis needed)
CHROMA_ENABLED=true                # Enable RAG (uses local ./chroma_data dir)
```

### 2. Install backend dependencies

```bash
pip install -r requirements.txt
```

### 3. Start the API

```bash
uvicorn app.main:app --reload --port 8000
```

### 4. Seed demo data

```bash
python scripts/seed_db.py
```

### 5. Test with curl

```bash
curl -X POST http://localhost:8000/analyze-failure \
  -H "Content-Type: application/json" \
  -d '{
    "job_name": "my-service/main",
    "build_number": 101,
    "log_content": "[ERROR] COMPILATION ERROR\n[ERROR] /src/Service.java:[42,8] error: cannot find symbol\n  symbol: class UserRepository\nBUILD FAILURE"
  }'
```

### 6. Start the dashboard

```bash
cd frontend
npm install
npm run dev
# Open http://localhost:5173
```

---

## 🐳 Docker Compose (Full Stack)

The easiest way to run everything together:

```bash
cp .env.example .env
# Fill in ANTHROPIC_API_KEY at minimum

docker-compose up --build
```

This starts:
| Service | URL |
|---|---|
| FastAPI API | http://localhost:8000 |
| API Docs (Swagger) | http://localhost:8000/docs |
| React Dashboard | http://localhost:5173 |
| PostgreSQL | localhost:5432 |
| Redis | localhost:6379 |

Seed the demo data inside the container:

```bash
docker-compose exec api python scripts/seed_db.py
```

---

## 🔑 Required API Keys & Environment Variables

Copy `.env.example` to `.env` and configure:

### Must-have

| Variable | Description | Example |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude API key from console.anthropic.com | `sk-ant-api03-...` |

### Recommended

| Variable | Default | Description |
|---|---|---|
| `SLACK_BOT_TOKEN` | _(disabled)_ | `xoxb-...` — enables Slack notifications |
| `SLACK_CHANNEL` | `#ci-alerts` | Channel to post failure alerts |
| `DATABASE_URL` | SQLite | `postgresql+asyncpg://user:pass@host/db` |

### Optional

| Variable | Default | Description |
|---|---|---|
| `CLAUDE_FAST_MODEL` | `claude-3-haiku-20240307` | First-pass model (cheap/fast) |
| `CLAUDE_STRONG_MODEL` | `claude-3-5-sonnet-20241022` | Deep-dive model (high confidence) |
| `CONFIDENCE_THRESHOLD` | `0.7` | Upgrade to strong model if below this |
| `REDIS_URL` | `redis://localhost:6379/0` | Celery broker |
| `CELERY_ENABLED` | `true` | Set `false` to run inline (no Redis) |
| `CHROMA_ENABLED` | `true` | Enable RAG over past failures |
| `CHROMA_PERSIST_DIR` | `./chroma_data` | ChromaDB persistence directory |
| `JENKINS_URL` | _(disabled)_ | Jenkins base URL for build comments |
| `JENKINS_USER` | _(disabled)_ | Jenkins username |
| `JENKINS_API_TOKEN` | _(disabled)_ | Jenkins API token |
| `SQLITE_FALLBACK` | `true` | Use SQLite when DATABASE_URL not set |
| `MAX_LOG_TOKENS` | `4000` | Max tokens sent to LLM (logs truncated) |

---

## 🔌 Jenkins Integration

Add the `jenkins/Jenkinsfile.sample` to your project and configure:

1. **Add Jenkins Credential**: Create a `Secret text` credential named `devops-assistant-url` with value `http://your-api-host:8000`.

2. **Install plugins**: Ensure `HTTP Request Plugin` is installed in Jenkins.

3. **Wire your pipeline**: Add the `post { failure { } }` block to your `Jenkinsfile`:

```groovy
post {
    failure {
        script {
            def consoleLog = currentBuild.rawBuild.getLog(500).join('\n')
            httpRequest(
                url: "${DEVOPS_ASSISTANT_URL}/analyze-failure",
                httpMode: 'POST',
                contentType: 'APPLICATION_JSON',
                requestBody: groovy.json.JsonOutput.toJson([
                    job_name    : env.JOB_NAME,
                    build_number: env.BUILD_NUMBER.toInteger(),
                    log_url     : env.BUILD_URL + 'consoleText',
                    log_content : consoleLog
                ])
            )
        }
    }
}
```

---

## 🧪 Running Tests

```bash
# Run the full test suite
pytest tests/ -v --cov=app --cov-report=term-missing

# Run only unit tests (no API calls)
pytest tests/test_log_processor.py tests/test_llm_client.py -v

# Run the eval harness (mock classifier, no API key needed)
python tests/eval_set.py --mock --verbose
```

---

## 📊 API Reference

| Method | Path | Description |
|---|---|---|
| `POST` | `/analyze-failure` | Submit a failure log for analysis |
| `GET` | `/failures` | List all records (paginated, filterable) |
| `GET` | `/failures/{id}` | Get a single record |
| `GET` | `/failures/stats/categories` | Aggregated counts by category |
| `GET` | `/health` | Health check (DB, Redis, API key) |
| `GET` | `/docs` | Swagger UI |

### POST `/analyze-failure` payload

```json
{
  "job_name": "backend-api/main",
  "build_number": 142,
  "log_url": "http://jenkins:8080/job/backend-api/142/consoleText",
  "log_content": "...raw log text..."
}
```

> Either `log_url` or `log_content` must be provided (or both).

### Response (202 Accepted)

```json
{
  "id": 1,
  "job_name": "backend-api/main",
  "build_number": 142,
  "status": "pending",
  "timestamp": "2024-09-04T08:00:00Z",
  ...
}
```

The `status` field progresses: `pending → processing → completed | failed`.

---

## 🤖 LLM Pipeline Details

### Tiered Routing

```
Log Input
    │
    ├─► Claude Haiku (fast, cheap: $0.25/1M input tokens)
    │       │
    │   confidence ≥ 0.7 ──► Return result ✓
    │       │
    │   confidence < 0.7
    │       │
    └─► Claude Sonnet (strong: $3.00/1M input tokens)
            │
        Return result ✓
```

### Output Schema (validated by Pydantic)

```json
{
  "category": "BUILD_ERROR",
  "root_cause": "Maven compilation failed: UserRepository not found at Service.java:87",
  "confidence": 0.96,
  "suggested_fix": "Add missing import...",
  "chain_of_thought": "Internal reasoning (debug only)"
}
```

**Categories**: `BUILD_ERROR`, `TEST_FAILURE`, `DEPENDENCY_ERROR`, `NETWORK_TIMEOUT`, `OOM_KILL`, `DOCKER_ERROR`, `CONFIG_ERROR`, `LINT_ERROR`, `DEPLOY_ERROR`, `UNKNOWN`

### RAG (Retrieval-Augmented Generation)

Before each LLM call, the top-3 most similar past failure summaries are retrieved from ChromaDB and injected into the prompt as extra context. This improves classification accuracy for recurring patterns.

---

## 🌐 Deployment

### Option A: Render (free tier)

1. **Create a PostgreSQL database** on Render (free tier).
2. **Create a new Web Service** pointing to this repo.
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
3. **Set environment variables** in the Render dashboard:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   DATABASE_URL=postgresql+asyncpg://<render-db-url>
   SQLITE_FALLBACK=false
   CELERY_ENABLED=false       # No Redis on free tier
   CHROMA_ENABLED=false       # No persistent disk on free tier
   SLACK_BOT_TOKEN=xoxb-...
   ```
4. **Deploy** — Render will auto-deploy on every push to `main`.

### Option B: AWS EC2 (free tier)

```bash
# On your EC2 instance (t2.micro, Amazon Linux 2023)
sudo yum install -y docker
sudo systemctl start docker
sudo usermod -aG docker ec2-user

# Pull and run
git clone https://github.com/your-org/llm-devops-assistant.git
cd llm-devops-assistant
cp .env.example .env
nano .env  # Fill in your secrets

docker-compose up -d

# Configure EC2 security group to open ports 8000 and 5173
```

**Required secrets on EC2** (set in `.env`):
- `ANTHROPIC_API_KEY` — from console.anthropic.com
- `DATABASE_URL` — points to RDS or local Postgres
- `SLACK_BOT_TOKEN` — from api.slack.com/apps
- `JENKINS_URL`, `JENKINS_USER`, `JENKINS_API_TOKEN` — from your Jenkins instance

> **Security note**: Never commit `.env` to Git. Use AWS Secrets Manager or EC2 instance profile for production.

---

## 📁 Project Structure

```
llm-devops-assistant/
├── app/
│   ├── main.py           # FastAPI app + all endpoints
│   ├── models.py         # SQLAlchemy ORM + Pydantic schemas
│   ├── db.py             # Async SQLAlchemy engine (PG or SQLite)
│   ├── log_processor.py  # Log cleaning, key-line extraction, truncation
│   ├── prompts.py        # LangChain few-shot prompt + build_prompt()
│   ├── llm_client.py     # Claude API calls, tiered routing, retry logic
│   ├── retrieval.py      # ChromaDB RAG client
│   ├── notifier.py       # Slack Block Kit + Jenkins REST API
│   ├── tasks.py          # Celery task (full pipeline)
│   └── celery_app.py     # Celery configuration
├── frontend/             # Vite + React dashboard
│   └── src/
│       ├── pages/Dashboard.jsx
│       └── components/   # Table, Chart, Stats, Modal, etc.
├── tests/
│   ├── conftest.py
│   ├── test_log_processor.py
│   ├── test_llm_client.py
│   ├── test_api.py
│   ├── eval_set.py       # Classification accuracy evaluation
│   └── sample_logs/      # 6 realistic sample log files
├── scripts/
│   └── seed_db.py        # Seed 10 synthetic demo records
├── jenkins/
│   └── Jenkinsfile.sample
├── .github/workflows/
│   └── ci.yml            # Test + Docker build on every push
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## 🤝 Contributing

1. Fork the repo
2. Create a feature branch
3. Add tests for any new functionality
4. Open a PR — CI will run automatically via GitHub Actions

---

## 📄 License

MIT License. See [LICENSE](LICENSE) for details.
=======
# fixora
>>>>>>> 463edabfe616cbbd3729040916a5dff77257c671
