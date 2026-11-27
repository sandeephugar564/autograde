import os
import io
import csv
import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException, Depends, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import (
    BASE_DIR, UPLOAD_DIR, GEMINI_API_KEY, AI_MODEL, HOST, PORT
)
from app.database import get_db, init_db, generate_assignment_code
from app.auth import (
    hash_password, verify_password, create_session_token,
    get_current_user, get_current_teacher, get_current_student
)
from app.extractor import (
    validate_file, analyze_image_quality, extract_typed_text, process_submission_files
)
from app.ai_service import (
    ocr_handwriting_and_split, grade_student_answer, grade_submission_background
)
from app.sample_seed import seed_sample_data

# Initialize Database
init_db()

# App Setup
app = FastAPI(title="Project AutoGrade", version="1.0.0")

# Mount Static Files & Avatars
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

AVATARS_DIR = BASE_DIR / "uploads" / "avatars"
AVATARS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads/avatars", StaticFiles(directory=str(AVATARS_DIR)), name="avatars")

# Templates Setup
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))

# Global Template Context Helper
def template_context(request: Request, **kwargs):
    user = get_current_user(request)
    context = {
        "request": request,
        "current_user": user,
        "current_teacher": user if user and user.get("role") == "teacher" else None,
        "current_student": user if user and user.get("role") == "student" else None,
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

def check_is_past_due(due_date_str: Optional[str]) -> bool:
    if not due_date_str:
        return False
    try:
        clean_str = due_date_str.strip().replace("T", " ")
        if len(clean_str) == 10:
            clean_str += " 23:59:59"
        due_dt = datetime.fromisoformat(clean_str)
        return datetime.now() > due_dt
    except Exception:
        return False


# ==========================================
# AUTHENTICATION & SESSIONS
# ==========================================

@app.get("/", response_class=HTMLResponse)
async def index_redirect(request: Request):
    user = get_current_user(request)
    if user:
        if user["role"] == "student":
            return RedirectResponse(url="/student/dashboard", status_code=303)
        return RedirectResponse(url="/dashboard", status_code=303)
    return RedirectResponse(url="/auth/login", status_code=303)

@app.get("/auth/login", response_class=HTMLResponse)
async def login_page(request: Request):
    user = get_current_user(request)
    if user:
        if user["role"] == "student":
            return RedirectResponse(url="/student/dashboard", status_code=303)
        return RedirectResponse(url="/dashboard", status_code=303)
    return render_template(request, "login.html")

@app.post("/auth/login")
async def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...)
):
    email_clean = email.strip().lower()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, email, password_hash, role FROM users WHERE email = ?", (email_clean,))
        user = cursor.fetchone()
        
    if not user or not verify_password(password, user["password_hash"]):
        return RedirectResponse(url="/auth/login?msg=Invalid+email+or+password&type=error", status_code=303)
        
    token = create_session_token(user["id"], user["role"])
    
    next_url = request.query_params.get("next")
    if next_url and next_url.startswith("/"):
        dest = next_url
    elif user["role"] == "student":
        dest = "/student/dashboard"
    else:
        dest = "/dashboard"
        
    response = RedirectResponse(url=dest, status_code=303)
    response.set_cookie(key="session", value=token, httponly=True, samesite="lax", max_age=86400 * 7)
    return response

@app.get("/auth/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return render_template(request, "login.html")

@app.post("/auth/register")
async def register_submit(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("teacher")
):
    email_clean = email.strip().lower()
    user_role = "student" if role.strip().lower() == "student" else "teacher"
    pw_hash = hash_password(password)
    
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (name.strip(), email_clean, pw_hash, user_role)
            )
            user_id = cursor.lastrowid
    except Exception:
        return RedirectResponse(url="/auth/login?msg=Email+already+registered.+Please+sign+in.&type=warning#register", status_code=303)

    token = create_session_token(user_id, user_role)
    next_url = request.query_params.get("next")
    if next_url and next_url.startswith("/"):
        dest = next_url
    elif user_role == "student":
        dest = "/student/dashboard?msg=Student+account+created+successfully!&type=success"
    else:
        dest = "/dashboard?msg=Teacher+account+created+successfully!&type=success"

    response = RedirectResponse(url=dest, status_code=303)
    response.set_cookie(key="session", value=token, httponly=True, samesite="lax", max_age=86400 * 7)
    return response

@app.get("/auth/logout")
async def logout():
    response = RedirectResponse(url="/auth/login?msg=Signed+out+successfully&type=info", status_code=303)
    response.delete_cookie(key="session")
    return response

