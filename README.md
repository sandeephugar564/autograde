# Project AutoGrade 🎓

A working prototype of **Project AutoGrade**: an AI-assisted web application where teachers upload student assignments (PDF, DOCX, JPG, PNG) and Gemini AI grades them against an answer key and rubric notes. Teachers can review and override every grade on an interactive side-by-side split screen, then export marks to CSV.

---

## Prototype Features

1. **Teacher Login & Privacy**: Simple teacher signup, login, and secure sessions. Each teacher sees only their own data.
2. **Create Assignment**: Define title, subject, total marks, questions with marks per question, model answers, rubric notes, and strictness (*Strict*, *Balanced*, or *Lenient*).
3. **Upload Submissions**: Drag-and-drop student papers (PDF, DOCX, JPG, PNG). Validates file format and size (<15MB). Warns if an image is blurry or too dark.
4. **Text Extraction**: Reads typed files (PDF, DOCX). For handwritten papers and scans, utilizes AI vision OCR to read handwriting and split answers by question. Allows the teacher to edit the extracted text.
5. **AI Grading Engine**: Evaluates student answers against model answers and rubric notes. Returns marks, status (*correct*, *partial*, *incorrect*), reasoning, missing points, and student feedback. Flags low-confidence answers as *"Needs Review"*. Includes schema validation and auto-retries for malformed JSON.
6. **Side-by-Side Teacher Review**: Original student paper on the left pane; editable extracted text and AI marks on the right pane. Teacher can override any marks or feedback and click **Approve Grade**.
7. **Results & CSV Export**: Complete marks sheet for the assignment with individual question scores, total score, percentage, and one-click CSV export.
8. **Instant Demo Data**: Pre-seeded with 1 sample assignment (*Biology Quiz*) and 2 sample student submissions (*Alice Johnson* - 19/20 Approved; *Bob Smith* - 11/20 Needs Review) to allow immediate testing without uploading files.

---

## Quick Start (How to Run Locally)

### 1. Requirements
- Python 3.10+ (Python 3.12 is recommended and pre-configured)

### 2. Configure Environment
Copy `.env.example` to `.env` (already done locally):
```bash
# Add your Google Gemini API key to .env (Free from https://aistudio.google.com/)
GEMINI_API_KEY=your_actual_api_key_here

# Change AI Model in this single setting if desired:
AI_MODEL=gemini-2.5-flash
```
*(Note: You can explore the UI and sample demo data even without an API key! The key is required when running live OCR on new images or triggering live AI grading).*

### 3. Start the Server
Run in PowerShell:
```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open your browser at:
👉 **http://127.0.0.1:8000**

---

## How to Test Each Phase

### Phase 1: Login & Database
1. Go to `http://127.0.0.1:8000`. You will see the clean teal-and-white Teacher Portal.
2. Click **Create Account**, type any name, email (e.g. `teacher@school.edu`), and password, then click **Create Teacher Account**.
3. You will be redirected to the Dashboard. Verify your name appears in the top navigation.
4. Click the logout icon in the header, then log back in to test session persistence.

### Phase 2: Create Assignment
1. From the dashboard or header, click **+ New Assignment**.
2. Fill in Title (e.g. *Chemistry 101 Midterm*), Subject (*Chemistry*), and Total Marks (*10*).
3. Select Strictness: *Balanced*, *Strict*, or *Lenient*.
4. Notice the dynamic questions builder:
   - Edit Q1 prompt, marks, model answer, and rubric notes.
   - Click **Add Another Question** to add Q2.
   - Notice the live allocated marks counter in the top-right.
5. Click **Save Assignment**. You will land on the Assignment Detail page with your questions listed.

### Phase 3: Upload & Text Extraction
1. On the assignment page, click **Upload Student Paper**.
2. Type Student Name (e.g. *John Doe*) and Roll Number (e.g. *CHEM-05*).
3. Drag and drop any PDF, DOCX, JPG, or PNG file into the drop-zone.
   - Notice: If you choose an image, the client-side analyzer checks if it's too dark or blurry in real-time.
4. Click **Upload & Extract Text**.
5. The paper will be processed, text extracted, and you will land on the side-by-side review screen with the extracted answers pre-filled.

### Phase 4: AI Grading
1. On the review page for the newly uploaded paper, click **Run AI Grading**.
2. The AI will evaluate each question against the model answer and rubric, awarding marks and generating feedback.
3. If an answer has low confidence (< 70%), it automatically flags the submission as **Needs Review**.

### Phase 5: Teacher Review & CSV Export
1. On the side-by-side review page:
   - Left side: View the original student submission file.
   - Right side: View extracted student answers, model answers, and AI-suggested marks.
2. Change any marks in the **Teacher Marks** box: notice the **Total Score** in the top bar recalculates instantly!
3. Edit the feedback text to personalize it.
4. Click **Approve Grade**. The status updates to `Approved`.
5. Return to the assignment page, click **Marks Table & CSV**, and then click **Export to CSV** to download the spreadsheet.

### Phase 6: Instant Demo Data
1. Click **Load Demo Data** in the top navigation bar.
2. It immediately creates the *Biology Quiz: Photosynthesis & Plant Cells* assignment with 2 sample student submissions:
   - **Alice Johnson**: High-scoring typed submission (19.0 / 20.0, Approved).
   - **Bob Smith**: Handwritten style scan (11.0 / 20.0, Needs Review with partial marks & feedback).
3. Open either submission to see the side-by-side review in action!

---

## Free Cloud Deployment (Render.com)

You can deploy this prototype to the cloud in under 3 minutes for free:

1. Push this folder to a GitHub repository:
   ```bash
   git init
   git add .
   git commit -m "Initial AutoGrade prototype"
   git branch -M main
   git remote add origin https://github.com/<your-username>/autograde.git
   git push -u origin main
   ```
2. Go to [Render.com](https://render.com/) and create a free account.
3. Click **New +** ➔ **Web Service**.
4. Select your `autograde` repository.
5. Render will automatically detect `render.yaml` or you can select:
   - **Environment**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
6. Under **Environment Variables**, add:
   - `GEMINI_API_KEY`: *(Your Google AI Studio key)*
   - `AI_MODEL`: `gemini-2.5-flash`
7. Click **Deploy Web Service**.
8. Once deployed, Render will provide a public link (e.g. `https://project-autograde.onrender.com`) that you can share with anyone!
