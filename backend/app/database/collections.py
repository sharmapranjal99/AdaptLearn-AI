"""Collection names, in one place, so references stay consistent across modules.

Relationships are modelled with ObjectId references, e.g.
  student_profiles.student_id   -> users._id
  student_profiles.subject_id   -> subjects._id
  assessments.question_ids[]    -> questions._id
  student_answers.assessment_id -> assessments._id
  submissions.assignment_id     -> assignments._id
  rl_interactions.activity_id   -> learning_activities._id
"""

USERS = "users"
STUDENT_PROFILES = "student_profiles"
TEACHERS = "teachers"
SUBJECTS = "subjects"
ASSESSMENTS = "assessments"
QUESTIONS = "questions"
STUDENT_ANSWERS = "student_answers"
LEARNING_ROADMAPS = "learning_roadmaps"
ASSIGNMENTS = "assignments"
SUBMISSIONS = "submissions"
UPLOADED_DOCUMENTS = "uploaded_documents"
LEARNING_ACTIVITIES = "learning_activities"
RL_INTERACTIONS = "rl_interactions"
RL_POLICY = "rl_policy"
FEEDBACK = "feedback"
NOTIFICATIONS = "notifications"

# Supporting collections
DOCUMENT_CHUNKS = "document_chunks"  # text chunks (BM25 source + citations)
AI_USAGE_LOGS = "ai_usage_logs"  # every LLM call: agent, model, tokens, latency, outcome
CHAT_SESSIONS = "chat_sessions"  # follow-up Q&A history for the explanation agent (NOT assessed)

# Multi-method assessment
CONVERSATIONAL_ASSESSMENTS = "conversational_assessments"  # adaptive assessment dialogues + per-turn rubric evidence
ACADEMIC_RECORDS = "academic_records"  # prior grades / results / completed topics (self-reported or teacher-verified)

ALL = [
    USERS, STUDENT_PROFILES, TEACHERS, SUBJECTS, ASSESSMENTS, QUESTIONS, STUDENT_ANSWERS,
    LEARNING_ROADMAPS, ASSIGNMENTS, SUBMISSIONS, UPLOADED_DOCUMENTS, LEARNING_ACTIVITIES,
    RL_INTERACTIONS, RL_POLICY, FEEDBACK, NOTIFICATIONS, DOCUMENT_CHUNKS, AI_USAGE_LOGS, CHAT_SESSIONS,
    CONVERSATIONAL_ASSESSMENTS, ACADEMIC_RECORDS,
]
