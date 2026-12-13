# AI-Powered Adaptive Curriculum & Assignment Generator

**AdaptLearn AI**: an agentic AI learning platform. Coordinated AI agents (LangGraph + Groq) measure what each
student actually knows, plan a personalised roadmap, generate RAG-grounded explanations and assignments, and use a
**contextual multi-armed bandit (reinforcement learning)** to keep learning which activities produce the best learning
outcomes for each learner.

| Layer | Technology |
|---|---|
| Frontend | React 18, Vite 6, Tailwind CSS 4, React Router 7, Recharts, Axios, Lucide icons |
| Backend | Python 3.11+ (tested on 3.13), FastAPI, Pydantic v2, Uvicorn |
| Agents | LangGraph state graphs, LangChain text splitters, a centralised Groq LLM service |
| Database | MongoDB (PyMongo, the maintained official driver), with JSON-schema validators and indexes |
| RAG | pypdf → cleaning → chunking → chunks stored in MongoDB → BM25+ and TF-IDF (one compact in-memory inverted index) → RRF fusion → query-coverage rerank + relevance gate. No ML models, no vector DB, no disk |
| RL | Disjoint **LinUCB** contextual bandit (or contextual ε-greedy), with policy state persisted in MongoDB |

 ---

## 1. Architecture

```
React (Vite :5173) ──/api proxy──► FastAPI (:8000)
                                     │
        ┌────────────────────────────┼──────────────────────────────┐
        │ LangGraph orchestrator     │                              │
        │  assessment_graph:  evaluate → record+profile → analyse → [plan]          │
        │  learning_loop:     evaluate → adapt(reward, RL update, profile) → [adjust] → recommend_next
        │  delivery_graph:    deliver (retry once)                                   │
        │  assignment_graph:  retrieve → generate → (retry if short)                 │
        │  explanation_graph: retrieve → explain                                     │
        └────────────────────────────┼──────────────────────────────┘
   Agents: Profiling · Curriculum · Explanation · Assignment · Evaluation · Adaptation
        │                    │                     │
   Groq LLM service     Hybrid RAG retriever     RL service (LinUCB)
   (retries, JSON       (BM25 + TF-IDF over      (rl_policy, rl_interactions
    validation, model    MongoDB chunks, RRF)     in MongoDB)
    fallback, logs)
        └──────────────── MongoDB ─────────────────┘
```

### The adaptive loop (the core feature)
1. **State.** The student's context vector has 13 normalised features: topic mastery (and a flag when it is unknown), conceptual and practical scores, confidence, over-confidence, recent improvement, mastery band, recent failure rate and topic experience.
2. **Action.** The bandit picks one of six activities: A Conceptual Explanation, B Guided Practice, C MCQ Quiz, D Practical Coding, E Assignment, F Revision Session.
3. **Delivery.** The Curriculum Agent delivers the activity. It uses the Explanation and Assignment agents, grounded in uploaded course notes.
4. **Evaluation.** The student answers the check questions. The Evaluation Agent grades MCQs automatically and descriptive answers against a rubric using the LLM.
5. **Reward.** The Adaptation Agent computes the reward:
   `reward = 0.6·learning_gain + 0.2·completion + 0.2·retention − penalty`
   - Learning gain is the normalised (Hake) gain from the pre-score to the post-score.
   - Retention comes from a delayed reassessment taken at least `RETENTION_MIN_DAYS` later. Until that exists it is **not invented**: its weight is dropped and the other weights are renormalised. When it arrives, the policy receives an exact reward correction.
   - The penalty applies only when the same activity has failed repeatedly for the same student and topic.
6. **Update.** The LinUCB policy updates (A ← A + xxᵀ, b ← b + r·x). It is persisted with optimistic locking and the profile is recomputed.
7. **Adjust and repeat.** The roadmap is re-planned if mastery shifts by 15 points or more, or after three low-reward activities in a row. Then the next activity is recommended.

The UI always says whether the policy has learned anything yet. With zero feedback, recommendations are explicitly marked *exploratory*.

### Honest profiling
Numeric profile dimensions are computed **deterministically from graded evidence**, never produced by the LLM:

- **theoretical** comes from MCQ answers.
- **conceptual** comes from conceptual and scenario answers.
- **practical** comes from problem-solving and coding answers.
- **consistency** comes from how many days the student was active.
- **Topic scores** are a recency-weighted average (EMA) across assessments.

