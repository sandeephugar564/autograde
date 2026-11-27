import os
import uuid
from pathlib import Path
from PIL import Image, ImageFilter, ImageStat
import pypdf
import docx
from app.config import ALLOWED_EXTENSIONS, MAX_FILE_SIZE_MB, UPLOAD_DIR

def validate_file(filename: str, file_size_bytes: int) -> tuple[bool, str]:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"File format '{ext}' is not supported. Please upload PDF, DOCX, JPG, or PNG."
    if file_size_bytes > MAX_FILE_SIZE_MB * 1024 * 1024:
        return False, f"File size exceeds the {MAX_FILE_SIZE_MB}MB limit."
    return True, ""

def analyze_image_quality(image_path: str) -> list[str]:
    """
    Checks if an image file is too dark or blurry and returns any warnings.
    """
    warnings = []
    try:
        with Image.open(image_path) as img:
            gray = img.convert('L')
            
            # 1. Brightness check (mean luminance 0-255)
            stat = ImageStat.Stat(gray)
            mean_brightness = stat.mean[0]
            if mean_brightness < 65:
                warnings.append(f"Image appears dark (brightness: {mean_brightness:.1f}/255). Ensure text is legible.")
            
            # 2. Blur / sharpness check using edge detection
            edges = gray.filter(ImageFilter.FIND_EDGES)
            edge_stat = ImageStat.Stat(edges)
            edge_variance = edge_stat.var[0]
            
            if edge_variance < 35:
                warnings.append("Image appears blurry or low contrast. Ensure handwriting is sharp.")
    except Exception as e:
        warnings.append(f"Could not verify image clarity: {str(e)}")
    
    return warnings

def extract_typed_text(file_path: str) -> tuple[str, bool]:
    """
    Extracts text from typed files.
    Returns: (extracted_text, is_scanned_or_image)
    """
    ext = Path(file_path).suffix.lower()
    text = ""
    
    try:
        if ext == ".pdf":
            reader = pypdf.PdfReader(file_path)
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
            text = text.strip()
            if len(text) < 40:
                return text, True
            return text, False
            
        elif ext == ".docx":
            doc = docx.Document(file_path)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        paragraphs.append(row_text)
            text = "\n".join(paragraphs).strip()
            return text, False
            
        elif ext == ".txt":
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read().strip(), False
            
        elif ext in {".jpg", ".jpeg", ".png"}:
            return "", True
            
    except Exception as e:
        return f"Error reading file: {str(e)}", True
        
    return text, False

async def process_submission_files(files: list, questions: list) -> dict:
    """
    Validates, saves, extracts text, and optionally OCRs multiple uploaded submission files.
    Returns: {
        'saved_paths': list[str],
        'extracted_text': str,
        'question_answers_map': dict[int, str],
        'quality_warnings': list[str]
    }
    """
    saved_paths = []
    quality_warnings = []
    image_items = []
    typed_texts = []

    for file in files:
        if not file or not getattr(file, "filename", None):
            continue
        file_bytes = await file.read()
        if not file_bytes:
            continue
            
        is_valid, err = validate_file(file.filename, len(file_bytes))
        if not is_valid:
            raise ValueError(f"{file.filename}: {err}")
            
        ext = Path(file.filename).suffix.lower()
        unique_name = f"{uuid.uuid4().hex[:12]}_{Path(file.filename).stem}{ext}"
        saved_file = UPLOAD_DIR / unique_name
        with open(saved_file, "wb") as f:
            f.write(file_bytes)
        saved_paths.append(str(saved_file))
        
        if ext in {".jpg", ".jpeg", ".png"}:
            warns = analyze_image_quality(str(saved_file))
            quality_warnings.extend(warns)
            mime = "image/png" if ext == ".png" else "image/jpeg"
            image_items.append((file_bytes, mime))
        elif ext == ".pdf":
            text, is_scan = extract_typed_text(str(saved_file))
            if is_scan or len(text.strip()) < 40:
                # Scanned handwritten PDF: send directly to Gemini Vision OCR
                image_items.append((file_bytes, "application/pdf"))
            else:
                typed_texts.append(text)
        else:
            text, is_scan = extract_typed_text(str(saved_file))
            if text:
                typed_texts.append(text)

    question_answers_map = {}
    if image_items:
        from app.ai_service import ocr_multiple_images_and_split
        from app.config import GEMINI_API_KEY
        if GEMINI_API_KEY:
            try:
                question_answers_map = await ocr_multiple_images_and_split(image_items, questions)
            except Exception as e:
                quality_warnings.append(f"Vision OCR notice: {str(e)}")
        else:
            quality_warnings.append("Gemini API key is not configured for OCR handwriting transcription.")

    combined_typed = "\n\n".join(typed_texts).strip()

    if combined_typed:
        lower_text = combined_typed.lower()
        for idx, q in enumerate(questions):
            q_num = q["question_number"]
            if q_num not in question_answers_map or not question_answers_map[q_num]:
                marker = f"question {q_num}"
                marker_alt = f"q{q_num}"
                pos = lower_text.find(marker)
                if pos == -1:
                    pos = lower_text.find(marker_alt)
                if pos != -1:
                    next_pos = len(combined_typed)
                    if idx + 1 < len(questions):
                        next_marker = f"question {questions[idx+1]['question_number']}"
                        next_marker_alt = f"q{questions[idx+1]['question_number']}"
                        npos = lower_text.find(next_marker, pos + len(marker))
                        if npos == -1:
                            npos = lower_text.find(next_marker_alt, pos + len(marker))
                        if npos != -1:
                            next_pos = npos
                    question_answers_map[q_num] = combined_typed[pos:next_pos].strip()
                else:
                    question_answers_map[q_num] = combined_typed if (idx == 0 and len(questions) == 1) else ""

    combined_text = combined_typed
    if question_answers_map:
        combined_text = "\n\n".join([f"Question {q_num}:\n{ans}" for q_num, ans in question_answers_map.items() if ans])

    return {
        "saved_paths": saved_paths,
        "extracted_text": combined_text,
        "question_answers_map": question_answers_map,
        "quality_warnings": quality_warnings
    }
