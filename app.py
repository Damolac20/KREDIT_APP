from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    jsonify,
)
from config import Config
from extensions import db
from models import Student, Vendor, Agent, Admin, ExchangeRate, Transaction
from datetime import datetime, UTC
from sqlalchemy import func
from functools import wraps


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)

    with app.app_context():
        db.create_all()

        if ExchangeRate.query.first() is None:
            db.session.add(ExchangeRate(naira_per_kredit=100))
            db.session.commit()

        if Admin.query.first() is None:
            admin = Admin(username="admin")
            admin.set_password("admin1234")
            db.session.add(admin)
            db.session.commit()

    # ---------------- ROLE PROTECTION DECORATOR ----------------

    def role_required(role):
        def decorator(f):
            @wraps(f)
            def wrapped(*args, **kwargs):

                if session.get("role") != role:
                    flash("Access denied.", "danger")
                    return redirect(url_for("home"))

                return f(*args, **kwargs)

            return wrapped

        return decorator

    # ---------------- LOGIN ----------------
    @app.route("/login/<role>")
    def login(role):
        flash(
            "This login method has been disabled. Please use the proper login page.",
            "warning",
        )
        return redirect(url_for("home"))

    @app.route("/logout")
    def logout():
        session.clear()
        flash("Logged out.", "info")
        return redirect(url_for("home"))

    # ---------------- HOME ----------------

    @app.get("/")
    def home():
        return render_template("home.html")

    # ---------- STUDENT: Balance ----------

    @app.route("/student/balance", methods=["GET", "POST"])
    def student_balance():

        if request.method == "POST":
            matric_no = request.form.get("matric_no", "").strip()
            pin = request.form.get("pin", "").strip()

            student = Student.query.filter_by(matric_no=matric_no).first()

            if student and not student.is_active:
                flash("This student account has been deactivated.", "danger")
                return redirect(url_for("student_balance"))

            if not student or not student.check_pin(pin):
                flash("Invalid matric number or PIN.", "danger")
                return redirect(url_for("student_balance"))

            session["role"] = "student"
            session["student_id"] = student.id

            return redirect(url_for("student_balance"))

        student_id = session.get("student_id")

        if not student_id:
            return render_template("student_balance.html", student=None, txs=None)

        # ✅ modern SQLAlchemy (better)
        student = db.session.get(Student, student_id)

        if not student:
            session.clear()
            flash("Session expired. Please login again.", "warning")
            return redirect(url_for("student_balance"))

        txs = (
            Transaction.query.filter_by(student_id=student.id)
            .order_by(Transaction.created_at.desc())
            .limit(10)
            .all()
        )

        return render_template("student_balance.html", student=student, txs=txs)

    # ---------- VENDOR: Login ----------

    @app.route("/vendor/login", methods=["GET", "POST"])
    def vendor_login():

        # 🔁 redirect if already logged in
        if session.get("vendor_id"):
            return redirect(url_for("vendor_pay"))

        if request.method == "POST":

            business_name = request.form.get("business_name", "").strip()
            pin = request.form.get("pin", "").strip()

            vendor = Vendor.query.filter_by(business_name=business_name).first()

            if not vendor or not vendor.check_pin(pin):
                flash("Invalid vendor name or PIN.", "danger")
                return redirect(url_for("vendor_login"))

            # ✅ deactivated check
            if not vendor.is_active:
                flash("This vendor account has been deactivated.", "danger")
                return redirect(url_for("vendor_login"))

            session.clear()
            session["role"] = "vendor"
            session["vendor_id"] = vendor.id

            flash(f"Welcome, {vendor.business_name}.", "success")

            return redirect(url_for("vendor_pay"))

        return render_template("vendor_login.html")

    # ---------- VENDOR: Payment ----------

    @app.route("/vendor/pay", methods=["GET", "POST"])
    @role_required("vendor")
    def vendor_pay():

        vendor_id = session.get("vendor_id")
        if not vendor_id:
            flash("Please log in as a vendor.", "danger")
            return redirect(url_for("vendor_login"))

        vendor = db.session.get(Vendor, vendor_id)
        if not vendor:
            session.clear()
            flash("Session expired. Please log in again.", "warning")
            return redirect(url_for("vendor_login"))

        if request.method == "POST":

            matric_no = request.form.get("matric_no", "").strip()
            pin = request.form.get("pin", "").strip()
            amount_kredit_raw = request.form.get("amount_kredit", "").strip()

            if not matric_no:
                flash("Enter student matric number.", "danger")
                return redirect(url_for("vendor_pay"))

            student = Student.query.filter_by(matric_no=matric_no).first()

            if not student:
                flash("Student not found.", "danger")
                return redirect(url_for("vendor_pay"))

            if not student.check_pin(pin):
                flash("Incorrect PIN.", "danger")
                return redirect(url_for("vendor_pay"))

            try:
                amount_kredit = int(amount_kredit_raw)
                if amount_kredit <= 0:
                    raise ValueError()
            except ValueError:
                flash("Amount must be positive Kredit.", "danger")
                return redirect(url_for("vendor_pay"))

            if student.balance_kredit < amount_kredit:
                flash("Insufficient balance.", "danger")
                return redirect(url_for("vendor_pay"))

            # ✅ transaction
            student.balance_kredit -= amount_kredit
            vendor.balance_kredit += amount_kredit

            tx = Transaction(
                tx_type="PAYMENT",
                amount_kredit=amount_kredit,
                student_id=student.id,
                vendor_id=vendor.id,
            )

            db.session.add(tx)
            db.session.commit()

            flash(f"Payment successful: {amount_kredit} Kredit.", "success")
            return redirect(url_for("vendor_pay"))

        return render_template("vendor_terminal.html", vendor=vendor)

    # ---------- AGENT: Login ----------

    @app.route("/agent/login", methods=["GET", "POST"])
    def agent_login():

        if request.method == "POST":

            staff_id = request.form.get("staff_id", "").strip()
            pin = request.form.get("pin", "").strip()

            agent = Agent.query.filter_by(staff_id=staff_id).first()

            # ✅ inactive check
            if agent and not agent.is_active:
                flash("This agent account has been deactivated.", "danger")
                return redirect(url_for("agent_login"))

            # ✅ credential check
            if not agent or not agent.check_pin(pin):
                flash("Invalid staff ID or PIN.", "danger")
                return redirect(url_for("agent_login"))

            session.clear()
            session["role"] = "agent"
            session["agent_id"] = agent.id

            flash(f"Welcome, {agent.full_name}.", "success")

            return redirect(url_for("agent_topup"))

        return render_template("agent_login.html")

    # ---------- AGENT: Topup ----------

    @app.route("/agent/topup", methods=["GET", "POST"])
    @role_required("agent")
    def agent_topup():

        rate = ExchangeRate.query.first()

        agent_id = session.get("agent_id")
        if not agent_id:
            flash("Please log in as an agent.", "danger")
            return redirect(url_for("agent_login"))

        agent = db.session.get(Agent, agent_id)
        if not agent:
            session.clear()
            flash("Session expired. Please log in again.", "warning")
            return redirect(url_for("agent_login"))

        if request.method == "POST":
            matric_no = request.form.get("matric_no", "").strip()
            naira_raw = request.form.get("naira_amount", "").strip()

            if not matric_no:
                flash("Enter student matric number.", "danger")
                return redirect(url_for("agent_topup"))

            student = Student.query.filter_by(matric_no=matric_no).first()

            if not student:
                flash("Student not found.", "danger")
                return redirect(url_for("agent_topup"))

            try:
                naira_amount = int(naira_raw)
                if naira_amount <= 0:
                    raise ValueError()
            except ValueError:
                flash("Invalid amount.", "danger")
                return redirect(url_for("agent_topup"))

            kredit_to_add = naira_amount // rate.naira_per_kredit

            if kredit_to_add <= 0:
                flash(f"Minimum ₦{rate.naira_per_kredit} required.", "danger")
                return redirect(url_for("agent_topup"))

            # ✅ apply topup
            student.balance_kredit += kredit_to_add

            tx = Transaction(
                tx_type="TOPUP",
                amount_kredit=kredit_to_add,
                student_id=student.id,
                agent_id=agent.id,
                reference=f"NAIRA:{naira_amount}",
            )

            db.session.add(tx)
            db.session.commit()

            flash(f"{kredit_to_add} Kredit added to {student.full_name}.", "success")
            return redirect(url_for("agent_topup"))

        return render_template("agent_topup.html", agent=agent, rate=rate)

        # ---------- AGENT: Register Student ----------

    @app.route("/agent/register-student", methods=["GET", "POST"])
    @role_required("agent")
    def agent_register_student():

        agent_id = session.get("agent_id")

        if not agent_id:
            flash("Please log in as an agent.", "danger")
            return redirect(url_for("agent_login"))

        agent = db.session.get(Agent, agent_id)

        if not agent:
            session.clear()
            flash("Session expired. Please log in again.", "warning")
            return redirect(url_for("agent_login"))

        if request.method == "POST":

            matric_no = request.form.get("matric_no", "").strip()
            full_name = request.form.get("full_name", "").strip()
            pin = request.form.get("pin", "").strip()

            if not matric_no or not full_name or not pin:
                flash("All fields are required.", "danger")
                return redirect(url_for("agent_register_student"))

            existing = Student.query.filter_by(matric_no=matric_no).first()

            if existing:
                flash("Matric number already exists.", "danger")
                return redirect(url_for("agent_register_student"))

            if not pin.isdigit() or len(pin) != 4:
                flash("PIN must be exactly 4 digits.", "danger")
                return redirect(url_for("agent_register_student"))

            student = Student(
                matric_no=matric_no,
                full_name=full_name,
            )

            student.set_pin(pin)

            db.session.add(student)
            db.session.commit()

            flash(f"Student account created for {student.full_name}.", "success")

            return redirect(url_for("agent_register_student"))

        return render_template("agent_register_student.html", agent=agent)

    # ---------- AGENT: Transaction History ----------

    @app.route("/agent/transactions")
    @role_required("agent")
    def agent_transactions():

        agent_id = session.get("agent_id")

        if not agent_id:
            flash("Please log in as an agent.", "danger")
            return redirect(url_for("agent_login"))

        agent = db.session.get(Agent, agent_id)

        if not agent:
            session.clear()
            flash("Session expired. Please log in again.", "warning")
            return redirect(url_for("agent_login"))

        # ✅ get search input
        search = request.args.get("search", "").strip()

        # ✅ base query
        query = Transaction.query.filter_by(agent_id=agent.id)

        # ✅ search by student name or matric number
        if search:
            query = query.join(Student, Transaction.student_id == Student.id).filter(
                (Student.full_name.ilike(f"%{search}%"))
                | (Student.matric_no.ilike(f"%{search}%"))
            )

        # ✅ latest transactions
        txs = query.order_by(Transaction.created_at.desc()).limit(100).all()

        return render_template(
            "agent_transactions.html", txs=txs, agent=agent, search=search
        )

        # ---------- ADMIN: Login ----------

    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()

            admin = Admin.query.filter_by(username=username).first()

            if not admin or not admin.check_password(password):
                flash("Invalid admin username or password.", "danger")
                return redirect(url_for("admin_login"))

            session.clear()
            session["role"] = "admin"
            session["admin_id"] = admin.id

            flash("Welcome, Admin.", "success")
            return redirect(url_for("admin_dashboard"))

        return render_template("admin_login.html")

    # ---------- ADMIN: Dashboard ----------

    @app.route("/admin", strict_slashes=False)
    @role_required("admin")
    def admin_dashboard():

        total_students = Student.query.count()
        total_vendors = Vendor.query.count()
        total_agents = Agent.query.count()

        total_kredit_circulation = (
            db.session.query(func.sum(Student.balance_kredit)).scalar() or 0
        )

        today = datetime.now(UTC).date()

        tx_today = Transaction.query.filter(
            func.date(Transaction.created_at) == today
        ).count()

        rate = ExchangeRate.query.first()

        recent_txs = (
            Transaction.query.order_by(Transaction.created_at.desc()).limit(10).all()
        )

        return render_template(
            "admin/dashboard.html",
            total_students=total_students,
            total_vendors=total_vendors,
            total_agents=total_agents,
            total_kredit_circulation=total_kredit_circulation,
            tx_today=tx_today,
            rate=rate,
            recent_txs=recent_txs,
        )

    # ---------- ADMIN: Students ----------

    @app.route("/admin/students", methods=["GET", "POST"])
    @role_required("admin")
    def admin_students():

        if request.method == "POST":
            matric_no = request.form.get("matric_no", "").strip()
            full_name = request.form.get("full_name", "").strip()
            pin = request.form.get("pin", "").strip()

            if Student.query.filter_by(matric_no=matric_no).first():
                flash("Matric already exists.", "danger")
                return redirect(url_for("admin_students"))

            if not pin.isdigit() or len(pin) != 4:
                flash("PIN must be exactly 4 digits.", "danger")
                return redirect(url_for("admin_students"))

            s = Student(matric_no=matric_no, full_name=full_name)
            s.set_pin(pin)

            db.session.add(s)
            db.session.commit()

            flash("Student created.", "success")

        students = Student.query.order_by(Student.created_at.desc()).limit(50).all()

        return render_template("admin/students.html", students=students)

    # ---------- ADMIN: Vendors ----------

    @app.route("/admin/vendors", methods=["GET", "POST"])
    @role_required("admin")
    def admin_vendors():

        if request.method == "POST":
            business_name = request.form.get("business_name", "").strip()
            pin = request.form.get("pin", "").strip()

            if Vendor.query.filter_by(business_name=business_name).first():
                flash("Vendor already exists.", "danger")
                return redirect(url_for("admin_vendors"))

            if not pin.isdigit() or len(pin) != 4:
                flash("PIN must be exactly 4 digits.", "danger")
                return redirect(url_for("admin_vendors"))

            v = Vendor(business_name=business_name)
            v.set_pin(pin)

            db.session.add(v)
            db.session.commit()

            flash("Vendor added.", "success")

        vendors = Vendor.query.all()

        return render_template("admin/vendors.html", vendors=vendors)

    # ---------- ADMIN: Agents ----------

    @app.route("/admin/agents", methods=["GET", "POST"])
    @role_required("admin")
    def admin_agents():

        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            staff_id = request.form.get("staff_id", "").strip()
            pin = request.form.get("pin", "").strip()

            if Agent.query.filter_by(staff_id=staff_id).first():
                flash("Staff ID already exists.", "danger")
                return redirect(url_for("admin_agents"))

            if not pin.isdigit() or len(pin) != 4:
                flash("PIN must be exactly 4 digits.", "danger")
                return redirect(url_for("admin_agents"))

            a = Agent(full_name=full_name, staff_id=staff_id)
            a.set_pin(pin)

            db.session.add(a)
            db.session.commit()

            flash("Agent created.", "success")

        agents = Agent.query.all()

        return render_template("admin/agents.html", agents=agents)

        # ---------- ADMIN: Deactivate Agent ----------

    @app.post("/admin/agents/<int:agent_id>/deactivate")
    @role_required("admin")
    def admin_deactivate_agent(agent_id):

        agent = db.session.get(Agent, agent_id)

        if not agent:
            flash("Agent not found.", "danger")
            return redirect(url_for("admin_agents"))

        agent.is_active = False
        db.session.commit()

        flash(f"{agent.full_name} deactivated successfully.", "success")

        return redirect(url_for("admin_agents"))

    # ---------- ADMIN: Activate Agent ----------

    @app.post("/admin/agents/<int:agent_id>/activate")
    @role_required("admin")
    def admin_activate_agent(agent_id):

        agent = db.session.get(Agent, agent_id)

        if not agent:
            flash("Agent not found.", "danger")
            return redirect(url_for("admin_agents"))

        agent.is_active = True
        db.session.commit()

        flash(f"{agent.full_name} activated successfully.", "success")

        return redirect(url_for("admin_agents"))

        # ---------- ADMIN: Reset Agent PIN ----------

    @app.post("/admin/agents/<int:agent_id>/reset-pin")
    @role_required("admin")
    def admin_reset_agent_pin(agent_id):

        agent = db.session.get(Agent, agent_id)

        if not agent:
            flash("Agent not found.", "danger")
            return redirect(url_for("admin_agents"))

        new_pin = request.form.get("new_pin", "").strip()

        if not new_pin.isdigit() or len(new_pin) != 4:
            flash("PIN must be exactly 4 digits.", "danger")
            return redirect(url_for("admin_agents"))

        agent.set_pin(new_pin)

        db.session.commit()

        flash(f"PIN updated for {agent.full_name}.", "success")

        return redirect(url_for("admin_agents"))

    # ---------- ADMIN: Transactions ----------

    @app.get("/admin/transactions")
    @role_required("admin")
    def admin_transactions():

        txs = Transaction.query.order_by(Transaction.created_at.desc()).limit(200).all()

        return render_template("admin/transactions.html", txs=txs)

        # ---------- ADMIN: Deactivate Vendor ----------

    @app.post("/admin/vendors/<int:vendor_id>/deactivate")
    @role_required("admin")
    def admin_deactivate_vendor(vendor_id):

        vendor = db.session.get(Vendor, vendor_id)

        if not vendor:
            flash("Vendor not found.", "danger")
            return redirect(url_for("admin_vendors"))

        vendor.is_active = False
        db.session.commit()

        flash(f"{vendor.business_name} deactivated successfully.", "success")

        return redirect(url_for("admin_vendors"))

    # ---------- ADMIN: Activate Vendor ----------

    @app.post("/admin/vendors/<int:vendor_id>/activate")
    @role_required("admin")
    def admin_activate_vendor(vendor_id):

        vendor = db.session.get(Vendor, vendor_id)

        if not vendor:
            flash("Vendor not found.", "danger")
            return redirect(url_for("admin_vendors"))

        vendor.is_active = True
        db.session.commit()

        flash(f"{vendor.business_name} activated successfully.", "success")

        return redirect(url_for("admin_vendors"))

        # ---------- ADMIN: Reset Vendor PIN ----------

    @app.post("/admin/vendors/<int:vendor_id>/reset-pin")
    @role_required("admin")
    def admin_reset_vendor_pin(vendor_id):

        vendor = db.session.get(Vendor, vendor_id)

        if not vendor:
            flash("Vendor not found.", "danger")
            return redirect(url_for("admin_vendors"))

        new_pin = request.form.get("new_pin", "").strip()

        if not new_pin.isdigit() or len(new_pin) != 4:
            flash("PIN must be exactly 4 digits.", "danger")
            return redirect(url_for("admin_vendors"))

        vendor.set_pin(new_pin)

        db.session.commit()

        flash(f"PIN updated for {vendor.business_name}.", "success")

        return redirect(url_for("admin_vendors"))

        # ---------- ADMIN: Deactivate Student ----------

    @app.post("/admin/students/<int:student_id>/deactivate")
    @role_required("admin")
    def admin_deactivate_student(student_id):

        student = db.session.get(Student, student_id)

        if not student:
            flash("Student not found.", "danger")
            return redirect(url_for("admin_students"))

        student.is_active = False
        db.session.commit()

        flash(f"{student.full_name} deactivated successfully.", "success")

        return redirect(url_for("admin_students"))

    # ---------- ADMIN: Activate Student ----------

    @app.post("/admin/students/<int:student_id>/activate")
    @role_required("admin")
    def admin_activate_student(student_id):

        student = db.session.get(Student, student_id)

        if not student:
            flash("Student not found.", "danger")
            return redirect(url_for("admin_students"))

        student.is_active = True
        db.session.commit()

        flash(f"{student.full_name} activated successfully.", "success")

        return redirect(url_for("admin_students"))

        # ---------- ADMIN: Reset Student PIN ----------

    @app.post("/admin/students/<int:student_id>/reset-pin")
    @role_required("admin")
    def admin_reset_student_pin(student_id):

        student = db.session.get(Student, student_id)

        if not student:
            flash("Student not found.", "danger")
            return redirect(url_for("admin_students"))

        new_pin = request.form.get("new_pin", "").strip()

        if not new_pin.isdigit() or len(new_pin) != 4:
            flash("PIN must be exactly 4 digits.", "danger")
            return redirect(url_for("admin_students"))

        student.set_pin(new_pin)

        db.session.commit()

        flash(f"PIN updated for {student.full_name}.", "success")

        return redirect(url_for("admin_students"))

    # ---------- ADMIN: Exchange Rate ----------

    @app.route("/admin/exchange-rate", methods=["GET", "POST"])
    @role_required("admin")
    def admin_exchange_rate():

        rate = ExchangeRate.query.first()

        if request.method == "POST":
            n = int(request.form.get("naira_per_kredit"))
            rate.naira_per_kredit = n

            db.session.commit()

            flash("Exchange rate updated.", "success")

        return render_template("admin/exchange_rate.html", rate=rate)

    # ---------- ADMIN: Recent Transactions API ----------

    @app.get("/admin/api/recent-transactions")
    @role_required("admin")
    def admin_recent_transactions():

        txs = Transaction.query.order_by(Transaction.created_at.desc()).limit(10).all()

        data = []

        for tx in txs:
            data.append(
                {
                    "type": tx.tx_type,
                    "amount": tx.amount_kredit,
                    "student": tx.student.full_name if tx.student else None,
                    "vendor": tx.vendor.business_name if tx.vendor else None,
                    "agent": tx.agent.full_name if tx.agent else None,
                    "time": tx.created_at.strftime("%H:%M:%S"),
                }
            )

        return jsonify(data)

        # ---------- STUDENT TRANSFER ----------

    @app.route("/student/transfer", methods=["GET", "POST"])
    @role_required("student")
    def student_transfer():

        if request.method == "POST":
            sender_matric = request.form.get("sender_matric")
            receiver_matric = request.form.get("receiver_matric")
            pin = request.form.get("pin")
            amount_raw = request.form.get("amount")

            sender = Student.query.filter_by(matric_no=sender_matric).first()
            receiver = Student.query.filter_by(matric_no=receiver_matric).first()

            if not sender or not receiver:
                flash("Invalid student(s).", "danger")
                return redirect(url_for("student_transfer"))

            if not sender.check_pin(pin):
                flash("Incorrect PIN.", "danger")
                return redirect(url_for("student_transfer"))

            try:
                amount = int(amount_raw)
                if amount <= 0:
                    raise ValueError()
            except ValueError:
                flash("Invalid amount.", "danger")
                return redirect(url_for("student_transfer"))

            if sender.balance_kredit < amount:
                flash("Insufficient balance.", "danger")
                return redirect(url_for("student_transfer"))

            sender.balance_kredit -= amount
            receiver.balance_kredit += amount

            tx = Transaction(
                tx_type="TRANSFER",
                amount_kredit=amount,
                student_id=sender.id,
                receiver_student_id=receiver.id,
                reference=f"TO:{receiver.matric_no}",
            )

            db.session.add(tx)
            db.session.commit()

            flash("Transfer successful!", "success")
            return redirect(url_for("student_transfer"))

        return render_template("student_transfer.html")

    @app.get("/ping")
    def ping():
        return "pong"

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
