from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from functools import wraps

import os
from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from sqlalchemy import func

from transport_app import db
from transport_app.models import (
    AdminUser,
    CompanyRoute,
    Driver,
    FinanceEntry,
    FuelLog,
    MaintenanceLog,
    Vehicle,
)

bp = Blueprint("main", __name__)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("main.login"))
        return view(*args, **kwargs)

    return wrapped


def _money(v):
    if v is None:
        return Decimal("0")
    return Decimal(str(v))


def _month_bounds(year: int, month: int):
    last = monthrange(year, month)[1]
    start = date(year, month, 1)
    end = date(year, month, last)
    return start, end


def monthly_route_revenue(year: int, month: int) -> Decimal:
    """Sum of each vehicle's assigned route monthly contract for the month."""
    total = Decimal("0")
    for v in Vehicle.query.filter(Vehicle.route_id.isnot(None)).all():
        if v.route:
            total += _money(v.route.monthly_contract_amount)
    return total


def monthly_fuel_cost(year: int, month: int) -> Decimal:
    start, end = _month_bounds(year, month)
    q = (
        db.session.query(func.coalesce(func.sum(FuelLog.cost), 0))
        .filter(FuelLog.log_date >= start, FuelLog.log_date <= end)
        .scalar()
    )
    return _money(q)


def monthly_maintenance_cost(year: int, month: int) -> Decimal:
    start, end = _month_bounds(year, month)
    q = (
        db.session.query(func.coalesce(func.sum(MaintenanceLog.cost), 0))
        .filter(MaintenanceLog.log_date >= start, MaintenanceLog.log_date <= end)
        .scalar()
    )
    return _money(q)


def monthly_finance_income(year: int, month: int) -> Decimal:
    start, end = _month_bounds(year, month)
    q = (
        db.session.query(func.coalesce(func.sum(FinanceEntry.amount), 0))
        .filter(
            FinanceEntry.entry_type == "income",
            FinanceEntry.entry_date >= start,
            FinanceEntry.entry_date <= end,
        )
        .scalar()
    )
    return _money(q)


def monthly_finance_expense(year: int, month: int) -> Decimal:
    start, end = _month_bounds(year, month)
    q = (
        db.session.query(func.coalesce(func.sum(FinanceEntry.amount), 0))
        .filter(
            FinanceEntry.entry_type == "expense",
            FinanceEntry.entry_date >= start,
            FinanceEntry.entry_date <= end,
        )
        .scalar()
    )
    return _money(q)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin_id"):
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = AdminUser.query.filter_by(username=username).first()
        if user and user.check_password(password):
            session["admin_id"] = user.id
            session["admin_username"] = user.username
            return redirect(url_for("main.dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.login"))


@bp.route("/backup")
@login_required
def backup_database():
    base_dir = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
    db_path = os.path.join(base_dir, "instance", "transport.db")
    if not os.path.exists(db_path):
        flash("Database file not found.", "error")
        return redirect(url_for("main.dashboard"))
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    download_name = f"transport_{timestamp}.db"
    return send_file(
        db_path,
        as_attachment=True,
        download_name=download_name,
        mimetype="application/x-sqlite3",
    )


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def admin_settings():
    user = AdminUser.query.get_or_404(session["admin_id"])
    if request.method == "POST":
        current_pw = request.form.get("current_password") or ""
        if not user.check_password(current_pw):
            flash("Current password is incorrect.", "error")
            return render_template("admin_settings.html", user=user)

        new_username = (request.form.get("new_username") or "").strip()
        new_password = request.form.get("new_password") or ""
        new_password_confirm = request.form.get("new_password_confirm") or ""

        username_changed = bool(new_username and new_username != user.username)
        password_changed = bool(new_password)

        if not username_changed and not password_changed:
            flash(
                "Enter a new username and/or new password to save changes.",
                "error",
            )
            return render_template("admin_settings.html", user=user)

        if username_changed:
            taken = AdminUser.query.filter(
                AdminUser.username == new_username,
                AdminUser.id != user.id,
            ).first()
            if taken:
                flash("That username is already in use.", "error")
                return render_template("admin_settings.html", user=user)

        if password_changed:
            if len(new_password) < 8:
                flash("New password must be at least 8 characters.", "error")
                return render_template("admin_settings.html", user=user)
            if new_password != new_password_confirm:
                flash("New passwords do not match.", "error")
                return render_template("admin_settings.html", user=user)

        if username_changed:
            user.username = new_username
            session["admin_username"] = new_username
        if password_changed:
            user.set_password(new_password)

        try:
            db.session.commit()
            flash("Account settings saved.", "success")
        except Exception:
            db.session.rollback()
            flash("Could not save. The username may already exist.", "error")
        return redirect(url_for("main.admin_settings"))

    return render_template("admin_settings.html", user=user)


