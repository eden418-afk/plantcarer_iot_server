from plantcarer import create_app
from plantcarer.db import SessionLocal
from plantcarer.services.seeding import seed_demo_data


def main():
    app = create_app()
    with app.app_context():
        session = SessionLocal()
        try:
            seed_demo_data(session, reset=True, device_count=8)
            print("Datos demo creados.")
        finally:
            session.close()


if __name__ == "__main__":
    main()
