import os
import io
import csv
import json
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import (
    BASE_DIR, UPLOAD_DIR, GEMINI_API_KEY, AI_MODEL, HOST, PORT
)
from app.database import get_db, init_db
from app.auth import (
    hash_password, verify_password, create_session_token, get_current_teacher
)
from app.extractor import validate_file, analyze_image_quality, extract_typed_text
from app.ai_service import ocr_handwriting_and_split, grade_student_answer
from app.sample_seed import seed_sample_data

# Initialize Database
init_db()

# App Setup
app = FastAPI(title="Project AutoGrade", version="1.0.0")

# Mount Static Files
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

# Templates Setup
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))

# Global Template Context Helper
def template_context(request: Request, **kwargs):
    teacher = get_current_teacher(request)
    context = {
        "request": request,
        "current_teacher": teacher,
        "has_api_key": bool(GEMINI_API_KEY),
        "ai_model_name": AI_MODEL,
        "alert_msg": request.query_params.get("msg"),
        "alert_type": request.query_params.get("type", "info"),
        **kwargs
    }
    return context

def render_template(request: Request, name: str, **kwargs):
    context = template_context(request, **kwargs)
    return templates.TemplateResponse(request, name, context)


# ==========================================
# AUTHENTICATION & SESSIONS
# ==========================================

@app.get("/", response_class=HTMLResponse)
async def index_redirect(request: Request):
    teacher = get_current_teacher(request)
    if teacher:
        return RedirectResponse(url="/dashboard", status_code=303)
    return RedirectResponse(url="/auth/login", status_code=303)

@app.get("/auth/login", response_class=HTMLResponse)
async def login_page(request: Request):
    teacher = get_current_teacher(request)
    if teacher:
        return RedirectResponse(url="/dashboard", status_code=303)
    return render_template(request, "login.html")

@app.post("/auth/login")
async def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...)
):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, email, password_hash FROM teachers WHERE email = ?", (email.strip().lower(),))
        teacher = cursor.fetchone()
        
    if not teacher or not verify_password(password, teacher["password_hash"]):
        return RedirectResponse(url="/auth/login?msg=Invalid+email+or+password&type=error", status_code=303)
        
    response = RedirectResponse(url="/dashboard", status_code=303)
    token = create_session_token(teacher["id"])
    response.set_cookie(key="session", value=token, httponly=True, samesite="lax", max_age=86400 * 7)
    return response

@app.get("/auth/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return render_template(request, "login.html")

@app.post("/auth/register")
async def register_submit(
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...)
):
    email_clean = email.strip().lower()
    pw_hash = hash_password(password)
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO teachers (name, email, password_hash) VALUES (?, ?, ?)",
                (name.strip(), email_clean, pw_hash)
            )
            teacher_id = cursor.lastrowid
    except Exception:
        return RedirectResponse(url="/auth/login?msg=Email+already+registered.+Please+sign+in.&type=warning#register", status_code=303)

    response = RedirectResponse(url="/dashboard?msg=Account+created+successfully!&type=success", status_code=303)
    token = create_session_token(teacher_id)
    response.set_cookie(key="session", value=token, httponly=True, samesite="lax", max_age=86400 * 7)
    return response

@app.get("/auth/logout")
async def logout():
    response = RedirectResponse(url="/auth/login?msg=Signed+out+successfully&type=info", status_code=303)
    response.delete_cookie(key="session")
    return response


# ==========================================
# TEACHER DASHBOARD
# ==========================================

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)
        
    with get_db() as conn:
        cursor = conn.cursor()
        # Query assignments owned by this teacher with submission metrics
        cursor.execute("""
            SELECT 
                a.id, a.title, a.subject, a.total_marks, a.strictness, a.created_at,
                (SELECT COUNT(*) FROM questions q WHERE q.assignment_id = a.id) as question_count,
                (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id) as submission_count,
                (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id AND s.status = 'Needs Review') as needs_review_count
            FROM assignments a
            WHERE a.teacher_id = ?
            ORDER BY a.created_at DESC
        """, (teacher["id"],))
        assignments = cursor.fetchall()
        
    return render_template(request, "dashboard.html", assignments=assignments)