@bp.route("/")
@login_required
def dashboard():
    today = date.today()
    y = int(request.args.get("year", today.year))
    m = int(request.args.get("month", today.month))
    if m < 1 or m > 12:
        m = today.month
    revenue = monthly_route_revenue(y, m) + monthly_finance_income(y, m)
    fuel = monthly_fuel_cost(y, m)
    maint = monthly_maintenance_cost(y, m)
    fin_exp = monthly_finance_expense(y, m)
    expenses = fuel + maint + fin_exp
    profit = revenue - expenses
    return render_template(
        "dashboard.html",
        year=y,
        month=m,
        total_vehicles=Vehicle.query.count(),
        total_drivers=Driver.query.count(),
        revenue=revenue,
        expenses=expenses,
        profit=profit,
        fuel_total=fuel,
        maint_total=maint,
        finance_income=monthly_finance_income(y, m),
        finance_expense=fin_exp,
    )


# --- Vehicles ---


@bp.route("/vehicles")
@login_required
def vehicles_list():
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    return render_template("vehicles_list.html", vehicles=vehicles)


@bp.route("/vehicles/new", methods=["GET", "POST"])
@login_required
def vehicle_new():
    drivers = Driver.query.order_by(Driver.full_name).all()
    routes = CompanyRoute.query.order_by(CompanyRoute.company_name).all()
    if request.method == "POST":
        v = Vehicle(
            registration_number=(request.form.get("registration_number") or "").strip(),
            make_model=(request.form.get("make_model") or "").strip() or None,
            color=(request.form.get("color") or "").strip() or None,
            year=int(request.form["year"]) if request.form.get("year") else None,
            driver_id=int(request.form["driver_id"]) if request.form.get("driver_id") else None,
            route_id=int(request.form["route_id"]) if request.form.get("route_id") else None,
            status=request.form.get("status") or "active",
            notes=request.form.get("notes") or None,
        )
        if not v.registration_number:
            flash("Registration number is required.", "error")
            return render_template("vehicle_form.html", vehicle=None, drivers=drivers, routes=routes)
        db.session.add(v)
        try:
            db.session.commit()
            flash("Vehicle saved.", "success")
            return redirect(url_for("main.vehicles_list"))
        except Exception:
            db.session.rollback()
            flash("Could not save (duplicate registration?).", "error")
    return render_template("vehicle_form.html", vehicle=None, drivers=drivers, routes=routes)


@bp.route("/vehicles/<int:vid>/edit", methods=["GET", "POST"])
@login_required
def vehicle_edit(vid):
    v = Vehicle.query.get_or_404(vid)
    drivers = Driver.query.order_by(Driver.full_name).all()
    routes = CompanyRoute.query.order_by(CompanyRoute.company_name).all()
    if request.method == "POST":
        v.registration_number = (request.form.get("registration_number") or "").strip()
        v.make_model = (request.form.get("make_model") or "").strip() or None
        v.color = (request.form.get("color") or "").strip() or None
        v.year = int(request.form["year"]) if request.form.get("year") else None
        v.driver_id = int(request.form["driver_id"]) if request.form.get("driver_id") else None
        v.route_id = int(request.form["route_id"]) if request.form.get("route_id") else None
        v.status = request.form.get("status") or "active"
        v.notes = request.form.get("notes") or None
        if not v.registration_number:
            flash("Registration number is required.", "error")
            return render_template("vehicle_form.html", vehicle=v, drivers=drivers, routes=routes)
        try:
            db.session.commit()
            flash("Vehicle updated.", "success")
            return redirect(url_for("main.vehicles_list"))
        except Exception:
            db.session.rollback()
            flash("Could not update.", "error")
    return render_template("vehicle_form.html", vehicle=v, drivers=drivers, routes=routes)


