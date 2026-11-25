import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH

def dict_factory(cursor, row):
    d = {}
    for idx, col in enumerate(cursor.description):
        d[col[0]] = row[idx]
    return d

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = dict_factory
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Teachers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teachers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        # Assignments table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL REFERENCES teachers(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                subject TEXT NOT NULL,
                total_marks REAL NOT NULL,
                strictness TEXT NOT NULL DEFAULT 'balanced',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        # Questions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
                question_number INTEGER NOT NULL,
                question_text TEXT NOT NULL,
                max_marks REAL NOT NULL,
                model_answer TEXT NOT NULL,
                rubric_notes TEXT DEFAULT ''
            );
        """)
        
        # Submissions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
                student_name TEXT NOT NULL,
                student_roll TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_type TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                extracted_raw_text TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Uploaded',
                total_score REAL DEFAULT 0.0,
                teacher_notes TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        # Submission Answers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS submission_answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                submission_id INTEGER NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
                question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                student_answer TEXT DEFAULT '',
                marks_awarded REAL DEFAULT 0.0,
                max_marks REAL DEFAULT 0.0,
                status TEXT DEFAULT 'partial',
                reasoning TEXT DEFAULT '',
                missing_points TEXT DEFAULT '',
                feedback TEXT DEFAULT '',
                confidence REAL DEFAULT 0.0,
                needs_review INTEGER DEFAULT 0
            );
        """)

if __name__ == "__main__":
    init_db()
    print("Database initialized successfully at", DB_PATH)