# ==========================================
# ASSIGNMENTS
# ==========================================

@app.get("/assignments/new", response_class=HTMLResponse)
async def assignment_new_page(request: Request):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)
    return render_template(request, "assignment_new.html")

@app.post("/assignments/new")
async def assignment_new_submit(
    request: Request,
    title: str = Form(...),
    subject: str = Form(...),
    total_marks: float = Form(...),
    strictness: str = Form(...),
    questions_json: str = Form(...)
):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    try:
        questions = json.loads(questions_json)
        if not questions:
            raise ValueError("No questions provided.")
    except Exception as e:
        return RedirectResponse(url=f"/assignments/new?msg=Invalid+questions+data:+{str(e)}&type=error", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO assignments (teacher_id, title, subject, total_marks, strictness)
            VALUES (?, ?, ?, ?, ?)
        """, (teacher["id"], title.strip(), subject.strip(), total_marks, strictness))
        assignment_id = cursor.lastrowid
        
        for q in questions:
            cursor.execute("""
                INSERT INTO questions (assignment_id, question_number, question_text, max_marks, model_answer, rubric_notes)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                assignment_id,
                int(q["question_number"]),
                q["question_text"].strip(),
                float(q["max_marks"]),
                q["model_answer"].strip(),
                q.get("rubric_notes", "").strip()
            ))

    return RedirectResponse(url=f"/assignments/{assignment_id}?msg=Assignment+created+successfully!&type=success", status_code=303)

@app.get("/assignments/{assignment_id}", response_class=HTMLResponse)
async def assignment_detail_page(request: Request, assignment_id: int):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/dashboard?msg=Assignment+not+found&type=error", status_code=303)
            
        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (assignment_id,))
        questions = cursor.fetchall()
        
        cursor.execute("SELECT * FROM submissions WHERE assignment_id = ? ORDER BY created_at DESC", (assignment_id,))
        submissions = cursor.fetchall()

    return render_template(
        request,
        "assignment_detail.html",
        assignment=assignment,
        questions=questions,
        submissions=submissions
    )


# ==========================================
# UPLOAD SUBMISSION & TEXT EXTRACTION
# ==========================================

@app.get("/assignments/{assignment_id}/upload", response_class=HTMLResponse)
async def upload_page(request: Request, assignment_id: int):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/dashboard", status_code=303)

    return render_template(request, "upload.html", assignment=assignment)

