import os
from pathlib import Path
from PIL import Image, ImageDraw
from app.config import UPLOAD_DIR
from app.database import get_db, generate_assignment_code
from app.auth import hash_password

def create_sample_files():
    """Generates sample files for Alice and Bob in the uploads folder."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    alice_file = UPLOAD_DIR / "sample_alice_johnson.png"
    bob_file = UPLOAD_DIR / "sample_bob_smith.png"
    
    # 1. Generate Alice's typed submission image
    if not alice_file.exists():
        img = Image.new("RGB", (800, 1050), color="#FDFDFD")
        draw = ImageDraw.Draw(img)
        
        draw.rectangle([(0, 0), (800, 70)], fill="#0D9488")
        draw.text((30, 25), "STUDENT SUBMISSION - Alice Johnson (Roll: BIO-101)", fill="#FFFFFF")
        
        y = 100
        lines = [
            ("Assignment: Biology Quiz - Photosynthesis & Plant Cells", True),
            ("Date: November 2026", False),
            ("", False),
            ("Question 1: What is photosynthesis and why is sunlight required?", True),
            ("Answer: Photosynthesis is the biochemical process where plants convert light energy", False),
            ("into chemical energy in the form of glucose, utilizing carbon dioxide and water while", False),
            ("releasing oxygen. Sunlight provides photons as the energy source that excites electrons", False),
            ("in chlorophyll, driving the light-dependent reactions.", False),
            ("", False),
            ("Question 2: Describe the structure and function of chloroplasts.", True),
            ("Answer: Chloroplasts possess a double membrane envelope enclosing a protein-rich fluid", False),
            ("known as stroma. Embedded within the stroma are thylakoids stacked into grana.", False),
            ("Function: They capture solar energy using chlorophyll and carry out photosynthesis to produce sugars.", False),
            ("", False),
            ("Question 3: How do stomata regulate gas exchange and transpiration?", True),
            ("Answer: Stomata are microscopic pores guarded by specialized guard cells.", False),
            ("When turgid, guard cells curve outward to open the stomata, facilitating CO2 intake", False),
            ("and O2 release. When flaccid, they close the pore, reducing transpiration during water stress.", False)
        ]
        
        for text, is_bold in lines:
            color = "#0F172A" if is_bold else "#334155"
            draw.text((40, y), text, fill=color)
            y += 30 if is_bold else 24
            
        img.save(alice_file, "PNG")

    # 2. Generate Bob's handwritten-style submission image
    if not bob_file.exists():
        img = Image.new("RGB", (800, 1050), color="#F8FAFC")
        draw = ImageDraw.Draw(img)
        
        draw.rectangle([(0, 0), (800, 70)], fill="#334155")
        draw.text((30, 25), "STUDENT SUBMISSION - Bob Smith (Roll: BIO-102)", fill="#FFFFFF")
        
        y = 100
        lines = [
            ("Assignment: Biology Quiz - Photosynthesis & Plant Cells", True),
            ("", False),
            ("Q1. What is photosynthesis and why is sunlight needed?", True),
            ("Answer: Photosynthesis is how plants make their food using sunlight.", False),
            ("Sunlight is needed because plants cannot make food at night in dark.", False),
            ("", False),
            ("Q2. Describe structure & function of chloroplasts.", True),
            ("Answer: Chloroplasts are green circular organelles inside plant cells.", False),
            ("They make the leaves green and make sugar for the plant.", False),
            ("", False),
            ("Q3. How do stomata regulate gas exchange and transpiration?", True),
            ("Answer: Stomata are little holes in the leaf surface.", False),
            ("They open to let air in and close when it is too hot outside so water does not dry up.", False)
        ]
        
        for text, is_bold in lines:
            color = "#1E293B" if is_bold else "#475569"
            draw.text((40, y), text, fill=color)
            y += 32 if is_bold else 26
            
        img.save(bob_file, "PNG")
        
    return str(alice_file), str(bob_file)

def seed_sample_data(teacher_id: int) -> int:
    """
    Seeds 1 sample assignment and 2 graded student papers.
    Also creates sample student accounts for Alice and Bob so they can be logged in directly.
    """
    alice_path, bob_path = create_sample_files()
    
    with get_db() as conn:
        cursor = conn.cursor()

        # 1. Ensure Sample Students Exist in users table
        student_pw = hash_password("student123")
        cursor.execute("SELECT id FROM users WHERE email = 'alice@school.edu'")
        row = cursor.fetchone()
        if not row:
            cursor.execute("""
                INSERT INTO users (name, email, password_hash, role)
                VALUES ('Alice Johnson', 'alice@school.edu', ?, 'student')
            """, (student_pw,))
            alice_user_id = cursor.lastrowid
        else:
            alice_user_id = row["id"]

        cursor.execute("SELECT id FROM users WHERE email = 'bob@school.edu'")
        row = cursor.fetchone()
        if not row:
            cursor.execute("""
                INSERT INTO users (name, email, password_hash, role)
                VALUES ('Bob Smith', 'bob@school.edu', ?, 'student')
            """, (student_pw,))
            bob_user_id = cursor.lastrowid
        else:
            bob_user_id = row["id"]
        
        # 2. Create Assignment with Join Code
        sample_code = "BIO101"
        cursor.execute("SELECT id FROM assignments WHERE code = ?", (sample_code,))
        if cursor.fetchone():
            sample_code = generate_assignment_code()

        cursor.execute("""
            INSERT INTO assignments (teacher_id, title, subject, total_marks, strictness, code, due_date, is_published)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            teacher_id,
            "Biology Quiz: Photosynthesis & Plant Cells",
            "Life Sciences",
            20.0,
            "balanced",
            sample_code,
            "2026-12-31T23:59",
            1
        ))
        assignment_id = cursor.lastrowid

        # 3. Enroll students
        cursor.execute("INSERT OR IGNORE INTO enrollments (student_id, assignment_id) VALUES (?, ?)", (alice_user_id, assignment_id))
        cursor.execute("INSERT OR IGNORE INTO enrollments (student_id, assignment_id) VALUES (?, ?)", (bob_user_id, assignment_id))
        
        # 4. Add Questions
        questions_data = [
            (
                1,
                "What is photosynthesis and why is sunlight required?",
                6.0,
                "Photosynthesis is the process by which green plants transform light energy into chemical energy (glucose) using carbon dioxide and water, releasing oxygen. Sunlight is required as the primary photon energy source to excite electrons in chlorophyll and drive the light-dependent reactions.",
                "Award 3 marks for defining conversion of CO2 and water into glucose/chemical energy. Award 3 marks for explaining the role of sunlight as the driving energy source for chlorophyll."
            ),
            (
                2,
                "Describe the structure and function of chloroplasts.",
                8.0,
                "Chloroplasts are double-membrane organelles containing stroma (fluid) and thylakoids arranged in stacks called grana. Function: Chloroplasts contain chlorophyll pigments that absorb sunlight and synthesize glucose through photosynthesis.",
                "Award 4 marks for structural features (double membrane, stroma, thylakoids/grana). Award 4 marks for primary function (photosynthesis, chlorophyll, glucose production)."
            ),
            (
                3,
                "How do stomata regulate gas exchange and transpiration?",
                6.0,
                "Stomata are microscopic pores on leaf surfaces regulated by guard cells. When guard cells take in water and become turgid, the pore opens, allowing CO2 entry and O2/water vapor release. When guard cells lose water, they become flaccid and close the pore to minimize transpiration.",
                "Award 3 marks for explaining the guard cell mechanism (turgidity opening/closing). Award 3 marks for describing gas exchange (CO2/O2) and transpiration control."
            )
        ]
        
        question_ids = []
        for q_num, q_text, max_m, model_ans, rubric in questions_data:
            cursor.execute("""
                INSERT INTO questions (assignment_id, question_number, question_text, max_marks, model_answer, rubric_notes)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (assignment_id, q_num, q_text, max_m, model_ans, rubric))
            question_ids.append((cursor.lastrowid, q_num, max_m))
            
        # 5. Create Submission 1: Alice Johnson (Score: 19.0 / 20.0 - Approved, Published)
        cursor.execute("""
            INSERT INTO submissions (
                assignment_id, student_id, student_name, student_roll, file_path, file_paths, file_type, original_filename,
                extracted_raw_text, status, ai_score, final_score, total_score, teacher_notes, is_published
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            assignment_id,
            alice_user_id,
            "Alice Johnson",
            "BIO-101",
            alice_path,
            f'["{alice_path}"]',
            "image/png",
            "sample_alice_johnson.png",
            "Question 1: Photosynthesis is the biochemical process where plants convert light energy into chemical energy in the form of glucose...\nQuestion 2: Chloroplasts possess a double membrane envelope enclosing stroma...\nQuestion 3: Stomata are microscopic pores guarded by specialized guard cells...",
            "Approved",
            19.0,
            19.0,
            19.0,
            "Excellent understanding of plant cell physiology and clear terminology.",
            1
        ))
        alice_sub_id = cursor.lastrowid
        
        # Answers for Alice
        alice_answers = [
            (
                question_ids[0][0],
                "Photosynthesis is the biochemical process where plants convert light energy into chemical energy in the form of glucose, utilizing carbon dioxide and water while releasing oxygen. Sunlight provides photons as the energy source that excites electrons in chlorophyll, driving the light-dependent reactions.",
                6.0, 6.0, "correct",
                "Complete explanation including energy conversion and electron excitation by sunlight photons.",
                "None",
                "Outstanding explanation with precise biochemical terms!",
                0.96, 0
            ),
            (
                question_ids[1][0],
                "Chloroplasts possess a double membrane envelope enclosing a protein-rich fluid known as stroma. Embedded within the stroma are thylakoids stacked into grana. Function: They capture solar energy using chlorophyll and carry out photosynthesis to produce sugars.",
                7.5, 8.0, "correct",
                "Mentions double membrane, stroma, thylakoids/grana, and chlorophyll-driven glucose synthesis.",
                "Could elaborate slightly more on light-independent Calvin cycle in stroma.",
                "Very strong grasp of organelle architecture.",
                0.94, 0
            ),
            (
                question_ids[2][0],
                "Stomata are microscopic pores guarded by specialized guard cells. When turgid, guard cells curve outward to open the stomata, facilitating CO2 intake and O2 release. When flaccid, they close the pore, reducing transpiration during water stress.",
                5.5, 6.0, "correct",
                "Accurately describes turgor mechanism and gas diffusion.",
                "None",
                "Clear description of guard cell dynamics.",
                0.92, 0
            )
        ]
        
        for q_id, s_ans, marks, max_m, stat, reason, miss, feed, conf, rev in alice_answers:
            cursor.execute("""
                INSERT INTO submission_answers (
                    submission_id, question_id, student_answer, marks_awarded, max_marks,
                    status, reasoning, missing_points, feedback, confidence, needs_review
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (alice_sub_id, q_id, s_ans, marks, max_m, stat, reason, miss, feed, conf, rev))
            
        # 6. Create Submission 2: Bob Smith (Score: 11.0 / 20.0 - Needs Review, Published)
        cursor.execute("""
            INSERT INTO submissions (
                assignment_id, student_id, student_name, student_roll, file_path, file_paths, file_type, original_filename,
                extracted_raw_text, status, ai_score, final_score, total_score, teacher_notes, is_published
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            assignment_id,
            bob_user_id,
            "Bob Smith",
            "BIO-102",
            bob_path,
            f'["{bob_path}"]',
            "image/png",
            "sample_bob_smith.png",
            "Q1. Photosynthesis is how plants make their food using sunlight...\nQ2. Chloroplasts are green circular organelles...\nQ3. Stomata are little holes in the leaf surface...",
            "Needs Review",
            11.0,
            11.0,
            11.0,
            "Handwritten answers are partially informal; requires teacher review for partial credit.",
            1
        ))
        bob_sub_id = cursor.lastrowid
        
        # Answers for Bob
        bob_answers = [
            (
                question_ids[0][0],
                "Photosynthesis is how plants make their food using sunlight. Sunlight is needed because plants cannot make food at night in dark.",
                3.5, 6.0, "partial",
                "Recognizes that sunlight drives food production, but lacks chemical reactants (CO2, water) and products (glucose, oxygen).",
                "Conversion of CO2 and water into glucose and oxygen; role of photons in chlorophyll.",
                "Good basic idea! Try mentioning carbon dioxide, water, and glucose next time.",
                0.78, 0
            ),
            (
                question_ids[1][0],
                "Chloroplasts are green circular organelles inside plant cells. They make the leaves green and make sugar for the plant.",
                4.0, 8.0, "partial",
                "Understands chloroplasts are responsible for green color and sugar production, but missed internal structures.",
                "Internal structures: stroma, thylakoids, and grana; double membrane envelope.",
                "Remember to describe parts inside the chloroplast like stroma and thylakoid discs.",
                0.64, 1
            ),
            (
                question_ids[2][0],
                "Stomata are little holes in the leaf surface. They open to let air in and close when it is too hot outside so water does not dry up.",
                3.5, 6.0, "partial",
                "Correctly identifies gas exchange and water conservation, but omits the guard cell turgidity mechanism.",
                "Guard cells and the turgor pressure opening/closing mechanism.",
                "Identify guard cells as the specialized cells that open and close the stomata pores.",
                0.66, 1
            )
        ]
        
        for q_id, s_ans, marks, max_m, stat, reason, miss, feed, conf, rev in bob_answers:
            cursor.execute("""
                INSERT INTO submission_answers (
                    submission_id, question_id, student_answer, marks_awarded, max_marks,
                    status, reasoning, missing_points, feedback, confidence, needs_review
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (bob_sub_id, q_id, s_ans, marks, max_m, stat, reason, miss, feed, conf, rev))
            
    return assignment_id
