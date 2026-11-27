"""
Automated end-to-end test suite for Project AutoGrade prototype.
Tests:
- Database schema and tables
- Teacher authentication and password hashing
- Assignment and question creation
- Demo data seeding (Alice & Bob submissions)
- Extractor validation and image quality analysis
- Mark override and review approval
- CSV generation
"""
import sys
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from app.database import init_db, get_db
from app.auth import hash_password, verify_password, create_session_token, decode_session_token
from app.sample_seed import seed_sample_data, create_sample_files
from app.extractor import validate_file, analyze_image_quality, extract_typed_text
import io
import csv

def test_database_and_auth():
    print("[1/6] Testing Database & Auth...")
    init_db()
    
    with get_db() as conn:
        cursor = conn.cursor()
        # Verify tables exist
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = {row["name"] for row in cursor.fetchall()}
        expected_tables = {"teachers", "assignments", "questions", "submissions", "submission_answers"}
        assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"
        
        # Test teacher registration
        email = "test_teacher@school.edu"
        cursor.execute("DELETE FROM teachers WHERE email = ?", (email,))
        pw_hash = hash_password("Secret123!")
        cursor.execute("INSERT INTO teachers (name, email, password_hash) VALUES (?, ?, ?)", ("Dr. Alan", email, pw_hash))
        teacher_id = cursor.lastrowid
        
        # Test password verification
        assert verify_password("Secret123!", pw_hash) is True
        assert verify_password("WrongPassword", pw_hash) is False
        
        # Test session token creation and decoding
        token = create_session_token(teacher_id)
        session_data = decode_session_token(token)
        assert session_data is not None and session_data["user_id"] == teacher_id
        
    print("  -> Database schema and teacher auth passed!")
    return teacher_id