@app.post("/assignments/{assignment_id}/upload")
async def upload_submit(
    request: Request,
    assignment_id: int,
    student_name: str = Form(...),
    student_roll: str = Form(...),
    file: UploadFile = File(...)
):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    # 1. Verify Assignment Ownership
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/dashboard", status_code=303)
            
        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (assignment_id,))
        questions = cursor.fetchall()

    # 2. Read File Bytes & Validate
    file_bytes = await file.read()
    is_valid, err_msg = validate_file(file.filename, len(file_bytes))
    if not is_valid:
        return RedirectResponse(
            url=f"/assignments/{assignment_id}/upload?msg={err_msg}&type=error",
            status_code=303
        )

    # 3. Save to uploads directory
    ext = Path(file.filename).suffix.lower()
    unique_filename = f"{uuid.uuid4().hex[:12]}_{Path(file.filename).stem}{ext}"
    saved_path = UPLOAD_DIR / unique_filename
    with open(saved_path, "wb") as f:
        f.write(file_bytes)

    # 4. Check Image Quality (Dark / Blurry warning)
    quality_warnings = []
    if ext in {".jpg", ".jpeg", ".png"}:
        quality_warnings = analyze_image_quality(str(saved_path))

    # 5. Extract Text (typed vs scanned/handwritten vision OCR)
    extracted_text, is_scanned_or_image = extract_typed_text(str(saved_path))
    question_answers_map = {}

    if is_scanned_or_image:
        # If image and API key is present, use Gemini Vision to transcribe handwriting & split
        if GEMINI_API_KEY and ext in {".jpg", ".jpeg", ".png"}:
            try:
                mime_type = "image/png" if ext == ".png" else "image/jpeg"
                question_answers_map = await ocr_handwriting_and_split(file_bytes, mime_type, questions)
                extracted_text = "\n\n".join([f"Question {q_num}:\n{ans}" for q_num, ans in question_answers_map.items()])
            except Exception as e:
                quality_warnings.append(f"Vision OCR notice: {str(e)}")
        else:
            if not GEMINI_API_KEY:
                quality_warnings.append("Gemini API key is not configured. Add your key to .env to transcribe handwriting with AI vision.")
    else:
        # Split typed text among questions using simple heuristic
        # Distribute sections by "Question 1", "Question 2", etc. if present, or provide whole text
        lower_text = extracted_text.lower()
        for idx, q in enumerate(questions):
            q_num = q["question_number"]
            marker = f"question {q_num}"
            marker_alt = f"q{q_num}"
            pos = lower_text.find(marker)
            if pos == -1:
                pos = lower_text.find(marker_alt)
            if pos != -1:
                # Find start of next question
                next_pos = len(extracted_text)
                if idx + 1 < len(questions):
                    next_marker = f"question {questions[idx+1]['question_number']}"
                    next_marker_alt = f"q{questions[idx+1]['question_number']}"
                    npos = lower_text.find(next_marker, pos + len(marker))
                    if npos == -1:
                        npos = lower_text.find(next_marker_alt, pos + len(marker))
                    if npos != -1:
                        next_pos = npos
                question_answers_map[q_num] = extracted_text[pos:next_pos].strip()
            else:
                question_answers_map[q_num] = extracted_text if idx == 0 else ""

    # 6. Save Submission record into Database
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO submissions (
                assignment_id, student_name, student_roll, file_path, file_type, original_filename,
                extracted_raw_text, status, total_score, teacher_notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            assignment_id,
            student_name.strip(),
            student_roll.strip(),
            str(saved_path),
            file.content_type or f"application/{ext.replace('.', '')}",
            file.filename,
            extracted_text,
            "Uploaded",
            0.0,
            "; ".join(quality_warnings) if quality_warnings else ""
        ))
        submission_id = cursor.lastrowid

        # Insert question answers placeholders
        for q in questions:
            q_num = q["question_number"]
            s_ans = question_answers_map.get(q_num, "")
            cursor.execute("""
                INSERT INTO submission_answers (
                    submission_id, question_id, student_answer, marks_awarded, max_marks,
                    status, reasoning, missing_points, feedback, confidence, needs_review
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                submission_id,
                q["id"],
                s_ans,
                0.0,
                q["max_marks"],
                "partial",
                "Pending teacher review or AI grading.",
                "",
                "",
                1.0,
                0
            ))

    msg = "Submission+uploaded+and+text+extracted+successfully!"
    if quality_warnings:
        msg += "+Note:+" + "+".join(quality_warnings[:1])
    return RedirectResponse(url=f"/submissions/{submission_id}/review?msg={msg}&type=info", status_code=303)


# ==========================================
# TEACHER REVIEW & AI GRADING
# ==========================================

@app.get("/submissions/{submission_id}/review", response_class=HTMLResponse)
async def review_page(request: Request, submission_id: int):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.*, a.title as assignment_title, a.subject as assignment_subject,
                   a.total_marks as assignment_total_marks, a.strictness as assignment_strictness,
                   a.teacher_id
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        submission = cursor.fetchone()
        
        if not submission or submission["teacher_id"] != teacher["id"]:
            return RedirectResponse(url="/dashboard?msg=Submission+not+found&type=error", status_code=303)

        cursor.execute("SELECT * FROM assignments WHERE id = ?", (submission["assignment_id"],))
        assignment = cursor.fetchone()

        cursor.execute("""
            SELECT sa.*, q.question_number, q.question_text, q.model_answer, q.rubric_notes, q.max_marks
            FROM submission_answers sa
            JOIN questions q ON sa.question_id = q.id
            WHERE sa.submission_id = ?
            ORDER BY q.question_number ASC
        """, (submission_id,))
        answers = cursor.fetchall()

    return render_template(
        request,
        "review.html",
        submission=submission,
        assignment=assignment,
        answers=answers
    )

@app.post("/submissions/{submission_id}/grade")
async def run_ai_grade_submission(request: Request, submission_id: int):
    """
    Calls Gemini AI to grade each question against the model answer and rubric notes.
    """
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.*, a.strictness, a.total_marks, a.teacher_id
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        submission = cursor.fetchone()
        if not submission or submission["teacher_id"] != teacher["id"]:
            return RedirectResponse(url="/dashboard", status_code=303)

        cursor.execute("""
            SELECT sa.*, q.question_number, q.question_text, q.model_answer, q.rubric_notes, q.max_marks
            FROM submission_answers sa
            JOIN questions q ON sa.question_id = q.id
            WHERE sa.submission_id = ?
            ORDER BY q.question_number ASC
        """, (submission_id,))
        answers = cursor.fetchall()

    if not GEMINI_API_KEY:
        return RedirectResponse(
            url=f"/submissions/{submission_id}/review?msg=Cannot+grade:+GEMINI_API_KEY+is+missing+in+.env+file.&type=error",
            status_code=303
        )

    total_awarded = 0.0
    any_needs_review = False
    strictness = submission["strictness"]

    try:
        updated_answers = []
        for ans in answers:
            # Call AI Grading Engine
            graded = await grade_student_answer(
                question={
                    "question_number": ans["question_number"],
                    "question_text": ans["question_text"],
                    "max_marks": ans["max_marks"],
                    "model_answer": ans["model_answer"],
                    "rubric_notes": ans["rubric_notes"]
                },
                student_answer=ans["student_answer"] or "",
                strictness=strictness
            )
            
            marks = graded["marks_awarded"]
            total_awarded += marks
            if graded["needs_review"] == 1:
                any_needs_review = True
                
            updated_answers.append((
                marks,
                graded["status"],
                graded["reasoning"],
                graded["missing_points"],
                graded["feedback"],
                graded["confidence"],
                graded["needs_review"],
                ans["id"]
            ))

        final_status = "Needs Review" if any_needs_review else "Graded"

        with get_db() as conn:
            cursor = conn.cursor()
            for item in updated_answers:
                cursor.execute("""
                    UPDATE submission_answers
                    SET marks_awarded = ?, status = ?, reasoning = ?, missing_points = ?,
                        feedback = ?, confidence = ?, needs_review = ?
                    WHERE id = ?
                """, item)

            cursor.execute("""
                UPDATE submissions
                SET total_score = ?, status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (round(total_awarded, 1), final_status, submission_id))

        return RedirectResponse(
            url=f"/submissions/{submission_id}/review?msg=AI+Grading+complete!+Status:+{final_status}&type=success",
            status_code=303
        )
    except Exception as e:
        return RedirectResponse(
            url=f"/submissions/{submission_id}/review?msg=Grading+error:+{str(e)}&type=error",
            status_code=303
        )