# ==========================================
# FORGOT & RESET PASSWORD
# ==========================================

@app.get("/auth/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request):
    return render_template(request, "forgot_password.html")

@app.post("/auth/forgot-password")
async def forgot_password_submit(
    request: Request,
    email: str = Form(...)
):
    email_clean = email.strip().lower()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, email FROM users WHERE email = ?", (email_clean,))
        user = cursor.fetchone()
        
        if not user:
            return render_template(
                request, "forgot_password.html",
                alert_msg="No account found with that email address.",
                alert_type="error"
            )
            
        token = uuid.uuid4().hex
        expires = (datetime.now() + timedelta(hours=1)).isoformat()
        cursor.execute(
            "UPDATE users SET reset_token = ?, reset_token_expires = ? WHERE id = ?",
            (token, expires, user["id"])
        )
        reset_link = f"/auth/reset-password/{token}"
        return render_template(
            request, "forgot_password.html",
            reset_link=reset_link,
            alert_msg="Password reset link generated! You can use the link below.",
            alert_type="success"
        )

@app.get("/auth/reset-password/{token}", response_class=HTMLResponse)
async def reset_password_page(request: Request, token: str):
    token_clean = token.strip()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, email, reset_token, reset_token_expires FROM users WHERE reset_token = ?", (token_clean,))
        user = cursor.fetchone()
        
    if not user:
        return RedirectResponse(url="/auth/forgot-password?msg=Invalid+or+expired+reset+link.&type=error", status_code=303)
        
    try:
        exp_dt = datetime.fromisoformat(user["reset_token_expires"])
        if datetime.now() > exp_dt:
            return RedirectResponse(url="/auth/forgot-password?msg=Reset+link+has+expired.+Please+request+a+new+one.&type=error", status_code=303)
    except Exception:
        return RedirectResponse(url="/auth/forgot-password?msg=Invalid+reset+token.&type=error", status_code=303)
        
    return render_template(request, "reset_password.html", token=token_clean, target_email=user["email"])

@app.post("/auth/reset-password/{token}")
async def reset_password_submit(
    request: Request,
    token: str,
    new_password: str = Form(...),
    confirm_password: str = Form(...)
):
    token_clean = token.strip()
    if new_password != confirm_password:
        return render_template(request, "reset_password.html", token=token_clean, alert_msg="Passwords do not match.", alert_type="error")
        
    if len(new_password) < 6:
        return render_template(request, "reset_password.html", token=token_clean, alert_msg="Password must be at least 6 characters.", alert_type="error")
        
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, reset_token_expires FROM users WHERE reset_token = ?", (token_clean,))
        user = cursor.fetchone()
        
        if not user:
            return RedirectResponse(url="/auth/forgot-password?msg=Invalid+reset+token.&type=error", status_code=303)
            
        try:
            exp_dt = datetime.fromisoformat(user["reset_token_expires"])
            if datetime.now() > exp_dt:
                return RedirectResponse(url="/auth/forgot-password?msg=Reset+link+expired.&type=error", status_code=303)
        except Exception:
            return RedirectResponse(url="/auth/forgot-password?msg=Invalid+reset+token.&type=error", status_code=303)
            
        pw_hash = hash_password(new_password)
        cursor.execute("UPDATE users SET password_hash = ?, reset_token = '', reset_token_expires = '' WHERE id = ?", (pw_hash, user["id"]))
        
    return RedirectResponse(url="/auth/login?msg=Password+reset+successful!+Please+sign+in+with+your+new+password.&type=success", status_code=303)

# ==========================================
# USER PROFILE & SETTINGS
# ==========================================

@app.get("/profile", response_class=HTMLResponse)
async def user_profile_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/auth/login?msg=Please+sign+in+to+view+profile&type=info", status_code=303)
    return render_template(request, "profile.html", user=user)

@app.post("/profile")
async def user_profile_update(
    request: Request,
    name: str = Form(...),
    institution: str = Form(""),
    avatar: Optional[UploadFile] = File(None)
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=303)
        
    avatar_url = user.get("avatar_url", "")
    if avatar and avatar.filename:
        filename_lower = avatar.filename.lower()
        if any(filename_lower.endswith(ext) for ext in [".jpg", ".jpeg", ".png"]):
            ext = Path(avatar.filename).suffix.lower()
            save_name = f"avatar_{user['id']}_{uuid.uuid4().hex[:8]}{ext}"
            file_dest = AVATARS_DIR / save_name
            with open(file_dest, "wb") as f:
                f.write(await avatar.read())
            avatar_url = f"/uploads/avatars/{save_name}"
            
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE users SET name = ?, institution = ?, avatar_url = ? WHERE id = ?",
            (name.strip(), institution.strip(), avatar_url, user["id"])
        )
        
    return RedirectResponse(url="/profile?msg=Profile+updated+successfully!&type=success", status_code=303)

