from app import app
from extensions import db
from models import Student, Vendor, Agent

with app.app_context():
    if not Student.query.filter_by(matric_no="22/0555").first():
        s = Student(matric_no="22/0555", full_name="Clement Adedamola Samuel")
        s.set_pin("1234")
        s.balance_kredit = 120
        db.session.add(s)

    if not Vendor.query.filter_by(business_name="Cafeteria").first():
        db.session.add(Vendor(business_name="Cafeteria"))

    if not Agent.query.filter_by(staff_id="AG001").first():
        db.session.add(Agent(full_name="Campus Agent", staff_id="AG001"))

    db.session.commit()
    print("Seeded!")
