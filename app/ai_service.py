import asyncio
import base64
import json
import re
from pathlib import Path
import httpx
from app.config import GEMINI_API_KEY, AI_MODEL
from app.database import get_db

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-flash-latest"
]

async def call_gemini_api(payload: dict, model_name: str = None) -> dict:
    """
    Sends a request to Google Gemini API using httpx with automatic backoff retry
    and fallback cascade across available models if experiencing 503 high demand or 429 rate limit.
    """
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured in .env. Please add your key to enable live AI grading and OCR.")
        
    primary_model = (model_name or AI_MODEL).replace("models/", "")
    models_to_try = [primary_model]
    for fb in FALLBACK_MODELS:
        if fb not in models_to_try:
            models_to_try.append(fb)

    headers = {"Content-Type": "application/json"}
    last_error = ""

    async with httpx.AsyncClient(timeout=45.0, verify=False) as client:
        for model in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
            for attempt in range(2):
                try:
                    response = await client.post(url, headers=headers, json=payload)
                    if response.status_code == 200:
                        data = response.json()
                        try:
                            candidate = data["candidates"][0]
                            text = candidate["content"]["parts"][0]["text"]
                            return {"raw_text": text, "model_used": model}
                        except (KeyError, IndexError):
                            raise RuntimeError(f"Unexpected response structure from Gemini API: {data}")

                    elif response.status_code in {503, 429}:
                        err_msg = ""
                        try:
                            err_msg = response.json().get("error", {}).get("message", "")
                        except Exception:
                            pass
                        last_error = f"{model} busy ({response.status_code}): {err_msg or 'High demand'}"
                        if attempt == 0:
                            await asyncio.sleep(1.2)
                            continue
                        else:
                            break  # Move to next model in cascade

                    elif response.status_code in {404, 400}:
                        err_msg = ""
                        try:
                            err_msg = response.json().get("error", {}).get("message", "")
                        except Exception:
                            pass
                        last_error = f"{model} returned {response.status_code}: {err_msg}"
                        break  # Immediately cascade to next model

                    else:
                        err_msg = response.text
                        try:
                            err_msg = response.json().get("error", {}).get("message", response.text)
                        except Exception:
                            pass
                        last_error = f"{model} error ({response.status_code}): {err_msg}"
                        break

                except (httpx.TimeoutException, httpx.NetworkError) as net_err:
                    last_error = f"{model} network/timeout error: {str(net_err)}"
                    if attempt == 0:
                        await asyncio.sleep(1.0)
                        continue
                    break
                except Exception as ex:
                    last_error = f"{model} error: {str(ex)}"
                    break

    raise RuntimeError(f"Gemini API temporarily busy: {last_error}")

def clean_json_text(text: str) -> str:
    """Removes markdown code blocks around JSON if present."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
        text = re.sub(r"```\s*$", "", text, flags=re.MULTILINE)
    return text.strip()

async def ocr_handwriting_and_split(image_bytes: bytes, mime_type: str, questions: list[dict]) -> dict[int, str]:
    """Single image handwriting OCR."""
    return await ocr_multiple_images_and_split([(image_bytes, mime_type)], questions)

async def ocr_multiple_images_and_split(images_list: list[tuple[bytes, str]], questions: list[dict]) -> dict[int, str]:
    """
    Uses Gemini Vision to read handwritten or scanned student paper (supporting multiple pages/photos)
    and split the transcribed text by question number.
    Returns: { question_number: student_answer_text }
    """
    q_desc = "\n".join([f"Question {q['question_number']}: {q['question_text']}" for q in questions])
    
    prompt = f"""You are an expert OCR vision system assisting a teacher in grading student submissions.
Read the student's submission from the provided image(s) or document file(s) carefully, transcribing all text and handwriting across all pages.
Then, map the student's written answers to the respective questions below:

QUESTIONS:
{q_desc}

INSTRUCTIONS:
1. Accurately transcribe handwriting, equations, diagrams/descriptions, and text.
2. Separate the student's answers by question number.
3. If an answer to a question is missing or unattempted, return an empty string for that question.
4. Output STRICTLY a valid JSON object where keys are the question numbers as strings (e.g. "1", "2") and values are the student's transcribed text.

