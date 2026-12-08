"""Seed the fictional PostgreSQL TAG test database."""


def seed_demo(db):
    with db.cursor() as cur:
        cur.executemany('INSERT INTO mst_tag_locations (id, location_name) VALUES (%s,%s)',
                       [(1, 'Hyderabad'), (2, 'Pune'), (3, 'Bengaluru')])
        cur.executemany('INSERT INTO mst_tag_department (id, department_name) VALUES (%s,%s)',
                       [(1, 'Automation and Tool Development'), (2, 'Engineering'), (3, 'HR'), (4, 'Operations')])
        cur.executemany('INSERT INTO mst_tag_designation (id, designations, department) VALUES (%s,%s,%s)', [
            (1, 'AI Software Developer', 1), (2, 'Software Developer', 1), (3, 'Design Engineer', 2),
            (4, 'Recruiter', 3), (5, 'Operations Analyst', 4),
        ])
        cur.executemany(
            'INSERT INTO employee_data '
            '(employee_name, employee_number, designation, department, location, employee_status, date_of_joining, exit_date) '
            'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)', [
                ('Anika Sample', 'DEMO01', 1, 1, 1, 'Active', '2020-05-01', None),
                ('Dev Sample', 'DEMO02', 2, 1, 2, 'Working', '2020-05-01', None),
                ('Meera Sample', 'DEMO03', 3, 2, 1, 'Working', '2023-01-12', None),
                ('Arun Sample', 'DEMO04', 4, 3, 3, 'Active', '2024-01-09', None),
                ('Leela Sample', 'DEMO05', 5, 4, 2, 'Inactive', '2021-09-08', '2022-10-20'),
                ('Dev Example', 'DEMO06', 3, 2, 3, 'Active', '2025-06-16', None),
            ],
        )
        cur.executemany(
            'INSERT INTO tag_requisitions_data (id, department, location, designation_id, '
            'number_of_positions, approval_status) VALUES (%s,%s,%s,%s,%s,%s)', [
                (101, 1, 1, 1, 3, 'Pending'), (102, 2, 2, 3, 2, 'Approved'),
                (103, 3, 3, 4, 1, 'Pending'), (104, 4, 2, 5, 1, 'Rejected'),
            ],
        )
        cur.executemany(
            'INSERT INTO tag_candidate_data (candidate_id, name, department, location, designation_id, '
            'offer_status, actual_date_of_joining) VALUES (%s,%s,%s,%s,%s,%s,%s)', [
                ('C-DEMO01', 'Candidate Sample One', 1, 1, 1, 'Offered', None),
                ('C-DEMO02', 'Candidate Sample Two', 2, 2, 3, 'Joined', '2025-02-14'),
                ('C-DEMO03', 'Candidate Sample Three', 3, 3, 4, 'Backed Out', None),
                ('C-DEMO04', 'Candidate Sample Four', 1, 2, 2, 'Offered', None),
            ],
        )