A dimension with no evidence is `null`. The UI shows it as "Unknown" and lists the evidence that is missing. Confidence ratings are used only to check calibration and detect misconceptions; they never count as knowledge. The LLM writes the narrative analysis on top of these numbers.

---

## 2. Prerequisites (Windows)

| Tool | Version | Check |
|---|---|---|
| Python | 3.11 – 3.13 | `python --version` |
| Node.js | 18+ (tested 24) | `node --version` |
| MongoDB | 6+ locally, **or** a MongoDB Atlas cluster | `mongosh --version` |
| Internet | for Groq API calls | no model downloads |

---

## 3. MongoDB setup

### Option A: Local MongoDB (Windows)
1. Install **MongoDB Community Server** from https://www.mongodb.com/try/download/community. Choose *"Install MongoDB as a Service"*.
2. Install **mongosh** from https://www.mongodb.com/try/download/shell.
3. Check that it is running:
   ```powershell
   Get-Service MongoDB          # Status should be "Running"
   mongosh --eval "db.runCommand({ping:1})"
   ```
4. Use `MONGODB_URI=mongodb://localhost:27017` in `backend/.env`.

### Option B: MongoDB Atlas (cloud)
1. Create a free cluster at https://www.mongodb.com/cloud/atlas.
2. Under **Database Access**, create a database user with a password.
3. Under **Network Access**, add your IP address (or `0.0.0.0/0` for testing only).
4. Under **Connect → Drivers**, copy the connection string, then set it in `backend/.env`:
   ```
   MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority
   ```

Collections, validators and indexes are created automatically on startup, or by `python -m scripts.init_db`.

---

## 4. Groq API key
1. Sign in at https://console.groq.com and open **API Keys → Create API Key**.
2. Put it in `backend/.env`:
   ```
   GROQ_API_KEY=gsk_...
   GROQ_MODEL=openai/gpt-oss-120b
   GROQ_REASONING_EFFORT=low
   ```
   Any Groq chat model that supports JSON mode works. Check https://console.groq.com/docs/models for the current list
   (or the models your key can use). For non-reasoning models, leave `GROQ_REASONING_EFFORT` empty. If a model is retired,
   the API returns a clear "model not found - check GROQ_MODEL" error.
3. Restart the backend.

Without a key, the app still runs. AI features return **HTTP 503** with a clear message instead of fake content. The admin dashboard shows the Groq status. The key is only ever read by the backend; it never reaches the frontend.

---

## 5. Installation (exact commands, PowerShell)

```powershell
cd ai-powered-education-system

# ---- Backend ----
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements-dev.txt    # production servers use requirements.txt (lighter)
copy .env.example .env                # then edit .env (JWT_SECRET, MONGODB_URI, GROQ_API_KEY)
python -c "import secrets;print(secrets.token_urlsafe(48))"   # paste the output as JWT_SECRET
python -m scripts.init_db             # optional: startup also creates collections, validators, indexes
cd ..

# ---- Frontend ----
cd frontend
npm install
cd ..
```

## 6. Running

Use two terminals.

```powershell
# Terminal 1 - backend (http://localhost:8000, API docs at http://localhost:8000/docs)
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000

# Terminal 2 - frontend (http://localhost:5173)
cd frontend
npm run dev
```

Open **http://localhost:5173**. The Vite dev server proxies `/api` to the backend, so no CORS setup is needed.
For a production build, run `npm run build` and serve `frontend/dist`. Set `CORS_ORIGINS` if it is served from another origin.

### Creating a real admin
Admins cannot self-register.
```powershell
cd backend; .\.venv\Scripts\Activate.ps1
python -m scripts.create_admin --email you@college.edu --name "Your Name"
```

---

## 7. First use (no demo data is shipped)

The application starts with an **empty** database: no demo courses, accounts or content are created.

1. **Create the first admin** (admins cannot self-register):
   `python -m scripts.create_admin --email you@college.edu --name "Your Name"` (prompts for the password).
2. **Teachers** register on the sign-up page, then: *Subjects → New subject* (topics in learning order) →
   *Course Materials* to upload the syllabus/notes (PDF, TXT or MD, up to 10 MB) → *Subjects → Manage students*
   to enrol registered students by email (students can also enrol themselves).
