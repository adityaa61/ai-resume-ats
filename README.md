# ATS Resume Scorer

An AI-assisted resume analyzer that helps job seekers review their resumes, find supporting evidence for their skills, and compare their experience with a target job description.

**[Try the live app](https://ai-resume-ats-3mx6uprutqm97csrdmgvch.streamlit.app/)** - analyze as a guest without creating an account.

## Features

- **Resume analysis:** Upload a PDF or DOCX resume and receive an overall score with a category breakdown.
- **Job-description matching:** Identify matching keywords, missing keywords, and potential skill gaps.
- **Skill evidence:** Find mentions of listed skills in projects and work experience using keyword and semantic analysis.
- **Actionable feedback:** Review strengths, prioritized issues, and suggested improvements.
- **Guest access:** Analyze resumes and download reports without signing in.
- **Account history:** Sign in to save future analyses and revisit or delete previous results.
- **Report downloads:** Export a PDF report or a short text summary.

## Technology stack

| Layer | Technologies | Role |
| --- | --- | --- |
| Frontend | Streamlit | Uploads, analysis dashboard, accounts, and downloads |
| Backend | Python, FastAPI | API endpoints and analysis pipeline |
| Information extraction | Groq API | Structured resume and job-description extraction |
| Semantic analysis | Quantized MiniLM embeddings, ONNX Runtime | Similarity between skills, experience, and job descriptions |
| Language and keyword processing | spaCy, RapidFuzz | Candidate skill-gap extraction and fuzzy keyword matching |
| Authentication and storage | Supabase | User accounts and saved analysis history |
| Document processing | pdfplumber, PyPDF2, python-docx | Text extraction from uploaded resumes |
| PDF reports | Jinja2, WeasyPrint | Report templates and downloadable PDFs |

## Architecture

```mermaid
flowchart TD
    Visitor[Visitor] --> UI[Streamlit frontend]
    UI --> API[FastAPI backend]
    API --> Text[PDF or DOCX text extraction]
    Text --> Groq[Groq structured extraction]
    Groq --> NLP[MiniLM, spaCy, and keyword matching]
    NLP --> Score[Python scoring and feedback rules]
    Score --> Dashboard[Scores, skill evidence, and recommendations]
    Dashboard --> UI
    UI <-->|Account authentication| Supabase[Supabase]
    API <-->|Signed-in analysis history| Supabase
    API --> PDF[Jinja2 and WeasyPrint PDF reports]
    PDF --> UI
```

The frontend sends a resume and optional job description to the backend. Groq extracts structured information; local NLP models and Python rules then evaluate that information and produce feedback. Supabase handles accounts and stores analyses belonging to signed-in users. Guest analyses are not saved to Supabase.

## Analysis workflow

1. **Extract text:** Read the uploaded PDF or DOCX resume.
2. **Structure the information:** Use Groq to identify skills, projects, experience, education, and relevant keywords.
3. **Find skill evidence:** Compare listed skills with project and experience descriptions using keyword matching and MiniLM embeddings.
4. **Compare the job description:** When provided, combine fuzzy keyword overlap with semantic similarity to identify matches and gaps.
5. **Score and explain:** Apply the scoring rubric and generate strengths, issues, recommendations, and report data.

### Scoring breakdown

| Component | Maximum points |
| --- | ---: |
| Formatting | 20 |
| Keywords | 25 |
| Content | 25 |
| Skill evidence | 15 |
| ATS compatibility | 15 |

The component scores form the base score. Skill-evidence bonuses and missing-job-keyword penalties can adjust the final result, which is capped at 100.

The score is a custom improvement rubric, not a prediction of an employer's screening decision. Skill evidence identifies support within the resume; it does not verify actual proficiency. Formatting checks use extracted text, and grammar and spelling are not checked.

## How to use the app

1. Open the **[live app](https://ai-resume-ats-3mx6uprutqm97csrdmgvch.streamlit.app/)** and select **Start Analyzing Your Resume**.
2. Upload a **PDF or DOCX** resume, up to **5 MB**. PDF resumes can contain up to **20 pages**.
3. Choose **General ATS Score**, or select **Job Description Comparison** and paste a job description or upload a `.txt` job-description file.
4. Select **Analyze Resume** and review the score breakdown, skill evidence, and improvement suggestions.
5. Select **Generate PDF Report**, then download the PDF, or download the text summary directly.
6. Optionally sign in or create an account to save **future analyses** and access them from **History**.

## Guest access and data use

- A temporary guest ID and a server-signed token identify the current guest session; no account is required for analysis or report downloads.
- Guest results stay in the current session. Refreshing the page can clear them, so download your report before leaving.
- Signing in saves subsequent analyses. Earlier guest results are not automatically added to account history.
- Resume and job-description text are sent to Groq for extraction. Signed-in analysis results are stored in Supabase and accessed through the user's account.
- Guest usage limits apply. By default, each guest session can make five analysis attempts and ten PDF-generation attempts per hour, subject to shared service limits.
