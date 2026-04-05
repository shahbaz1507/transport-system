from datetime import datetime

from sqlalchemy import text
from werkzeug.security import generate_password_hash, check_password_hash

from transport_app import db


class AdminUser(db.Model):
    __tablename__ = "admin_users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Driver(db.Model):
    __tablename__ = "drivers"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(40))
    email = db.Column(db.String(120))
    license_number = db.Column(db.String(80))
    cnic = db.Column(db.String(20))
    address = db.Column(db.Text)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    vehicles = db.relationship("Vehicle", back_populates="driver")


class CompanyRoute(db.Model):
    __tablename__ = "company_routes"

    id = db.Column(db.Integer, primary_key=True)
    company_name = db.Column(db.String(160), nullable=False)
    route_details = db.Column(db.Text)
    monthly_contract_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    vehicles = db.relationship("Vehicle", back_populates="route")


class Vehicle(db.Model):
    __tablename__ = "vehicles"

    id = db.Column(db.Integer, primary_key=True)
    registration_number = db.Column(db.String(40), unique=True, nullable=False)
    make_model = db.Column(db.String(120))
    color = db.Column(db.String(40))
    year = db.Column(db.Integer)
    driver_id = db.Column(db.Integer, db.ForeignKey("drivers.id"))
    route_id = db.Column(db.Integer, db.ForeignKey("company_routes.id"))
    status = db.Column(db.String(20), default="active")  # active, inactive
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    driver = db.relationship("Driver", back_populates="vehicles")
    route = db.relationship("CompanyRoute", back_populates="vehicles")
    fuel_logs = db.relationship("FuelLog", back_populates="vehicle", cascade="all, delete-orphan")
    maintenance_logs = db.relationship(
        "MaintenanceLog", back_populates="vehicle", cascade="all, delete-orphan"
    )


class FuelLog(db.Model):
    __tablename__ = "fuel_logs"

    id = db.Column(db.Integer, primary_key=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id"), nullable=False)
    log_date = db.Column(db.Date, nullable=False)
    liters = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    cost = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    odometer = db.Column(db.Integer)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    vehicle = db.relationship("Vehicle", back_populates="fuel_logs")


class MaintenanceLog(db.Model):
    __tablename__ = "maintenance_logs"

    id = db.Column(db.Integer, primary_key=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id"), nullable=False)
    log_date = db.Column(db.Date, nullable=False)
    cost = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    description = db.Column(db.Text)
    vendor = db.Column(db.String(160))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    vehicle = db.relationship("Vehicle", back_populates="maintenance_logs")


class FinanceEntry(db.Model):
    """Optional manual income/expense lines beyond route contracts and logs."""

    __tablename__ = "finance_entries"

    id = db.Column(db.Integer, primary_key=True)
    entry_date = db.Column(db.Date, nullable=False)
    entry_type = db.Column(db.String(20), nullable=False)  # income, expense
    amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    description = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


def migrate_sqlite_schema() -> None:
    """Add new columns on existing SQLite databases without dropping tables or data."""
    if db.engine.dialect.name != "sqlite":
        return
    with db.engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(drivers)")).fetchall()
        if rows and not any(r[1] == "cnic" for r in rows):
            conn.execute(text("ALTER TABLE drivers ADD COLUMN cnic VARCHAR(20)"))
        rows = conn.execute(text("PRAGMA table_info(vehicles)")).fetchall()
        if rows and not any(r[1] == "color" for r in rows):
            conn.execute(text("ALTER TABLE vehicles ADD COLUMN color VARCHAR(40)"))


def ensure_default_admin():
    if AdminUser.query.filter_by(username="admin").first():
        return
    u = AdminUser(username="admin")
    u.set_password("admin123")
    db.session.add(u)
    db.session.commit()
