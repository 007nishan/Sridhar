from app import create_app, db

app = create_app()

if __name__ == '__main__':
    with app.app_context():
        # Auto-apply any pending migrations on startup (safe, idempotent)
        try:
            from flask_migrate import upgrade as db_upgrade
            db_upgrade()
        except Exception as e:
            # Fallback: create tables if migrations fail (e.g. fresh install)
            db.create_all()
    app.run(debug=True, port=5000)
