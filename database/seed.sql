-- ClassFlow Academic Catalog: Batches, Instructors, and Courses across Semesters 1 to 8
INSERT OR IGNORE INTO batches (id, name, department, student_count) VALUES
(1, 'CSE-A', 'CSE', 64),
(2, 'CSE-B', 'CSE', 62),
(3, 'IT-A', 'IT', 60),
(4, 'ECE-A', 'ECE', 58);

INSERT OR IGNORE INTO instructors (id, full_name, email, department, designation) VALUES
(1, 'Prof. Sourav Roy', 'sourav.roy@classflow.edu', 'CSE', 'Associate Professor'),
(2, 'Dr. Moumita Das', 'moumita.das@classflow.edu', 'CSE', 'Professor'),
(3, 'Prof. Ritwik Paul', 'ritwik.paul@classflow.edu', 'ECE', 'Assistant Professor'),
(4, 'Dr. Ananya Sen', 'ananya.sen@classflow.edu', 'IT', 'Associate Professor'),
(5, 'Prof. Debashis Ghosh', 'debashis.ghosh@classflow.edu', 'Basic Science', 'Assistant Professor'),
(6, 'Dr. Subhajit Mitra', 'subhajit.mitra@classflow.edu', 'CSE', 'Associate Professor'),
(7, 'Prof. Riya Banerjee', 'riya.banerjee@classflow.edu', 'ECE', 'Assistant Professor'),
(8, 'Dr. Kaustav Mukherjee', 'kaustav.m@classflow.edu', 'IT', 'Professor'),
(9, 'Prof. Tanmoy Dutta', 'tanmoy.dutta@classflow.edu', 'CSE', 'Assistant Professor'),
(10, 'Dr. Arpita Bose', 'arpita.bose@classflow.edu', 'Humanities', 'Associate Professor');

INSERT OR IGNORE INTO courses (id, code, name, department, semester, credits) VALUES
-- 1st Semester
(1, 'BS-M101', 'Engineering Mathematics I', 'Basic Science', 1, 4),
(2, 'BS-PH101', 'Engineering Physics', 'Basic Science', 1, 4),
(3, 'ES-CS101', 'Programming for Problem Solving', 'CSE', 1, 3),
(4, 'HM-HU101', 'Technical English & Communication', 'Humanities', 1, 2),
-- 2nd Semester
(5, 'BS-M201', 'Engineering Mathematics II', 'Basic Science', 2, 4),
(6, 'BS-CH201', 'Engineering Chemistry', 'Basic Science', 2, 4),
(7, 'ES-EE201', 'Basic Electrical Engineering', 'ECE', 2, 3),
(8, 'CS-201', 'Data Structures Fundamentals', 'CSE', 2, 4),
-- 3rd Semester
(9, 'PCC-CS301', 'Data Structures & Algorithms', 'CSE', 3, 4),
(10, 'PCC-CS302', 'Computer Organization', 'CSE', 3, 4),
(11, 'PCC-EC301', 'Analog & Digital Electronics', 'ECE', 3, 4),
(12, 'BSC-301', 'Discrete Mathematics', 'Basic Science', 3, 3),
-- 4th Semester
(13, 'PCC-CS401', 'Design & Analysis of Algorithms', 'CSE', 4, 4),
(14, 'PCC-CS402', 'Formal Language & Automata', 'CSE', 4, 3),
(15, 'PCC-IT401', 'Object-Oriented Programming', 'IT', 4, 4),
(16, 'PCC-EC401', 'Signals & Systems', 'ECE', 4, 4),
-- 5th Semester
(17, 'PCC-CS501', 'Operating Systems', 'CSE', 5, 4),
(18, 'PCC-CS502', 'Database Management Systems', 'CSE', 5, 4),
(19, 'PCC-IT501', 'Web Technologies & Cloud', 'IT', 5, 4),
(20, 'PCC-EC501', 'Digital Signal Processing', 'ECE', 5, 4),
-- 6th Semester
(21, 'PCC-CS601', 'Compiler Design', 'CSE', 6, 4),
(22, 'PCC-CS602', 'Computer Networks', 'CSE', 6, 4),
(23, 'PEC-IT601', 'Machine Learning Foundations', 'IT', 6, 3),
(24, 'PCC-EC601', 'Control Systems', 'ECE', 6, 4),
-- 7th Semester
(25, 'PEC-CS701', 'Distributed Systems', 'CSE', 7, 3),
(26, 'PEC-CS702', 'Information & Cyber Security', 'CSE', 7, 3),
(27, 'PEC-IT701', 'Big Data Analytics', 'IT', 7, 3),
(28, 'PEC-EC701', 'VLSI & Embedded Systems', 'ECE', 7, 3),
-- 8th Semester
(29, 'PEC-CS801', 'Cloud Native Architecture', 'CSE', 8, 3),
(30, 'OEC-CS802', 'AI Ethics & Governance', 'Humanities', 8, 3),
(31, 'PROJ-801', 'Capstone Project Seminar', 'CSE', 8, 6),
(32, 'PEC-EC801', 'Wireless & 5G Networks', 'ECE', 8, 3);