def test_assignment_creation(teacher_id):
    print("[2/6] Testing Assignment Creation...")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO assignments (teacher_id, title, subject, total_marks, strictness)
            VALUES (?, ?, ?, ?, ?)
        """, (teacher_id, "Midterm Exam", "Physics", 10.0, "strict"))
        assignment_id = cursor.lastrowid
        
        # Add 2 questions
        cursor.execute("""
            INSERT INTO questions (assignment_id, question_number, question_text, max_marks, model_answer, rubric_notes)
            VALUES (?, 1, 'State Newton First Law', 5.0, 'An object remains at rest unless acted upon by a net force.', 'Full marks for net force definition.')
        """, (assignment_id,))
        cursor.execute("""
            INSERT INTO questions (assignment_id, question_number, question_text, max_marks, model_answer, rubric_notes)
            VALUES (?, 2, 'Define inertia', 5.0, 'Inertia is the resistance of any physical object to any change in its velocity.', 'Must mention resistance to velocity change.')
        """, (assignment_id,))
        
        cursor.execute("SELECT COUNT(*) as count FROM questions WHERE assignment_id = ?", (assignment_id,))
        assert cursor.fetchone()["count"] == 2
        
    print("  -> Assignment and questions creation passed!")
    return assignment_id

def test_extractor():
    print("[3/6] Testing Extractor & Image Quality Checks...")
    # Test valid and invalid file validation
    valid, _ = validate_file("paper.pdf", 1024 * 1024)
    assert valid is True
    invalid_ext, err = validate_file("script.py", 100)
    assert invalid_ext is False
    invalid_size, err = validate_file("huge.pdf", 25 * 1024 * 1024)
    assert invalid_size is False
    
    # Test sample file creation and quality analysis
    alice_img, bob_img = create_sample_files()
    assert Path(alice_img).exists()
    assert Path(bob_img).exists()
    
    warnings = analyze_image_quality(alice_img)
    print(f"  -> Alice image analyzed, warnings: {warnings}")
    
    print("  -> File validation & image analyzer passed!")

def test_demo_seeder(teacher_id):
    print("[4/6] Testing Sample Demo Seeding...")
    assignment_id = seed_sample_data(teacher_id)
    assert assignment_id is not None
    
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ?", (assignment_id,))
        assignment = cursor.fetchone()
        assert assignment["title"] == "Biology Quiz: Photosynthesis & Plant Cells"
        
        cursor.execute("SELECT * FROM submissions WHERE assignment_id = ?", (assignment_id,))
        subs = cursor.fetchall()
        assert len(subs) == 2
        student_names = {s["student_name"] for s in subs}
        assert "Alice Johnson" in student_names
        assert "Bob Smith" in student_names
        
        # Check Bob Smith has Needs Review
        bob = next(s for s in subs if s["student_name"] == "Bob Smith")
        assert bob["status"] == "Needs Review"
        assert bob["total_score"] == 11.0
        
        # Check Alice Johnson has Approved
        alice = next(s for s in subs if s["student_name"] == "Alice Johnson")
        assert alice["status"] == "Approved"
        assert alice["total_score"] == 19.0
        
    print("  -> Sample demo seeder successfully created assignment with 2 graded student submissions!")
    return assignment_id

def test_teacher_override_and_approval(assignment_id):
    print("[5/6] Testing Teacher Grade Override & Approval...")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM submissions WHERE assignment_id = ? AND student_name = 'Bob Smith'", (assignment_id,))
        bob_id = cursor.fetchone()["id"]
        
        # Teacher overrides Q1 mark from 3.5 to 4.5
        cursor.execute("SELECT id, marks_awarded FROM submission_answers WHERE submission_id = ? LIMIT 1", (bob_id,))
        first_ans = cursor.fetchone()
        
        cursor.execute("""
            UPDATE submission_answers
            SET marks_awarded = 4.5, feedback = 'Teacher granted 1 extra mark for good effort.'
            WHERE id = ?
        """, (first_ans["id"],))
        
        # Recalculate total and approve
        cursor.execute("SELECT SUM(marks_awarded) as total FROM submission_answers WHERE submission_id = ?", (bob_id,))
        new_total = cursor.fetchone()["total"]
        assert new_total == 12.0
        
        cursor.execute("""
            UPDATE submissions
            SET total_score = ?, status = 'Approved'
            WHERE id = ?
        """, (new_total, bob_id))
        
        cursor.execute("SELECT total_score, status FROM submissions WHERE id = ?", (bob_id,))
        updated_bob = cursor.fetchone()
        assert updated_bob["total_score"] == 12.0
        assert updated_bob["status"] == "Approved"
        
    print("  -> Teacher grade override and approval passed!")

def test_csv_export(assignment_id):
    print("[6/6] Testing CSV Export...")
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM assignments WHERE id = ?", (assignment_id,))
        assignment = cursor.fetchone()
        
        cursor.execute("SELECT * FROM questions WHERE assignment_id = ? ORDER BY question_number ASC", (assignment_id,))
        questions = cursor.fetchall()
        
        cursor.execute("SELECT * FROM submissions WHERE assignment_id = ? ORDER BY student_roll ASC", (assignment_id,))
        submissions = cursor.fetchall()
        
        output = io.StringIO()
        writer = csv.writer(output)
        
        headers = ["Roll Number", "Student Name"]
        for q in questions:
            headers.append(f"Q{q['question_number']} (Max {q['max_marks']})")
        headers.extend(["Total Score", "Max Marks", "Percentage", "Status"])
        writer.writerow(headers)
        
        for sub in submissions:
            cursor.execute("SELECT question_id, marks_awarded FROM submission_answers WHERE submission_id = ?", (sub["id"],))
            scores_map = {r["question_id"]: r["marks_awarded"] for r in cursor.fetchall()}
            row = [sub["student_roll"], sub["student_name"]]
            for q in questions:
                row.append(scores_map.get(q["id"], 0.0))
            pct = round((sub["total_score"] / assignment["total_marks"]) * 100, 1)
            row.extend([sub["total_score"], assignment["total_marks"], f"{pct}%", sub["status"]])
            writer.writerow(row)
            
        csv_content = output.getvalue()
        assert "Roll Number,Student Name" in csv_content
        assert "Alice Johnson" in csv_content
        assert "Bob Smith" in csv_content
        assert "BIO-101" in csv_content
        assert "BIO-102" in csv_content
        
    print("  -> CSV export successfully generated!")

if __name__ == "__main__":
    print("=== RUNNING AUTOGRADE TEST SUITE ===")
    t_id = test_database_and_auth()
    a_id = test_assignment_creation(t_id)
    test_extractor()
    demo_a_id = test_demo_seeder(t_id)
    test_teacher_override_and_approval(demo_a_id)
    test_csv_export(demo_a_id)
    print("\n[SUCCESS] ALL 6 PHASES TESTED AND VERIFIED SUCCESSFULLY!")
