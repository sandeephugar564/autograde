import base64
import json
import re
from pathlib import Path
import httpx
from app.config import GEMINI_API_KEY, AI_MODEL

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

async def call_gemini_api(payload: dict, model_name: str = None) -> dict:
    """
    Sends a request to the Google Gemini API using httpx.
    """
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured in .env. Please add your key to enable live AI grading and OCR.")
        
    model = (model_name or AI_MODEL).replace("models/", "")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
    
    headers = {"Content-Type": "application/json"}
    
    async with httpx.AsyncClient(timeout=45.0, verify=False) as client:
        response = await client.post(url, headers=headers, json=payload)
        
        # If model is deprecated or overloaded, try fallback model gemini-3.5-flash
        if response.status_code in {404, 503} and model != "gemini-3.5-flash":
            fallback_url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent?key={GEMINI_API_KEY}"
            response = await client.post(fallback_url, headers=headers, json=payload)
            
        if response.status_code != 200:
            error_detail = response.text
            try:
                err_json = response.json()
                error_detail = err_json.get("error", {}).get("message", response.text)
            except Exception:
                pass
            raise RuntimeError(f"Gemini API error ({response.status_code}): {error_detail}")
            
        data = response.json()
        try:
            candidate = data["candidates"][0]
            text = candidate["content"]["parts"][0]["text"]
            return {"raw_text": text}
        except (KeyError, IndexError) as e:
            raise RuntimeError(f"Unexpected response format from Gemini API: {data}")

def clean_json_text(text: str) -> str:
    """Removes markdown code blocks around JSON if present."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.MULTILINE)
        text = re.sub(r"```\s*$", "", text, flags=re.MULTILINE)
    return text.strip()

async def ocr_handwriting_and_split(image_bytes: bytes, mime_type: str, questions: list[dict]) -> dict[int, str]:
    """
    Uses Gemini Vision to read handwritten or scanned student paper
    and split the transcribed text by question number.
    Returns: { question_number: student_answer_text }
    """
    b64_image = base64.b64encode(image_bytes).decode("utf-8")
    
    q_desc = "\n".join([f"Question {q['question_number']}: {q['question_text']}" for q in questions])
    
    prompt = f"""You are an expert OCR vision system assisting a teacher in grading student submissions.
Read the student's submission from the image carefully, transcribing all text and handwriting.
Then, map the student's written answers to the respective questions below:

QUESTIONS:
{q_desc}

INSTRUCTIONS:
1. Accurately transcribe handwriting, equations, and typed text.
2. Separate the student's answers by question number.
3. If an answer to a question is missing or unattempted, return an empty string for that question.
4. Output STRICTLY a valid JSON object where keys are the question numbers as strings (e.g. "1", "2") and values are the student's transcribed text.

Output format example:
{{
  "1": "Photosynthesis is the process by which plants use sunlight...",
  "2": "Chloroplasts contain chlorophyll which absorbs light energy."
}}
"""
    
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": b64_image
                    }
                }
            ]
        }],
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
            val = parsed.get(str(q_num), parsed.get(q_num, ""))
            result[q_num] = str(val).strip()
        return result
    except Exception:
        # Fallback: return raw text as question 1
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
            marks = max(0.0, min(marks, max_marks)) # Clamp marks to [0, max_marks]
            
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
                # Add instruction to strictly return pure JSON on retry
                payload["contents"].append({
                    "role": "model",
                    "parts": [{"text": "I will format my response as pure JSON without markdown."}]
                })
                payload["contents"].append({
                    "role": "user",
                    "parts": [{"text": "Retry and provide only valid JSON adhering to the specified schema."}]
                })
    
    # Fallback if AI call failed completely
    raise RuntimeError(f"Grading failed after retries: {str(last_error)}")
