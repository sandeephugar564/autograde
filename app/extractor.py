import os
from pathlib import Path
from PIL import Image, ImageFilter, ImageStat
import pypdf
import docx
from app.config import ALLOWED_EXTENSIONS, MAX_FILE_SIZE_MB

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
                warnings.append(f"Image appears dark (brightness score: {mean_brightness:.1f}/255). Ensure text is legible.")
            
            # 2. Blur / sharpness check using edge detection
            # Apply 3x3 Laplacian filter to detect edge intensity variance
            edges = gray.filter(ImageFilter.FIND_EDGES)
            edge_stat = ImageStat.Stat(edges)
            edge_variance = edge_stat.var[0]
            
            # Very low edge variance typically indicates blur or low contrast
            if edge_variance < 35:
                warnings.append("Image appears blurry or low contrast. Ensure handwriting is sharp.")
    except Exception as e:
        warnings.append(f"Could not fully verify image clarity: {str(e)}")
    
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
            # If a PDF has no or very little text, it's likely scanned images inside a PDF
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
            
        elif ext in {".jpg", ".jpeg", ".png"}:
            # Images require AI vision model
            return "", True
            
    except Exception as e:
        return f"Error reading file: {str(e)}", True
        
    return text, False