Output format example:
{{
  "1": "Photosynthesis is the process by which plants use sunlight...",
  "2": "Chloroplasts contain chlorophyll which absorbs light energy."
}}
"""
    
    parts = [{"text": prompt}]
    for img_bytes, mtype in images_list:
        b64_image = base64.b64encode(img_bytes).decode("utf-8")
        parts.append({
            "inline_data": {
                "mime_type": mtype,
                "data": b64_image
            }
        })
    
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "response_mime_type": "application/json"
        }
    }
    
    res = await call_gemini_api(payload)
    raw = clean_json_text(res.get("raw_text", "{}"))
    
    try:
        parsed = json.loads(raw)
        result = {}
        for q in questions:
            q_num = q["question_number"]
            val = parsed.get(str(q_num), parsed.get(q_num, parsed.get(f"Question {q_num}", parsed.get(f"Q{q_num}", ""))))
            result[q_num] = str(val).strip()
        return result
    except Exception:
        return {q["question_number"]: raw if idx == 0 else "" for idx, q in enumerate(questions)}

async def grade_student_answer(
    question: dict,
    student_answer: str,
    strictness: str = "balanced",
    retries: int = 2
) -> dict:
    """
    Grades a single student answer against model answer and rubric notes.
    Includes schema validation and automatic retries for malformed JSON.
    """
    max_marks = float(question["max_marks"])
    
    strictness_instructions = {
        "strict": "STRICT GRADING: Deduct marks for any missing terminology, incomplete explanations, or minor scientific inaccuracies. Full marks only for complete, rigorous answers.",
        "balanced": "BALANCED GRADING: Reward core conceptual understanding and key steps. Grant partial credit fairly when major concepts are grasped, even if minor details are missed.",
        "lenient": "LENIENT GRADING: Be generous. Award full or near-full marks if the student understands the general idea, even with informal wording or minor errors."
    }.get(strictness.lower(), "BALANCED GRADING: Fair evaluation based on concepts and clarity.")

    prompt = f"""You are an objective, encouraging academic grader evaluating a student's answer.

QUESTION {question['question_number']}: {question['question_text']}
MAX MARKS: {max_marks}

MODEL / REFERENCE ANSWER:
{question['model_answer']}

GRADING RUBRIC / NOTES:
{question.get('rubric_notes', 'Grade based on accuracy and conceptual completeness.')}

GRADING PHILOSOPHY:
{strictness_instructions}

IMPORTANT INSTRUCTIONS:
- Accept different wordings, synonyms, and paraphrasing of correct answers. Do NOT penalize a student solely for using different phrasing than the model answer if the meaning is scientifically/factually correct.
- If the student answer is completely empty, blank, or states 'I do not know', award 0 marks with confidence 1.0.
- Determine a confidence score between 0.00 and 1.00 based on handwriting legibility, answer ambiguity, or borderline correctness. If confidence is below 0.70, the teacher must manually review it.

STUDENT'S ANSWER:
\"\"\"{student_answer.strip() if student_answer.strip() else '[No answer provided]'}\"\"\"

Output STRICTLY a valid JSON object with EXACTLY these keys:
{{
  "marks_awarded": float (number between 0 and {max_marks}),
  "status": string ("correct", "partial", or "incorrect"),
  "reasoning": string (short 1-2 sentence explanation of why this grade was awarded),
  "missing_points": string (brief list of points the student missed, or "None"),
  "feedback": string (encouraging and actionable feedback for the student),
  "confidence": float (between 0.0 and 1.0)
}}
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "response_mime_type": "application/json"
        }
    }

    last_error = None
    for attempt in range(retries + 1):
        try:
            res = await call_gemini_api(payload)
            clean_text = clean_json_text(res.get("raw_text", "{}"))
            data = json.loads(clean_text)
            
            # Schema validation
            marks = float(data.get("marks_awarded", 0.0))
            marks = max(0.0, min(marks, max_marks))
            
            status_val = str(data.get("status", "partial")).lower().strip()
            if status_val not in {"correct", "partial", "incorrect"}:
                status_val = "correct" if marks >= (max_marks * 0.8) else ("partial" if marks > 0 else "incorrect")
                
            confidence = float(data.get("confidence", 0.85))
            confidence = max(0.0, min(confidence, 1.0))
            
            needs_review = 1 if confidence < 0.70 else 0
            
            return {
                "marks_awarded": round(marks, 1),
                "status": status_val,
                "reasoning": str(data.get("reasoning", "")).strip(),
                "missing_points": str(data.get("missing_points", "None")).strip(),
                "feedback": str(data.get("feedback", "")).strip(),
                "confidence": round(confidence, 2),
                "needs_review": needs_review
            }
        except Exception as e:
            last_error = e
            if attempt < retries:
                payload["contents"].append({
                    "role": "model",
                    "parts": [{"text": "I will format my response as pure JSON without markdown."}]
                })
                payload["contents"].append({
                    "role": "user",
                    "parts": [{"text": "Retry and provide only valid JSON adhering to the specified schema."}]
                })
    
    raise RuntimeError(f"Grading failed after retries: {str(last_error)}")

