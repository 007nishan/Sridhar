"""
Seed the full org structure from shobhb_org_structure .csv
Run once: venv\Scripts\python seed_org.py
"""
import csv
import sys
sys.path.insert(0, '.')

from app import create_app, db
from app.models import User

LEVEL_TO_ROLE = {
    6: 'skip_manager',
    5: 'skip_manager',
    4: 'manager',
    3: 'auditor',
    2: 'auditor',
}

app = create_app()

with app.app_context():
    with open('shobhb_org_structure .csv', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    created = 0
    updated = 0

    for row in rows:
        alias       = row['Login'].strip().lower()
        name        = row['Name'].strip()
        title       = row['Title'].strip()
        level_str   = row['JobLevel'].strip()   # 'L2', 'L3', etc.
        location    = row['Location'].strip()
        manager_raw = row['Manager'].strip().lower()
        email       = row['Email'].strip().lower()

        # Parse numeric level
        try:
            level = int(level_str.replace('L', ''))
        except ValueError:
            level = 3

        role = LEVEL_TO_ROLE.get(level, 'auditor')

        existing = User.query.filter_by(username=alias).first()
        if existing:
            # Update org fields; never downgrade role
            existing.display_name = name
            existing.job_level    = level
            existing.org_manager  = manager_raw if manager_raw else None
            existing.job_title    = title
            existing.location     = location
            if email and not existing.email:
                existing.email = email
            # Only upgrade role, never downgrade
            if role in ('skip_manager', 'manager') and existing.role == 'auditor':
                existing.role = role
            elif role == 'skip_manager' and existing.role == 'manager':
                existing.role = role
            updated += 1
        else:
            user = User(
                username=alias,
                display_name=name,
                role=role,
                job_level=level,
                org_manager=manager_raw if manager_raw else None,
                job_title=title,
                location=location,
                email=email,
            )
            db.session.add(user)
            created += 1

    db.session.commit()
    print(f'Done. Created: {created}, Updated: {updated}')

    # Verify
    from collections import Counter
    users = User.query.all()
    levels = Counter(u.job_level for u in users if u.job_level)
    roles  = Counter(u.role for u in users)
    print(f'Users by level: {dict(sorted(levels.items()))}')
    print(f'Users by role:  {dict(roles)}')

    # Show L5 and L6
    elevated = User.query.filter(User.job_level >= 5).order_by(User.job_level.desc()).all()
    print('\nL5/L6 users:')
    for u in elevated:
        print(f'  L{u.job_level} {u.username} ({u.display_name}) → manager: {u.org_manager}')