@bp.route("/vehicles/<int:vid>/delete", methods=["POST"])
@login_required
def vehicle_delete(vid):
    v = Vehicle.query.get_or_404(vid)
    db.session.delete(v)
    db.session.commit()
    flash("Vehicle removed.", "success")
    return redirect(url_for("main.vehicles_list"))


# --- Drivers ---


@bp.route("/drivers")
@login_required
def drivers_list():
    drivers = Driver.query.order_by(Driver.full_name).all()
    return render_template("drivers_list.html", drivers=drivers)


@bp.route("/drivers/new", methods=["GET", "POST"])
@login_required
def driver_new():
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    if request.method == "POST":
        d = Driver(
            full_name=(request.form.get("full_name") or "").strip(),
            phone=(request.form.get("phone") or "").strip() or None,
            email=(request.form.get("email") or "").strip() or None,
            license_number=(request.form.get("license_number") or "").strip() or None,
            cnic=(request.form.get("cnic") or "").strip() or None,
            address=(request.form.get("address") or "").strip() or None,
            notes=(request.form.get("notes") or "").strip() or None,
        )
        if not d.full_name:
            flash("Name is required.", "error")
            return render_template("driver_form.html", driver=None, vehicles=vehicles)
        db.session.add(d)
        db.session.flush()
        vid = request.form.get("assign_vehicle_id")
        if vid:
            veh = Vehicle.query.get(int(vid))
            if veh:
                veh.driver_id = d.id
        db.session.commit()
        flash("Driver saved.", "success")
        return redirect(url_for("main.drivers_list"))
    return render_template("driver_form.html", driver=None, vehicles=vehicles)


@bp.route("/drivers/<int:did>/edit", methods=["GET", "POST"])
@login_required
def driver_edit(did):
    d = Driver.query.get_or_404(did)
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    if request.method == "POST":
        d.full_name = (request.form.get("full_name") or "").strip()
        d.phone = (request.form.get("phone") or "").strip() or None
        d.email = (request.form.get("email") or "").strip() or None
        d.license_number = (request.form.get("license_number") or "").strip() or None
        d.cnic = (request.form.get("cnic") or "").strip() or None
        d.address = (request.form.get("address") or "").strip() or None
        d.notes = (request.form.get("notes") or "").strip() or None
        if not d.full_name:
            flash("Name is required.", "error")
            return render_template("driver_form.html", driver=d, vehicles=vehicles)
        vid = request.form.get("assign_vehicle_id")
        for v in Vehicle.query.filter_by(driver_id=d.id).all():
            if not vid or str(v.id) != vid:
                v.driver_id = None
        if vid:
            veh = Vehicle.query.get(int(vid))
            if veh:
                veh.driver_id = d.id
        db.session.commit()
        flash("Driver updated.", "success")
        return redirect(url_for("main.drivers_list"))
    return render_template("driver_form.html", driver=d, vehicles=vehicles)


@bp.route("/drivers/<int:did>/delete", methods=["POST"])
@login_required
def driver_delete(did):
    d = Driver.query.get_or_404(did)
    for v in Vehicle.query.filter_by(driver_id=d.id):
        v.driver_id = None
    db.session.delete(d)
    db.session.commit()
    flash("Driver removed.", "success")
    return redirect(url_for("main.drivers_list"))


# --- Company / Routes ---


@bp.route("/company-routes")
@login_required
def company_routes_list():
    rows = CompanyRoute.query.order_by(CompanyRoute.company_name).all()
    return render_template("company_routes_list.html", routes=rows)