3. **Students** register, enrol (or are enrolled), then choose any onboarding method under *Get Started*:
   AI conversation, diagnostic, self-assessment, previous results, or start learning directly.

---

## 7a. Free-tier deployment (Vercel + Render + MongoDB Atlas + Groq) - all $0

Measured backend memory: ~105 MB idle, ~125 MB typical peak, ~237 MB worst case (10 MB PDF) - fits Render Free (512 MB).

**1. MongoDB Atlas (M0 free)** - create a cluster, a database user, and allow network access from anywhere
(`0.0.0.0/0`; Render free instances have no fixed IP). Copy the `mongodb+srv://...` URI. Collections, indexes and
validators are created automatically on the first backend start.

**2. Render (backend, Free plan)** - push the repo to GitHub, then *New → Blueprint* and select it; `render.yaml`
configures everything (`rootDir: backend`, Python 3.13.9, `pip install -r requirements.txt`,
`uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check `/api/health`, `ENVIRONMENT=production`).
Enter the three secrets when prompted: `MONGODB_URI`, `GROQ_API_KEY`, `CORS_ORIGINS` (your Vercel URL - you can set it
after step 3 and redeploy). `JWT_SECRET` is generated by Render.

**3. Vercel (frontend, Hobby/free)** - *Add New → Project*, import the repo, set **Root Directory = `frontend`**
(framework, build and SPA rewrites come from `frontend/vercel.json`) and add the environment variable
`VITE_API_URL = https://<your-render-service>.onrender.com`. Deploy, then put the Vercel URL into Render's `CORS_ORIGINS`.

**4. First admin in production** - run the script once from your computer against Atlas:
```powershell
cd backend; .\.venv\Scripts\Activate.ps1
$env:MONGODB_URI = "mongodb+srv://..."; python -m scripts.create_admin --email you@college.edu --name "Your Name"
Remove-Item Env:MONGODB_URI
```

**Free-tier behaviour to expect**
- Render Free sleeps after ~15 min without traffic; the next request takes ~30-60 s to wake it. Open the site before a demo.
- Groq free tier: ~200k tokens/day per model. The app automatically falls back to other free models
  (`GROQ_FALLBACK_MODELS`) when one model's daily quota is used up; when all are used up students see a clear message.
- In production the API docs (`/docs`) are disabled and the backend refuses to start with the placeholder `JWT_SECRET`.

---

## 8. Tests

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m pytest -v
```

The tests run **fully offline**:

- MongoDB is replaced by `mongomock`.
- Groq is replaced by a clearly labelled scripted test double (`tests/fake_llm.py`), so the real agent code, graphs, validation and persistence all run.
- Retrieval uses the real BM25 + TF-IDF retriever over the in-memory database.

All student data in the tests is **simulated** and labelled as such.

| File | Covers |
|---|---|
| `test_auth.py` | register/login/me, bcrypt hashing, duplicates, weak passwords, no admin self-registration, deactivated users, RBAC, teacher/student data isolation |
| `test_rl.py` | normalised gain, reward weights and renormalisation, evidence-based penalty, state vector, LinUCB updates and persistence, **repeatable simulated learning test** (LinUCB and ε-greedy both converge to the better activity per mastery band), persisted policy updates, double-feedback conflict, delayed-retention correction |
| `test_rag.py` | PDF extraction, cleaning, chunking, upload validation, ingestion → hybrid retrieval with citations, subject scoping, deletion, failed-ingestion recording |
| `test_workflows.py` | profile unknowns and self-reports, evidence-based profile maths, diagnostic → profile → roadmap → teacher approval, curriculum update permissions, assignment draft → publish → submit, non-repetition, grounded and ungrounded explanations, **503 when AI is unavailable**, the **full RL loop over HTTP**, admin dashboard numbers |

---

## 9. API overview
Interactive docs are at **http://localhost:8000/docs**. There are 58 operations in these groups:
`/api/auth`, `/api/subjects`, `/api/students`, `/api/assessments`, `/api/curriculum`, `/api/assignments`, `/api/ai`,
`/api/documents`, `/api/rl`, `/api/activities`, `/api/teacher`, `/api/feedback`, `/api/admin`, `/api/notifications`.

Errors share one format: `{"error": {"code", "message", "details"}}`. AI failures use code `ai_unavailable` (503) and rate limits use code `rate_limited` (429).

## 10. Security
- **Accounts:** JWT bearer tokens, bcrypt password hashing (cost 12), and role checks on every route. Admins can only be created by script.
- **Data isolation:** students can only reach their own data. Teachers can only reach their own subjects and the students enrolled in them. The `uploaded_by` field is hidden from students.
- **Validation:** Pydantic validates every input. Uploads are checked by extension, magic bytes, size and UTF-8 encoding.
- **Rate limits:** auth and AI endpoints are rate-limited (configurable).
- **Secrets:** they live only in `.env`, which is git-ignored. Missing variables stop the server with a readable message.
- **AI hardening:** LLM output is validated against schemas, with one repair attempt. Every LLM call is logged without its content.

## 11. Project structure
```
backend/
  app/
    agents/          profiling, curriculum, explanation, assignment, evaluation, adaptation agents, prompts, LangGraph orchestrator
    api/routes/      FastAPI routers (auth, students, assessments, curriculum, assignments, ai, documents, rl, teacher, admin, …)
    core/            config, security (JWT/bcrypt), errors, rate limiting, logging
    database/        Mongo connection, collection names, validators & indexes
    models/          domain enums/constants
    rag/             extraction (pypdf), chunking, BM25 + TF-IDF hybrid retriever over MongoDB, ingestion
    reinforcement_learning/  actions, state features, policies (LinUCB/ε-greedy), reward, service
    schemas/         request schemas + LLM output schemas
    services/        LLM service, profile computation, questions, access control, dashboards, notifications
    main.py
  scripts/           init_db, create_admin
  tests/
frontend/
  src/ components/ context/ hooks/ layouts/ pages/{auth,student,teacher,admin}/ services/ utils/
```

MongoDB collections: `users, student_profiles, teachers, subjects, assessments, questions, student_answers,
learning_roadmaps, assignments, submissions, uploaded_documents, learning_activities, rl_interactions, rl_policy,
feedback, notifications`, plus the supporting collections `document_chunks, ai_usage_logs, chat_sessions`.

## 12. Configuration reference
See `backend/.env.example`. RL weights (`REWARD_W_*`), strategy (`RL_STRATEGY`), exploration (`RL_ALPHA`, `RL_EPSILON`),
retention delay, chunking, Groq fallback models and rate limits are all configurable. A new policy (for example Q-learning or a DQN) can be added by
implementing `BanditPolicy` in `app/reinforcement_learning/policies.py`.

## 13. Known limitations
- **AI output quality depends on the model.** All agent workflows were verified end-to-end both with a scripted test double (automated tests) and with real Groq models; smaller fallback models can be stricter or less consistent graders than the primary model.
- **Scale:** the rate limiter and BM25 cache are per process, which is fine for a single server. Use Redis for multi-instance deployments.
- **Documents:** scanned, image-only PDFs need OCR before upload.
- **Coding answers** are graded by rubric (LLM). Submitted code is not executed, by design, for safety.
- **Shared policy:** the RL policy is global; the student's state is in the context vector. With few real outcomes it explores heavily, and the UI says so.
- **Retrieval is lexical** (BM25 + TF-IDF): it matches words (with light stemming), not meaning, so heavily paraphrased questions can miss relevant passages.
- **Groq free tier** has per-model daily token quotas (about 200k tokens/day for gpt-oss-120b). The app falls back to other free models (`GROQ_FALLBACK_MODELS`) when one runs out.

## 14. Authors & acknowledgements

**Author:** Pranjal Sharma ([@sharmapranjal99](https://github.com/sharmapranjal99)) - project owner. Defined the
requirements and system design goals, directed and reviewed the implementation, configured and tested the deployment
(MongoDB Atlas, Groq), and made the product decisions throughout (multi-method learning-first assessment, free-tier
architecture, removal of the Practical Lab).

**AI-assisted development:** much of the code, tests and documentation was written with
[Claude Code](https://claude.com/claude-code) (Anthropic), working from the author's specifications and feedback.
Commits produced this way carry a `Co-Authored-By: Claude` trailer so the git history records that assistance accurately.

**Built with:** FastAPI, LangGraph, React, Vite, Tailwind CSS, Recharts, MongoDB, Groq, pypdf and NumPy.
