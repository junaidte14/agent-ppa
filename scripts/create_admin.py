"""Create or promote an administrator from a trusted shell, never public HTTP."""
import getpass, os
from sqlalchemy import select
from database.connection import SessionLocal
from database.models import User
from core_security import hash_password

def main():
    email=os.getenv("BOOTSTRAP_ADMIN_EMAIL") or input("Admin email: ").strip().lower()
    name=os.getenv("BOOTSTRAP_ADMIN_NAME") or input("Admin name: ").strip()
    password=os.getenv("BOOTSTRAP_ADMIN_PASSWORD") or getpass.getpass("Admin password (12+ chars): ")
    if len(password)<12: raise SystemExit("Password must contain at least 12 characters.")
    with SessionLocal.begin() as session:
        user=session.scalar(select(User).where(User.email==email))
        if user is None:
            user=User(email=email,full_name=name,password_hash=hash_password(password),role="admin")
            session.add(user)
        else:
            user.role="admin"; user.is_active=True
            if name: user.full_name=name
            user.password_hash=hash_password(password)
    print(f"Administrator provisioned: {email}")

if __name__=="__main__": main()