@app.post("/profile/change-password")
async def user_change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...)
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/auth/login", status_code=303)
        
    if new_password != confirm_password:
        return RedirectResponse(url="/profile?msg=New+passwords+do+not+match&type=error", status_code=303)
        
    if len(new_password) < 6:
        return RedirectResponse(url="/profile?msg=New+password+must+be+at+least+6+characters&type=error", status_code=303)
        
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],))
        row = cursor.fetchone()
        if not row or not verify_password(current_password, row["password_hash"]):
            return RedirectResponse(url="/profile?msg=Current+password+is+incorrect&type=error", status_code=303)
            
        new_pw_hash = hash_password(new_password)
        cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_pw_hash, user["id"]))
        
    return RedirectResponse(url="/profile?msg=Password+changed+successfully!&type=success", status_code=303)

# ==========================================
# SUBMISSION STATUS API (Waiting Screen Poll)
# ==========================================

@app.get("/api/submissions/{submission_id}/status")
async def get_submission_status(request: Request, submission_id: int):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
        
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.id, s.status, s.is_published, s.total_score, s.ai_score, s.final_score, s.updated_at, a.is_published as assignment_published
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        sub = cursor.fetchone()
        
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")
        
    is_pub = bool(sub["is_published"] or sub["assignment_published"])
    return JSONResponse({
        "submission_id": sub["id"],
        "status": sub["status"],
        "is_published": is_pub,
        "total_score": sub["total_score"],
        "updated_at": sub["updated_at"]
    })

# ==========================================
# STUDENT JOIN & PORTAL
# ==========================================

@app.get("/join/{code}")
async def join_assignment_link(request: Request, code: str):
    """
    Shareable link handler for student assignment enrollment: /join/{code}
    """
    code_clean = code.strip().upper()
    user = get_current_user(request)
    
    # If not logged in, redirect to login with return path
    if not user:
        return RedirectResponse(
            url=f"/auth/login?next=/join/{code_clean}&msg=Please+sign+in+or+register+as+a+student+to+join&type=info",
            status_code=303
        )
        
    if user["role"] != "student":
        return RedirectResponse(
            url="/dashboard?msg=You+are+signed+in+as+a+Teacher.+Only+students+can+join+assignments.&type=warning",
            status_code=303
        )

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE code = ?", (code_clean,))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/student/dashboard?msg=Invalid+assignment+code.+Please+check+with+your+teacher.&type=error", status_code=303)
            
        cursor.execute("INSERT OR IGNORE INTO enrollments (student_id, assignment_id) VALUES (?, ?)", (user["id"], assignment["id"]))

    return RedirectResponse(url=f"/student/assignments/{assignment['id']}?msg=Joined+assignment+successfully!&type=success", status_code=303)

@app.post("/student/join")
async def student_join_code(request: Request, code: str = Form(...)):
    """
    Student enters assignment code manually on the student dashboard.
    """
    student = get_current_student(request)
    if not student:
        return RedirectResponse(url="/auth/login", status_code=303)
        
    code_clean = code.strip().upper()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE code = ?", (code_clean,))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/student/dashboard?msg=Assignment+code+not+found.+Please+check+and+try+again.&type=error", status_code=303)
            
        cursor.execute("INSERT OR IGNORE INTO enrollments (student_id, assignment_id) VALUES (?, ?)", (student["id"], assignment["id"]))

    return RedirectResponse(url=f"/student/assignments/{assignment['id']}?msg=Joined+assignment+successfully!&type=success", status_code=303)

