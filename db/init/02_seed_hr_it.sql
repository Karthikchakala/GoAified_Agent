-- =============================================================================
-- 02_seed_hr_it.sql
-- Seeds 12 realistic employees (including E102), leave balances, IT assets,
-- and 2 initial helpdesk tickets. Idempotent via ON CONFLICT DO NOTHING.
-- =============================================================================

INSERT INTO hr_it.employees (
    employee_id, full_name, department, role_title, manager_id, location,
    work_mode, work_email, hire_date, status, compensation_band, gov_id_last4
) VALUES
    ('E100', 'Ananya Deshmukh',  'Engineering', 'VP of Engineering',            NULL,   'Bengaluru', 'Hybrid', 'ananya.deshmukh@deskline.io', '2020-03-16', 'Active',   'L8', '4102'),
    ('E101', 'Rohan Kulkarni',   'Engineering', 'Engineering Manager',          'E100', 'Bengaluru', 'Hybrid', 'rohan.kulkarni@deskline.io',  '2021-06-07', 'Active',   'L6', '7823'),
    ('E102', 'Priya Nair',       'Engineering', 'Senior Backend Engineer',      'E101', 'Bengaluru', 'Hybrid', 'priya.nair@deskline.io',      '2022-02-14', 'Active',   'L5', '3391'),
    ('E103', 'Vikram Mehta',     'Engineering', 'Staff Site Reliability Eng.',  'E100', 'Hyderabad', 'Remote', 'vikram.mehta@deskline.io',    '2021-11-01', 'Active',   'L6', '5540'),
    ('E104', 'Neha Sharma',      'HR',          'Head of People Operations',    NULL,   'Mumbai',    'Hybrid', 'neha.sharma@deskline.io',     '2020-09-21', 'Active',   'L7', '9012'),
    ('E105', 'Karthik Iyer',     'HR',          'HR Business Partner',          'E104', 'Bengaluru', 'Hybrid', 'karthik.iyer@deskline.io',    '2023-01-09', 'Active',   'L4', '6618'),
    ('E106', 'Meera Krishnan',   'Finance',     'Finance Controller',           NULL,   'Mumbai',    'Hybrid', 'meera.krishnan@deskline.io',  '2020-12-01', 'Active',   'L7', '2249'),
    ('E107', 'Arjun Rao',        'Finance',     'Senior Financial Analyst',     'E106', 'Pune',      'Hybrid', 'arjun.rao@deskline.io',       '2022-08-22', 'Active',   'L5', '8475'),
    ('E108', 'Siddharth Joshi',  'Operations',  'Director of IT & Workplace',   NULL,   'Bengaluru', 'Onsite', 'siddharth.joshi@deskline.io', '2021-02-15', 'Active',   'L7', '1186'),
    ('E109', 'Divya Menon',      'Operations',  'IT Support Specialist',        'E108', 'Bengaluru', 'Onsite', 'divya.menon@deskline.io',     '2023-05-15', 'Active',   'L3', '7034'),
    ('E110', 'Kabir Verma',      'Engineering', 'Frontend Engineer',            'E101', 'Gurugram',  'Remote', 'kabir.verma@deskline.io',     '2023-09-04', 'Active',   'L4', '4920'),
    ('E111', 'Tanvi Patel',      'Operations',  'Workplace Operations Lead',    'E108', 'Mumbai',    'Hybrid', 'tanvi.patel@deskline.io',     '2022-04-18', 'On Leave', 'L5', '3857')
ON CONFLICT (employee_id) DO NOTHING;

-- Leave balances for 2026
INSERT INTO hr_it.leave_balances (
    employee_id, leave_year,
    annual_total, annual_used,
    sick_total, sick_used,
    casual_total, casual_used,
    carry_forward
) VALUES
    ('E100', 2026, 22.0,  9.0, 12.0, 2.0, 6.0, 2.0, 4.0),
    ('E101', 2026, 22.0, 11.5, 12.0, 3.0, 6.0, 1.0, 3.0),
    ('E102', 2026, 22.0,  7.0, 12.0, 2.5, 6.0, 2.0, 3.0),
    ('E103', 2026, 22.0, 14.0, 12.0, 1.0, 6.0, 3.0, 2.0),
    ('E104', 2026, 22.0,  8.0, 12.0, 2.0, 6.0, 1.0, 5.0),
    ('E105', 2026, 22.0,  6.0, 12.0, 4.0, 6.0, 2.0, 1.0),
    ('E106', 2026, 22.0, 12.0, 12.0, 1.5, 6.0, 2.5, 2.5),
    ('E107', 2026, 22.0,  5.0, 12.0, 0.0, 6.0, 1.0, 0.0),
    ('E108', 2026, 22.0, 10.0, 12.0, 3.0, 6.0, 4.0, 4.0),
    ('E109', 2026, 22.0,  4.0, 12.0, 2.0, 6.0, 1.0, 0.0),
    ('E110', 2026, 22.0, 13.0, 12.0, 5.0, 6.0, 3.0, 1.5),
    ('E111', 2026, 22.0, 18.0, 12.0, 6.0, 6.0, 4.0, 3.0)
