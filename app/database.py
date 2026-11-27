import sqlite3
import random
import string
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

def generate_assignment_code(length=6):
    chars = string.ascii_uppercase + string.digits
    # Exclude easily confused chars: 0, O, 1, I
    clean_chars = [c for c in chars if c not in "0O1I"]
    return "".join(random.choices(clean_chars, k=length))

def init_db():
    with get_db() as conn:
        cursor = conn.cursor()
        
        # 1. Users table (Supports both 'teacher' and 'student')
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'teacher',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        # Safe migration: if old 'teachers' table exists, migrate to 'users'
        cursor.execute("SELECT count(*) as cnt FROM sqlite_master WHERE type='table' AND name='teachers'")
        if cursor.fetchone()["cnt"] > 0:
            cursor.execute("""
                INSERT OR IGNORE INTO users (id, name, email, password_hash, role, created_at)
                SELECT id, name, email, password_hash, 'teacher', created_at FROM teachers
            """)

        # Add profile and password reset columns to users if missing
        cursor.execute("PRAGMA table_info(users)")
        user_cols = {col["name"] for col in cursor.fetchall()}
        if "institution" not in user_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN institution TEXT DEFAULT ''")
        if "avatar_url" not in user_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN avatar_url TEXT DEFAULT ''")
        if "reset_token" not in user_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN reset_token TEXT DEFAULT ''")
        if "reset_token_expires" not in user_cols:
            cursor.execute("ALTER TABLE users ADD COLUMN reset_token_expires TEXT DEFAULT ''")
        
        # 2. Assignments table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                subject TEXT NOT NULL,
                total_marks REAL NOT NULL,
                strictness TEXT NOT NULL DEFAULT 'balanced',
                code TEXT UNIQUE,
                due_date TEXT DEFAULT '',
                answer_key_file TEXT DEFAULT '',
                is_published INTEGER DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Check and add new columns to assignments if table was created previously
        cursor.execute("PRAGMA table_info(assignments)")
        assignment_cols = {col["name"] for col in cursor.fetchall()}
        if "code" not in assignment_cols:
            cursor.execute("ALTER TABLE assignments ADD COLUMN code TEXT")
        if "due_date" not in assignment_cols:
            cursor.execute("ALTER TABLE assignments ADD COLUMN due_date TEXT DEFAULT ''")
        if "answer_key_file" not in assignment_cols:
            cursor.execute("ALTER TABLE assignments ADD COLUMN answer_key_file TEXT DEFAULT ''")
        if "is_published" not in assignment_cols:
            cursor.execute("ALTER TABLE assignments ADD COLUMN is_published INTEGER DEFAULT 0")

        # Check if legacy assignments table still references 'teachers' instead of 'users'
        cursor.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='assignments'")
        asgn_master = cursor.fetchone()
        if asgn_master and "REFERENCES teachers" in asgn_master["sql"]:
            cursor.execute("PRAGMA foreign_keys = OFF;")
            cursor.execute("""
                CREATE TABLE assignments_migration (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    total_marks REAL NOT NULL,
                    strictness TEXT NOT NULL DEFAULT 'balanced',
                    code TEXT UNIQUE,
                    due_date TEXT DEFAULT '',
                    answer_key_file TEXT DEFAULT '',
                    is_published INTEGER DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cursor.execute("""
                INSERT INTO assignments_migration (id, teacher_id, title, subject, total_marks, strictness, code, due_date, answer_key_file, is_published, created_at)
                SELECT id, teacher_id, title, subject, total_marks, strictness, code, due_date, answer_key_file, is_published, created_at FROM assignments;
            """)
            cursor.execute("DROP TABLE assignments;")
            cursor.execute("ALTER TABLE assignments_migration RENAME TO assignments;")
            cursor.execute("PRAGMA foreign_keys = ON;")

        # Backfill codes for any existing assignments missing one
        cursor.execute("SELECT id FROM assignments WHERE code IS NULL OR code = ''")
        for row in cursor.fetchall():
            new_code = generate_assignment_code()
            cursor.execute("UPDATE assignments SET code = ? WHERE id = ?", (new_code, row["id"]))

        # 3. Enrollments table (Students joining assignments via code or link)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS enrollments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
                joined_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(student_id, assignment_id)
            );
        """)

        # 4. Questions table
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
        
        # 5. Submissions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
                student_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                student_name TEXT NOT NULL,
                student_roll TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_paths TEXT DEFAULT '[]',
                file_type TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                extracted_raw_text TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Submitted',
                ai_score REAL DEFAULT 0.0,
                final_score REAL DEFAULT 0.0,
                total_score REAL DEFAULT 0.0,
                teacher_notes TEXT DEFAULT '',
                is_published INTEGER DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Check and add new columns to submissions if missing
        cursor.execute("PRAGMA table_info(submissions)")
        submission_cols = {col["name"] for col in cursor.fetchall()}
        if "student_id" not in submission_cols:
            cursor.execute("ALTER TABLE submissions ADD COLUMN student_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
        if "file_paths" not in submission_cols:
            cursor.execute("ALTER TABLE submissions ADD COLUMN file_paths TEXT DEFAULT '[]'")
        if "ai_score" not in submission_cols:
            cursor.execute("ALTER TABLE submissions ADD COLUMN ai_score REAL DEFAULT 0.0")
        if "final_score" not in submission_cols:
            cursor.execute("ALTER TABLE submissions ADD COLUMN final_score REAL DEFAULT 0.0")
        if "is_published" not in submission_cols:
            cursor.execute("ALTER TABLE submissions ADD COLUMN is_published INTEGER DEFAULT 0")

        # 6. Submission Answers table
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
    print("Database updated & migrated successfully at", DB_PATH)