@app.get("/student/dashboard", response_class=HTMLResponse)
async def student_dashboard_page(request: Request):
    student = get_current_student(request)
    if not student:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 
                a.id, a.title, a.subject, a.total_marks, a.due_date, a.code, a.is_published,
                u.name as teacher_name,
                s.id as submission_id, s.status as submission_status,
                s.total_score, s.ai_score, s.final_score, s.created_at as submitted_at,
                s.is_published as sub_is_published
            FROM enrollments e
            JOIN assignments a ON e.assignment_id = a.id
            JOIN users u ON a.teacher_id = u.id
            LEFT JOIN submissions s ON s.assignment_id = a.id AND s.student_id = ?
            WHERE e.student_id = ?
            ORDER BY a.created_at DESC
        """, (student["id"], student["id"]))
        assignments = cursor.fetchall()

    return render_template(request, "student_dashboard.html", assignments=assignments)

@app.get("/student/assignments/{assignment_id}", response_class=HTMLResponse)
async def student_assignment_page(request: Request, assignment_id: int):
    student = get_current_student(request)
    if not student:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT a.*, u.name as teacher_name
            FROM assignments a
            JOIN users u ON a.teacher_id = u.id
            WHERE a.id = ?
        """, (assignment_id,))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/student/dashboard?msg=Assignment+not+found&type=error", status_code=303)

        # Auto-enroll student if not enrolled yet
        cursor.execute("INSERT OR IGNORE INTO enrollments (student_id, assignment_id) VALUES (?, ?)", (student["id"], assignment_id))

        # Check existing submission for this student
        cursor.execute("SELECT * FROM submissions WHERE assignment_id = ? AND student_id = ?", (assignment_id, student["id"]))
        submission = cursor.fetchone()

        answers = []
        if submission:
            cursor.execute("""
                SELECT sa.*, q.question_number, q.question_text, q.max_marks
                FROM submission_answers sa
                JOIN questions q ON sa.question_id = q.id
                WHERE sa.submission_id = ?
                ORDER BY q.question_number ASC
            """, (submission["id"],))
            answers = cursor.fetchall()

        # Questions list for students (note: never exposes model_answer or rubric_notes)
        cursor.execute("""
            SELECT question_number, question_text, max_marks
            FROM questions
            WHERE assignment_id = ?
            ORDER BY question_number ASC
        """, (assignment_id,))
        questions = cursor.fetchall()

    is_past_due = check_is_past_due(assignment["due_date"])

    return render_template(
        request,
        "student_assignment.html",
        assignment=assignment,
        questions=questions,
        submission=submission,
        answers=answers,
        is_past_due=is_past_due,
        teacher={"name": assignment["teacher_name"]}
    )