ON CONFLICT (employee_id, leave_year) DO NOTHING;

-- Assigned IT Assets
INSERT INTO hr_it.it_assets (
    asset_id, employee_id, asset_type, manufacturer, model, serial_number, assigned_date, warranty_expiry, condition
) VALUES
    ('AST-001', 'E100', 'Laptop',   'Apple',  'MacBook Pro 16" M3 Max',     'SN-MBP-2024-100', '2024-02-10', '2027-02-10', 'Good'),
    ('AST-002', 'E101', 'Laptop',   'Apple',  'MacBook Pro 14" M3 Pro',     'SN-MBP-2024-101', '2024-04-12', '2027-04-12', 'Good'),
    ('AST-003', 'E102', 'Laptop',   'Apple',  'MacBook Pro 14" M3 Pro',     'SN-MBP-2024-102', '2024-05-06', '2027-05-06', 'Good'),
    ('AST-004', 'E102', 'Monitor',  'Dell',   'UltraSharp U2723QE 27" 4K',  'SN-DEL-2024-202', '2024-05-06', '2027-05-06', 'Good'),
    ('AST-005', 'E102', 'Dock',     'CalDigit','TS4 Thunderbolt 4 Dock',    'SN-CLD-2024-302', '2024-05-06', '2026-05-06', 'Good'),
    ('AST-006', 'E103', 'Laptop',   'Lenovo', 'ThinkPad X1 Carbon Gen 11',  'SN-LEN-2023-103', '2023-09-18', '2026-09-18', 'Good'),
    ('AST-007', 'E103', 'Monitor',  'LG',     '27UN850-W 27" 4K IPS',       'SN-LGE-2023-203', '2023-09-18', '2026-09-18', 'Good'),
    ('AST-008', 'E104', 'Laptop',   'Apple',  'MacBook Air 15" M3',         'SN-MBA-2024-104', '2024-06-03', '2027-06-03', 'Good'),
    ('AST-009', 'E105', 'Laptop',   'Dell',   'Latitude 7440',              'SN-DEL-2023-105', '2023-02-01', '2026-02-01', 'Fair'),
    ('AST-010', 'E106', 'Laptop',   'Lenovo', 'ThinkPad T14s Gen 4',        'SN-LEN-2024-106', '2024-01-22', '2027-01-22', 'Good'),
    ('AST-011', 'E106', 'Monitor',  'Dell',   'P2723DE 27" QHD',            'SN-DEL-2024-206', '2024-01-22', '2027-01-22', 'Good'),
    ('AST-012', 'E107', 'Laptop',   'Dell',   'Latitude 7440',              'SN-DEL-2023-107', '2023-08-29', '2026-08-29', 'Good'),
    ('AST-013', 'E108', 'Laptop',   'Apple',  'MacBook Pro 14" M2 Pro',     'SN-MBP-2023-108', '2023-03-14', '2026-03-14', 'Good'),
    ('AST-014', 'E108', 'Headset',  'Jabra',  'Evolve2 65 Flex',            'SN-JAB-2024-408', '2024-07-08', '2026-07-08', 'Good'),
    ('AST-015', 'E109', 'Laptop',   'Lenovo', 'ThinkPad T14 Gen 4',         'SN-LEN-2023-109', '2023-05-22', '2026-05-22', 'Good'),
    ('AST-016', 'E110', 'Laptop',   'Apple',  'MacBook Pro 14" M3',         'SN-MBP-2023-110', '2023-10-02', '2026-10-02', 'Good'),
    ('AST-017', 'E110', 'Monitor',  'Dell',   'UltraSharp U2723QE 27" 4K',  'SN-DEL-2023-210', '2023-10-02', '2026-10-02', 'Good'),
    ('AST-018', 'E111', 'Laptop',   'Apple',  'MacBook Air 13" M2',         'SN-MBA-2022-111', '2022-05-02', '2025-05-02', 'Fair')
ON CONFLICT (asset_id) DO NOTHING;

-- Seed 2 initial realistic tickets only if table is empty (keeps ticket sequence clean at HD-1003+)
INSERT INTO hr_it.tickets (employee_id, category, priority, subject, description, status)
SELECT v.employee_id, v.category, v.priority, v.subject, v.description, v.status
FROM (VALUES
    ('E105', 'IT', 'Medium', 'Warranty refresh inquiry for Latitude 7440', 'My assigned laptop SN-DEL-2023-105 warranty expires soon. Requesting refresh eligibility review.', 'Open'),
    ('E107', 'HR', 'Low',    'Confirm carry-forward leave update',        'Please verify my 2026 leave portal shows the correct annual leave balance after year-end close.', 'In Progress')
) AS v(employee_id, category, priority, subject, description, status)
WHERE NOT EXISTS (SELECT 1 FROM hr_it.tickets);
