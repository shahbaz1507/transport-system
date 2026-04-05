import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def create_app():
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config["SECRET_KEY"] = os.environ.get("TMS_SECRET_KEY", "dev-change-me-in-production")
    base_dir = os.path.abspath(os.path.dirname(__file__))
    instance_path = os.path.join(os.path.dirname(base_dir), "instance")
    os.makedirs(instance_path, exist_ok=True)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL",
        "sqlite:///" + os.path.join(instance_path, "transport.db"),
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["COMPANY_NAME"] = os.environ.get("COMPANY_NAME", "Khan Group of Transports")
    app.config["COMPANY_SLOGAN"] = os.environ.get(
        "COMPANY_SLOGAN",
        "Reliable Staff Transport, On Time Every Time",
    )

    @app.context_processor
    def inject_company():
        return {
            "company_name": app.config["COMPANY_NAME"],
            "company_slogan": app.config["COMPANY_SLOGAN"],
        }

    db.init_app(app)

    from transport_app import models  # noqa: F401

    with app.app_context():
        db.create_all()
        models.migrate_sqlite_schema()
        models.ensure_default_admin()

    from transport_app import views

    app.register_blueprint(views.bp)

    return app