@app.post("/submissions/{submission_id}/update")
async def update_submission_review(
    request: Request,
    submission_id: int,
    status: Optional[str] = Form("Approved"),
    answers_json: str = Form(...),
    teacher_notes: Optional[str] = Form("")
):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    try:
        answers_data = json.loads(answers_json)
    except Exception as e:
        return RedirectResponse(
            url=f"/submissions/{submission_id}/review?msg=Invalid+data:+{str(e)}&type=error",
            status_code=303
        )

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.*, a.teacher_id FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        submission = cursor.fetchone()
        if not submission or submission["teacher_id"] != teacher["id"]:
            return RedirectResponse(url="/dashboard", status_code=303)

        total_score = 0.0
        for item in answers_data:
            marks = float(item.get("marks_awarded", 0.0))
            total_score += marks
            cursor.execute("""
                UPDATE submission_answers
                SET marks_awarded = ?, student_answer = ?, feedback = ?
                WHERE id = ? AND submission_id = ?
            """, (
                marks,
                item.get("student_answer", "").strip(),
                item.get("feedback", "").strip(),
                item["id"],
                submission_id
            ))

        new_status = status if status else submission["status"]

        cursor.execute("""
            UPDATE submissions
            SET total_score = ?, status = ?, teacher_notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (round(total_score, 1), new_status, teacher_notes.strip(), submission_id))

    return RedirectResponse(
        url=f"/submissions/{submission_id}/review?msg=Review+saved+and+grade+{new_status.lower()}!&type=success",
        status_code=303
    )


# ==========================================
# RESULTS & CSV EXPORT
# ==========================================

@app.get("/assignments/{assignment_id}/results", response_class=HTMLResponse)
async def results_page(request: Request, assignment_id: int):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/dashboard", status_code=303)

        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (assignment_id,))
        questions = cursor.fetchall()

        cursor.execute("SELECT * FROM submissions WHERE assignment_id = ? ORDER BY student_roll ASC", (assignment_id,))
        submissions = cursor.fetchall()

        # Build rows with marks per question
        rows = []
        for sub in submissions:
            cursor.execute("SELECT question_id, marks_awarded FROM submission_answers WHERE submission_id = ?", (sub["id"],))
            ans_records = cursor.fetchall()
            scores_map = {r["question_id"]: r["marks_awarded"] for r in ans_records}
            rows.append({
                "submission_id": sub["id"],
                "student_name": sub["student_name"],
                "student_roll": sub["student_roll"],
                "total_score": sub["total_score"],
                "status": sub["status"],
                "question_scores": scores_map
            })

    return render_template(
        request,
        "results.html",
        assignment=assignment,
        questions=questions,
        submissions=submissions,
        rows=rows
    )

@app.get("/assignments/{assignment_id}/export.csv")
async def export_csv(request: Request, assignment_id: int):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        assignment = cursor.fetchone()
        if not assignment:
            raise HTTPException(status_code=404, detail="Assignment not found")

        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (assignment_id,))
        questions = cursor.fetchall()

        cursor.execute("SELECT * FROM submissions WHERE assignment_id = ? ORDER BY student_roll ASC", (assignment_id,))
        submissions = cursor.fetchall()

        output = io.StringIO()
        writer = csv.writer(output)

        # Header row
        headers = ["Roll Number", "Student Name"]
        for q in questions:
            headers.append(f"Q{q['question_number']} (Max {q['max_marks']})")
        headers.extend(["Total Score", f"Max Marks ({assignment['total_marks']})", "Percentage", "Status"])
        writer.writerow(headers)

        # Data rows
        for sub in submissions:
            cursor.execute("SELECT question_id, marks_awarded FROM submission_answers WHERE submission_id = ?", (sub["id"],))
            scores_map = {r["question_id"]: r["marks_awarded"] for r in cursor.fetchall()}
            
            row = [sub["student_roll"], sub["student_name"]]
            for q in questions:
                row.append(scores_map.get(q["id"], 0.0))
            
            pct = round((sub["total_score"] / assignment["total_marks"]) * 100, 1) if assignment["total_marks"] > 0 else 0
            row.extend([sub["total_score"], assignment["total_marks"], f"{pct}%", sub["status"]])
            writer.writerow(row)

    output.seek(0)
    filename = f"AutoGrade_{assignment['title'].replace(' ', '_')}_Marks.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ==========================================
# FILE SERVING & SAMPLE DATA
# ==========================================

@app.get("/files/{submission_id}")
async def serve_file(request: Request, submission_id: int):
    teacher = get_current_teacher(request)
    if not teacher:
        raise HTTPException(status_code=401, detail="Authentication required")

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.file_path, s.original_filename, s.file_type, a.teacher_id
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        sub = cursor.fetchone()

    if not sub or sub["teacher_id"] != teacher["id"]:
        raise HTTPException(status_code=404, detail="File not found")

    file_path = Path(sub["file_path"])
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Physical file missing on server")

    return FileResponse(path=str(file_path), media_type=sub["file_type"], filename=sub["original_filename"])

@app.get("/sample/seed")
async def seed_demo(request: Request):
    """
    Seeds 1 sample assignment with 2 graded student papers for instant demo.
    """
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login?msg=Please+sign+in+first+to+load+sample+demo+data.&type=warning", status_code=303)

    assignment_id = seed_sample_data(teacher["id"])
    return RedirectResponse(
        url=f"/assignments/{assignment_id}?msg=Sample+demo+assignment+with+2+student+papers+loaded+successfully!&type=success",
        status_code=303
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=True)