@bp.route("/company-routes/new", methods=["GET", "POST"])
@login_required
def company_route_new():
    if request.method == "POST":
        r = CompanyRoute(
            company_name=(request.form.get("company_name") or "").strip(),
            route_details=(request.form.get("route_details") or "").strip() or None,
            monthly_contract_amount=_money(request.form.get("monthly_contract_amount") or 0),
        )
        if not r.company_name:
            flash("Company name is required.", "error")
            return render_template("company_route_form.html", route=None)
        db.session.add(r)
        db.session.commit()
        flash("Route / company saved.", "success")
        return redirect(url_for("main.company_routes_list"))
    return render_template("company_route_form.html", route=None)


@bp.route("/company-routes/<int:rid>/edit", methods=["GET", "POST"])
@login_required
def company_route_edit(rid):
    r = CompanyRoute.query.get_or_404(rid)
    if request.method == "POST":
        r.company_name = (request.form.get("company_name") or "").strip()
        r.route_details = (request.form.get("route_details") or "").strip() or None
        r.monthly_contract_amount = _money(request.form.get("monthly_contract_amount") or 0)
        if not r.company_name:
            flash("Company name is required.", "error")
            return render_template("company_route_form.html", route=r)
        db.session.commit()
        flash("Updated.", "success")
        return redirect(url_for("main.company_routes_list"))
    return render_template("company_route_form.html", route=r)


@bp.route("/company-routes/<int:rid>/delete", methods=["POST"])
@login_required
def company_route_delete(rid):
    r = CompanyRoute.query.get_or_404(rid)
    for v in Vehicle.query.filter_by(route_id=r.id):
        v.route_id = None
    db.session.delete(r)
    db.session.commit()
    flash("Removed.", "success")
    return redirect(url_for("main.company_routes_list"))


# --- Fuel ---


@bp.route("/fuel")
@login_required
def fuel_list():
    logs = (
        FuelLog.query.join(Vehicle)
        .order_by(FuelLog.log_date.desc(), FuelLog.id.desc())
        .limit(200)
        .all()
    )
    return render_template("fuel_list.html", logs=logs)


@bp.route("/fuel/new", methods=["GET", "POST"])
@login_required
def fuel_new():
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    if request.method == "POST":
        log = FuelLog(
            vehicle_id=int(request.form["vehicle_id"]),
            log_date=datetime.strptime(request.form["log_date"], "%Y-%m-%d").date(),
            liters=_money(request.form.get("liters") or 0),
            cost=_money(request.form.get("cost") or 0),
            odometer=int(request.form["odometer"]) if request.form.get("odometer") else None,
            notes=request.form.get("notes") or None,
        )
        db.session.add(log)
        db.session.commit()
        flash("Fuel entry recorded.", "success")
        return redirect(url_for("main.fuel_list"))
    today = date.today()
    return render_template(
        "fuel_form.html",
        log=None,
        vehicles=vehicles,
        default_date=today.strftime("%Y-%m-%d"),
    )


@bp.route("/fuel/<int:fid>/edit", methods=["GET", "POST"])
@login_required
def fuel_edit(fid):
    log = FuelLog.query.get_or_404(fid)
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    if request.method == "POST":
        log.vehicle_id = int(request.form["vehicle_id"])
        log.log_date = datetime.strptime(request.form["log_date"], "%Y-%m-%d").date()
        log.liters = _money(request.form.get("liters") or 0)
        log.cost = _money(request.form.get("cost") or 0)
        log.odometer = int(request.form["odometer"]) if request.form.get("odometer") else None
        log.notes = request.form.get("notes") or None
        db.session.commit()
        flash("Fuel entry updated.", "success")
        return redirect(url_for("main.fuel_list"))
    return render_template("fuel_form.html", log=log, vehicles=vehicles)


@bp.route("/fuel/<int:fid>/delete", methods=["POST"])
@login_required
def fuel_delete(fid):
    log = FuelLog.query.get_or_404(fid)
    db.session.delete(log)
    db.session.commit()
    flash("Deleted.", "success")
    return redirect(url_for("main.fuel_list"))