async def grade_submission_background(submission_id: int):
    """
    Background worker that runs OCR (if needed) and grades all answers with Gemini AI.
    Updates the database asynchronously so student upload does not freeze.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE submissions SET status = 'Grading' WHERE id = ?", (submission_id,))
        cursor.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,))
        sub = cursor.fetchone()
        if not sub:
            return
            
        cursor.execute("SELECT * FROM assignments WHERE id = ?", (sub["assignment_id"],))
        assignment = cursor.fetchone()
        
        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (sub["assignment_id"],))
        questions = cursor.fetchall()
        
        cursor.execute("SELECT * FROM submission_answers WHERE submission_id = ? ORDER BY id ASC", (submission_id,))
        answers = cursor.fetchall()

    try:
        # 1. Parse file paths (handles multi-photo uploads)
        try:
            file_paths = json.loads(sub.get("file_paths") or "[]")
        except Exception:
            file_paths = []
        if not file_paths and sub.get("file_path"):
            file_paths = [sub["file_path"]]

        # 2. Check for images or scanned PDFs requiring handwriting OCR
        image_tuples = []
        for fp in file_paths:
            path_obj = Path(fp)
            ext = path_obj.suffix.lower()
            if ext in {".jpg", ".jpeg", ".png"} and path_obj.exists():
                mtype = "image/png" if ext == ".png" else "image/jpeg"
                with open(path_obj, "rb") as f:
                    image_tuples.append((f.read(), mtype))
            elif ext == ".pdf" and path_obj.exists():
                from app.extractor import extract_typed_text
                text, is_scan = extract_typed_text(str(path_obj))
                if is_scan or len(text.strip()) < 40:
                    with open(path_obj, "rb") as f:
                        image_tuples.append((f.read(), "application/pdf"))

        # Run vision OCR across images if present and API key is set
        if image_tuples and GEMINI_API_KEY:
            transcribed = await ocr_multiple_images_and_split(image_tuples, questions)
            with get_db() as conn:
                cursor = conn.cursor()
                raw_text_parts = []
                for q in questions:
                    q_num = q["question_number"]
                    ans_text = transcribed.get(q_num, "")
                    if ans_text:
                        raw_text_parts.append(f"Question {q_num}:\n{ans_text}")
                        cursor.execute("""
                            UPDATE submission_answers SET student_answer = ?
                            WHERE submission_id = ? AND question_id = ?
                        """, (ans_text, submission_id, q["id"]))
                if raw_text_parts:
                    cursor.execute("""
                        UPDATE submissions SET extracted_raw_text = ? WHERE id = ?
                    """, ("\n\n".join(raw_text_parts), submission_id))
                
                # Reload answers
                cursor.execute("SELECT * FROM submission_answers WHERE submission_id = ? ORDER BY id ASC", (submission_id,))
                answers = cursor.fetchall()

        # 3. Grade each answer with Gemini
        total_awarded = 0.0
        any_needs_review = False
        strictness = assignment.get("strictness", "balanced") if assignment else "balanced"

        for ans in answers:
            matching_q = next((q for q in questions if q["id"] == ans["question_id"]), None)
            if not matching_q:
                continue

            student_ans = ans.get("student_answer") or ""
            graded = await grade_student_answer(
                question=matching_q,
                student_answer=student_ans,
                strictness=strictness
            )

            marks = graded["marks_awarded"]
            total_awarded += marks
            if graded["needs_review"] == 1:
                any_needs_review = True

            with get_db() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    UPDATE submission_answers
                    SET marks_awarded = ?, status = ?, reasoning = ?, missing_points = ?,
                        feedback = ?, confidence = ?, needs_review = ?
                    WHERE id = ?
                """, (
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
        total_awarded = round(total_awarded, 1)

        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE submissions
                SET ai_score = ?, final_score = ?, total_score = ?, status = ?, teacher_notes = '', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (total_awarded, total_awarded, total_awarded, final_status, submission_id))

    except Exception as e:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE submissions
                SET status = 'Failed', teacher_notes = ?
                WHERE id = ?
            """, (f"Grading error: {str(e)}", submission_id))