@app.post("/student/assignments/{assignment_id}/submit")
async def student_assignment_submit(
    request: Request,
    assignment_id: int,
    background_tasks: BackgroundTasks,
    student_roll: str = Form(...),
    files: list[UploadFile] = File(...)
):
    student = get_current_student(request)
    if not student:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ?", (assignment_id,))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/student/dashboard?msg=Assignment+not+found&type=error", status_code=303)

        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (assignment_id,))
        questions = cursor.fetchall()

    # 1. Check Due Date
    if check_is_past_due(assignment["due_date"]):
        return RedirectResponse(
            url=f"/student/assignments/{assignment_id}?msg=Submission+failed:+The+due+date+has+passed.&type=error",
            status_code=303
        )

    # 2. Process Files (PDF, DOCX, or multiple images)
    try:
        proc_result = await process_submission_files(files, questions)
    except Exception as e:
        return RedirectResponse(
            url=f"/student/assignments/{assignment_id}?msg=File+processing+error:+{str(e)}&type=error",
            status_code=303
        )

    saved_paths = proc_result["saved_paths"]
    extracted_text = proc_result["extracted_text"]
    question_answers_map = proc_result["question_answers_map"]
    quality_warnings = proc_result["quality_warnings"]
    primary_path = saved_paths[0] if saved_paths else ""
    original_filenames = ", ".join([f.filename for f in files if f.filename])
    file_type = files[0].content_type or "application/octet-stream" if files else ""

    # 3. Store or Update Submission
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM submissions WHERE assignment_id = ? AND student_id = ?", (assignment_id, student["id"]))
        existing_sub = cursor.fetchone()

        if existing_sub:
            submission_id = existing_sub["id"]
            cursor.execute("""
                UPDATE submissions
                SET student_roll = ?, file_path = ?, file_paths = ?, file_type = ?,
                    original_filename = ?, extracted_raw_text = ?, status = 'Grading',
                    total_score = 0.0, ai_score = 0.0, final_score = 0.0,
                    teacher_notes = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (
                student_roll.strip(),
                primary_path,
                json.dumps(saved_paths),
                file_type,
                original_filenames,
                extracted_text,
                "; ".join(quality_warnings) if quality_warnings else "",
                submission_id
            ))
            cursor.execute("DELETE FROM submission_answers WHERE submission_id = ?", (submission_id,))
        else:
            cursor.execute("""
                INSERT INTO submissions (
                    assignment_id, student_id, student_name, student_roll,
                    file_path, file_paths, file_type, original_filename,
                    extracted_raw_text, status, total_score, ai_score, final_score,
                    is_published, teacher_notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Grading', 0.0, 0.0, 0.0, ?, ?)
            """, (
                assignment_id,
                student["id"],
                student["name"],
                student_roll.strip(),
                primary_path,
                json.dumps(saved_paths),
                file_type,
                original_filenames,
                extracted_text,
                assignment["is_published"],
                "; ".join(quality_warnings) if quality_warnings else ""
            ))
            submission_id = cursor.lastrowid

        # Insert placeholder answers for grading
        for q in questions:
            q_num = q["question_number"]
            s_ans = question_answers_map.get(q_num, "")
            cursor.execute("""
                INSERT INTO submission_answers (
                    submission_id, question_id, student_answer, marks_awarded, max_marks,
                    status, reasoning, missing_points, feedback, confidence, needs_review
                ) VALUES (?, ?, ?, 0.0, ?, 'pending', 'Grading with AI in progress...', '', '', 1.0, 0)
            """, (
                submission_id,
                q["id"],
                s_ans,
                q["max_marks"]
            ))

    # 4. Trigger Non-blocking Background AI Grading
    background_tasks.add_task(grade_submission_background, submission_id)

    msg = "Answer+paper+submitted+successfully!+AI+grading+is+in+progress+in+the+background."
    if quality_warnings:
        msg += "+Notice:+" + "+".join(quality_warnings[:1])

    return RedirectResponse(
        url=f"/student/assignments/{assignment_id}?msg={msg}&type=success",
        status_code=303
    )


# ==========================================
# TEACHER DASHBOARD & ASSIGNMENTS
# ==========================================

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request):
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)
        
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 
                a.id, a.title, a.subject, a.total_marks, a.strictness, a.created_at,
                a.code, a.due_date, a.is_published,
                (SELECT COUNT(*) FROM questions q WHERE q.assignment_id = a.id) as question_count,
                (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id) as submission_count,
                (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id AND s.status = 'Needs Review') as needs_review_count
            FROM assignments a
            WHERE a.teacher_id = ?
            ORDER BY a.created_at DESC
        """, (teacher["id"],))
        assignments = cursor.fetchall()
        
    return render_template(request, "dashboard.html", assignments=assignments)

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
    questions_json: str = Form(...),
    due_date: Optional[str] = Form(None),
    answer_key_file: Optional[UploadFile] = File(None)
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

    # Save optional answer key file
    answer_key_path = None
    if answer_key_file and answer_key_file.filename:
        ak_bytes = await answer_key_file.read()
        if ak_bytes:
            ext = Path(answer_key_file.filename).suffix.lower()
            unique_ak = f"answerkey_{uuid.uuid4().hex[:8]}{ext}"
            ak_dest = UPLOAD_DIR / unique_ak
            with open(ak_dest, "wb") as f:
                f.write(ak_bytes)
            answer_key_path = str(ak_dest)

    code = generate_assignment_code()
    clean_due = due_date.strip() if due_date and due_date.strip() else None

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO assignments (teacher_id, title, subject, total_marks, strictness, code, due_date, answer_key_file, is_published)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
        """, (teacher["id"], title.strip(), subject.strip(), total_marks, strictness, code, clean_due, answer_key_path))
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

    return RedirectResponse(url=f"/assignments/{assignment_id}?msg=Assignment+created+successfully!+Student+Join+Code:+{code}&type=success", status_code=303)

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

@app.post("/assignments/{assignment_id}/publish")
async def toggle_publish_assignment(request: Request, assignment_id: int):
    """
    Teacher toggle to publish/unpublish graded results to students.
    """
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT is_published FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        row = cursor.fetchone()
        if not row:
            return RedirectResponse(url="/dashboard?msg=Assignment+not+found&type=error", status_code=303)

        new_state = 0 if row["is_published"] == 1 else 1
        cursor.execute("UPDATE assignments SET is_published = ? WHERE id = ?", (new_state, assignment_id))
        cursor.execute("UPDATE submissions SET is_published = ? WHERE assignment_id = ?", (new_state, assignment_id))

    status_msg = "Results+published+to+students!" if new_state == 1 else "Results+unpublished.+Students+cannot+see+grades."
    return RedirectResponse(url=f"/assignments/{assignment_id}?msg={status_msg}&type=success", status_code=303)

@app.post("/assignments/{assignment_id}/due-date")
async def update_assignment_due_date(
    request: Request,
    assignment_id: int,
    due_date: Optional[str] = Form(None)
):
    """
    Teacher updates or clears the due date for an assignment.
    """
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    clean_due = due_date.strip() if due_date and due_date.strip() else None

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        if not cursor.fetchone():
            return RedirectResponse(url="/dashboard?msg=Assignment+not+found&type=error", status_code=303)

        cursor.execute("UPDATE assignments SET due_date = ? WHERE id = ?", (clean_due, assignment_id))

    msg = f"Due+date+updated+successfully!" if clean_due else "Due+date+cleared+(no+deadline)!"
    return RedirectResponse(url=f"/assignments/{assignment_id}?msg={msg}&type=success", status_code=303)

@app.post("/assignments/{assignment_id}/delete")
async def delete_assignment(request: Request, assignment_id: int):
    """
    Teacher deletes an assignment and all its questions, student submissions, and files.
    """
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (assignment_id, teacher["id"]))
        assignment = cursor.fetchone()
        if not assignment:
            return RedirectResponse(url="/dashboard?msg=Assignment+not+found&type=error", status_code=303)

        # 1. Fetch file paths for all submissions to remove files from disk
        cursor.execute("SELECT file_path, file_paths FROM submissions WHERE assignment_id = ?", (assignment_id,))
        subs = cursor.fetchall()
        for sub in subs:
            if sub["file_path"]:
                try:
                    p = Path(sub["file_path"])
                    if p.exists():
                        p.unlink()
                except Exception:
                    pass
            try:
                paths = json.loads(sub.get("file_paths") or "[]")
                for path_str in paths:
                    p = Path(path_str)
                    if p.exists():
                        p.unlink()
            except Exception:
                pass

        # 2. Delete optional answer key file
        if assignment.get("answer_key_file"):
            try:
                p = Path(assignment["answer_key_file"])
                if p.exists():
                    p.unlink()
            except Exception:
                pass

        # 3. Delete assignment (cascades to questions, submissions, answers, enrollments)
        cursor.execute("DELETE FROM assignments WHERE id = ?", (assignment_id,))

    return RedirectResponse(url="/dashboard?msg=Assignment+deleted+successfully!&type=success", status_code=303)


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

    try:
        await grade_submission_background(submission_id)
        
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT status FROM submissions WHERE id = ?", (submission_id,))
            row = cursor.fetchone()
            final_status = row["status"] if row else "Graded"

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
            SET total_score = ?, final_score = ?, status = ?, teacher_notes = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (round(total_score, 1), round(total_score, 1), new_status, teacher_notes.strip() if teacher_notes else "", submission_id))

    return RedirectResponse(
        url=f"/submissions/{submission_id}/review?msg=Review+saved+and+grade+{new_status.lower()}!&type=success",
        status_code=303
    )

@app.post("/submissions/{submission_id}/delete")
async def delete_submission(request: Request, submission_id: int):
    """
    Teacher deletes an individual student submission and cleans up uploaded files.
    """
    teacher = get_current_teacher(request)
    if not teacher:
        return RedirectResponse(url="/auth/login", status_code=303)

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.*, a.teacher_id, s.assignment_id
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        sub = cursor.fetchone()
        if not sub or sub["teacher_id"] != teacher["id"]:
            return RedirectResponse(url="/dashboard?msg=Submission+not+found&type=error", status_code=303)

        assignment_id = sub["assignment_id"]

        # Clean up files from disk
        if sub["file_path"]:
            try:
                p = Path(sub["file_path"])
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        try:
            paths = json.loads(sub.get("file_paths") or "[]")
            for path_str in paths:
                p = Path(path_str)
                if p.exists():
                    p.unlink()
        except Exception:
            pass

        # Delete submission record (cascades to submission_answers)
        cursor.execute("DELETE FROM submissions WHERE id = ?", (submission_id,))

    return RedirectResponse(url=f"/assignments/{assignment_id}?msg=Student+submission+deleted+successfully!&type=success", status_code=303)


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
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT s.file_path, s.original_filename, s.file_type, s.student_id, a.teacher_id
            FROM submissions s
            JOIN assignments a ON s.assignment_id = a.id
            WHERE s.id = ?
        """, (submission_id,))
        sub = cursor.fetchone()

    if not sub:
        raise HTTPException(status_code=404, detail="File not found")

    if user["role"] == "teacher" and sub["teacher_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Unauthorized")
    if user["role"] == "student" and sub["student_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Unauthorized")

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
