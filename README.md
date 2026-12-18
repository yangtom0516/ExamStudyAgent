# Exam Study Agent

Upload your lecture slides and past exams; AI agents write mock exams from **your** material and grade your answers by rubric, citing the slides you should review.

Built as a portfolio project: a Next.js web app, a FastAPI backend, Google ADK agents on Gemini, background ingestion with Celery, Postgres, Qdrant hybrid search and S3-compatible storage.

## What it does

1. **Create a course and a study session**, then upload PDFs or PowerPoints: lecture slides, notes, and past exams.
2. **Ingestion runs in the background:** text extraction, OCR of scanned pages (Gemini vision), topic extraction, chunking and embedding into Qdrant. Past exams are only read for their *shape* (how many questions of each type, and their points).
3. **Start the session** to lock the file list, then ask for an exam in plain words: "5 questions on Paxos, mostly multiple choice" or "a practice midterm".
4. The **ExamWriter agent** plans the exam from the session's topics and the past exams' shape, searches the slides, writes questions with model answers and rubrics, and saves them. Every question cites the pages it came from, and the server checks those citations before saving.
5. **Take the exam.** Multiple choice is graded by plain code at once. The **Grader agent** grades written answers by rubric with partial credit and short feedback, citing the pages that show what you missed.
6. **Topic scores** build up per course. ExamWriter targets your weakest topics when you don't name any.

## Design highlights

- **Agents can't choose whose data they read:** user, session and attempt ids are set by the server in the agent's session state, never passed as tool arguments. Every search is filtered by user and session inside the search service.
- **Checked output:** `save_exam` and `record_grade` validate everything (citations point to real pages, points are in range, topics exist) and return the problems so the agent can fix them and retry.
- **Plain code where judgment isn't needed:** multiple-choice grading, blank answers and score math never call an LLM.
- **The answer key stays hidden** until an attempt is graded.
- **Cost control:** a cap on model calls per agent run, few search passages per call (each one is re-sent on every later call), and retries per API call during ingestion.
- **Hybrid search:** dense Gemini embeddings and BM25 keyword vectors, fused with RRF in Qdrant, so exact terms ("Theorem 3.2") and paraphrases are both found.
- **Tests without API costs:** a scripted fake model runs ADK's real agent loop, tools and database checks (300+ tests).

## Architecture

```
Next.js (web) ──▶ FastAPI (api) ──▶ ADK agents: ExamWriter, Grader ──▶ Gemini
                     │   └─ enqueue ─▶ Redis ─▶ Celery worker: parse → OCR → topics → chunk → embed
                     ▼
          Postgres (app data) · Qdrant (vectors) · SeaweedFS (files, S3 API)
```

More detail, including the data model, the agent rules and the trade-offs, is in [CLAUDE.md](CLAUDE.md).

## Running it locally

You need Docker, [uv](https://docs.astral.sh/uv/) (Python 3.13), Node.js 20.9+ and a Gemini API key from Google AI Studio.

```bash
cp .env.example .env            # then fill in GOOGLE_API_KEY, POSTGRES_PASSWORD, JWT_SECRET, S3 keys
docker compose up -d            # Postgres, Redis, Qdrant, SeaweedFS

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload                                            # API on :8000
uv run celery -A app.worker.celery_app worker -Q ingest -P solo --loglevel=info  # second terminal

cd ../frontend
npm install
npm run dev                     # web app on http://localhost:3000
```

Tests: `cd backend && uv run pytest` (needs the Docker data stores; never calls Gemini).

## Status

Working: ingestion (with OCR and topics), ExamWriter, Grader, topic scores, and the web UI.

Not built yet:
- the StudyCoach chat agent (the UI calls ExamWriter and Grader directly for now);
- rate limits;
- the cloud deploy.

Known limitations are listed under "Open items" in [CLAUDE.md](CLAUDE.md).

Costs: Gemini usage only. A short quiz costs about $0.06 and a full practice midterm about $0.25–0.30; grading costs a few cents.