@bp.route("/fuel/monthly")
@login_required
def fuel_monthly():
    today = date.today()
    y = int(request.args.get("year", today.year))
    m = int(request.args.get("month", today.month))
    start, end = _month_bounds(y, m)
    rows = (
        db.session.query(
            Vehicle.registration_number,
            func.coalesce(func.sum(FuelLog.cost), 0).label("total_cost"),
            func.coalesce(func.sum(FuelLog.liters), 0).label("total_liters"),
        )
        .join(FuelLog, FuelLog.vehicle_id == Vehicle.id)
        .filter(FuelLog.log_date >= start, FuelLog.log_date <= end)
        .group_by(Vehicle.id)
        .order_by(Vehicle.registration_number)
        .all()
    )
    month_total = sum(_money(r.total_cost) for r in rows)
    return render_template(
        "fuel_monthly.html",
        year=y,
        month=m,
        rows=rows,
        month_total=month_total,
    )


# --- Maintenance ---


@bp.route("/maintenance")
@login_required
def maintenance_list():
    logs = (
        MaintenanceLog.query.join(Vehicle)
        .order_by(MaintenanceLog.log_date.desc(), MaintenanceLog.id.desc())
        .limit(200)
        .all()
    )
    return render_template("maintenance_list.html", logs=logs)


@bp.route("/maintenance/new", methods=["GET", "POST"])
@login_required
def maintenance_new():
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    if request.method == "POST":
        log = MaintenanceLog(
            vehicle_id=int(request.form["vehicle_id"]),
            log_date=datetime.strptime(request.form["log_date"], "%Y-%m-%d").date(),
            cost=_money(request.form.get("cost") or 0),
            description=request.form.get("description") or None,
            vendor=(request.form.get("vendor") or "").strip() or None,
        )
        db.session.add(log)
        db.session.commit()
        flash("Maintenance recorded.", "success")
        return redirect(url_for("main.maintenance_list"))
    today = date.today()
    return render_template(
        "maintenance_form.html",
        log=None,
        vehicles=vehicles,
        default_date=today.strftime("%Y-%m-%d"),
    )


@bp.route("/maintenance/<int:mid>/edit", methods=["GET", "POST"])
@login_required
def maintenance_edit(mid):
    log = MaintenanceLog.query.get_or_404(mid)
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    if request.method == "POST":
        log.vehicle_id = int(request.form["vehicle_id"])
        log.log_date = datetime.strptime(request.form["log_date"], "%Y-%m-%d").date()
        log.cost = _money(request.form.get("cost") or 0)
        log.description = request.form.get("description") or None
        log.vendor = (request.form.get("vendor") or "").strip() or None
        db.session.commit()
        flash("Updated.", "success")
        return redirect(url_for("main.maintenance_list"))
    return render_template("maintenance_form.html", log=log, vehicles=vehicles)


@bp.route("/maintenance/<int:mid>/delete", methods=["POST"])
@login_required
def maintenance_delete(mid):
    log = MaintenanceLog.query.get_or_404(mid)
    db.session.delete(log)
    db.session.commit()
    flash("Deleted.", "success")
    return redirect(url_for("main.maintenance_list"))


@bp.route("/maintenance/monthly")
@login_required
def maintenance_monthly():
    today = date.today()
    y = int(request.args.get("year", today.year))
    m = int(request.args.get("month", today.month))
    start, end = _month_bounds(y, m)
    rows = (
        db.session.query(
            Vehicle.registration_number,
            func.coalesce(func.sum(MaintenanceLog.cost), 0).label("total_cost"),
        )
        .join(MaintenanceLog, MaintenanceLog.vehicle_id == Vehicle.id)
        .filter(MaintenanceLog.log_date >= start, MaintenanceLog.log_date <= end)
        .group_by(Vehicle.id)
        .order_by(Vehicle.registration_number)
        .all()
    )
    month_total = sum(_money(r.total_cost) for r in rows)
    return render_template(
        "maintenance_monthly.html",
        year=y,
        month=m,
        rows=rows,
        month_total=month_total,
    )


# --- Finance ---


@bp.route("/finance")
@login_required
def finance_page():
    today = date.today()
    y = int(request.args.get("year", today.year))
    m = int(request.args.get("month", today.month))
    revenue = monthly_route_revenue(y, m) + monthly_finance_income(y, m)
    fuel = monthly_fuel_cost(y, m)
    maint = monthly_maintenance_cost(y, m)
    fin_exp = monthly_finance_expense(y, m)
    expenses = fuel + maint + fin_exp
    profit = revenue - expenses
    start, end = _month_bounds(y, m)
    entries = (
        FinanceEntry.query.filter(
            FinanceEntry.entry_date >= start,
            FinanceEntry.entry_date <= end,
        )
        .order_by(FinanceEntry.entry_date.desc(), FinanceEntry.id.desc())
        .all()
    )
    return render_template(
        "finance.html",
        year=y,
        month=m,
        revenue=revenue,
        route_revenue=monthly_route_revenue(y, m),
        finance_income=monthly_finance_income(y, m),
        fuel=fuel,
        maint=maint,
        finance_expense=fin_exp,
        expenses=expenses,
        profit=profit,
        entries=entries,
    )


@bp.route("/finance/entry", methods=["POST"])
@login_required
def finance_entry_add():
    today = date.today()
    y = int(request.form.get("year", today.year))
    m = int(request.form.get("month", today.month))
    e = FinanceEntry(
        entry_date=datetime.strptime(request.form["entry_date"], "%Y-%m-%d").date(),
        entry_type=request.form.get("entry_type") or "expense",
        amount=_money(request.form.get("amount") or 0),
        description=(request.form.get("description") or "").strip() or None,
    )
    db.session.add(e)
    db.session.commit()
    flash("Entry added.", "success")
    return redirect(url_for("main.finance_page", year=e.entry_date.year, month=e.entry_date.month))


@bp.route("/finance/entry/<int:eid>/delete", methods=["POST"])
@login_required
def finance_entry_delete(eid):
    e = FinanceEntry.query.get_or_404(eid)
    y, m = e.entry_date.year, e.entry_date.month
    db.session.delete(e)
    db.session.commit()
    return redirect(url_for("main.finance_page", year=y, month=m))


# --- Reports ---


@bp.route("/reports/monthly")
@login_required
def reports_monthly():
    today = date.today()
    y = int(request.args.get("year", today.year))
    m = int(request.args.get("month", today.month))
    revenue = monthly_route_revenue(y, m) + monthly_finance_income(y, m)
    fuel = monthly_fuel_cost(y, m)
    maint = monthly_maintenance_cost(y, m)
    fin_exp = monthly_finance_expense(y, m)
    expenses = fuel + maint + fin_exp
    profit = revenue - expenses
    return render_template(
        "reports_monthly.html",
        year=y,
        month=m,
        revenue=revenue,
        route_revenue=monthly_route_revenue(y, m),
        finance_income=monthly_finance_income(y, m),
        fuel=fuel,
        maint=maint,
        finance_expense=fin_exp,
        expenses=expenses,
        profit=profit,
    )


@bp.route("/reports/vehicles")
@login_required
def reports_vehicles():
    today = date.today()
    y = int(request.args.get("year", today.year))
    m = int(request.args.get("month", today.month))
    start, end = _month_bounds(y, m)
    vehicles = Vehicle.query.order_by(Vehicle.registration_number).all()
    analysis = []
    for v in vehicles:
        route_rev = _money(v.route.monthly_contract_amount) if v.route else Decimal("0")
        fq = (
            db.session.query(func.coalesce(func.sum(FuelLog.cost), 0))
            .filter(
                FuelLog.vehicle_id == v.id,
                FuelLog.log_date >= start,
                FuelLog.log_date <= end,
            )
            .scalar()
        )
        mq = (
            db.session.query(func.coalesce(func.sum(MaintenanceLog.cost), 0))
            .filter(
                MaintenanceLog.vehicle_id == v.id,
                MaintenanceLog.log_date >= start,
                MaintenanceLog.log_date <= end,
            )
            .scalar()
        )
        fuel_c = _money(fq)
        maint_c = _money(mq)
        analysis.append(
            {
                "vehicle": v,
                "revenue": route_rev,
                "fuel": fuel_c,
                "maintenance": maint_c,
                "profit": route_rev - fuel_c - maint_c,
            }
        )
    return render_template("reports_vehicles.html", year=y, month=m, analysis=analysis)
