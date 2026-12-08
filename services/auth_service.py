import os, smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from database.connection import SessionLocal
from database.models import User, AuthSession, PasswordResetToken
from core_security import hash_password, verify_password, token_hash, new_opaque_token, create_access_token

class AuthService:
    def _issue(self, session, user):
        refresh=new_opaque_token()
        days=int(os.getenv("REFRESH_TOKEN_DAYS","30"))
        session.add(AuthSession(user_id=user.id,refresh_token_hash=token_hash(refresh),expires_at=datetime.now(timezone.utc)+timedelta(days=days)))
        minutes=int(os.getenv("ACCESS_TOKEN_MINUTES","15"))
        return {"access_token":create_access_token(user.id,user.role),"refresh_token":refresh,"token_type":"bearer","expires_in":minutes*60,"user":{"id":str(user.id),"email":user.email,"full_name":user.full_name,"role":user.role}}

    def register(self,email,full_name,password):
        email=email.strip().lower(); full_name=full_name.strip()
        if not full_name: raise ValueError("Full name is required.")
        with SessionLocal.begin() as session:
            if session.scalar(select(User.id).where(User.email==email)) is not None: raise ValueError("An account with this email already exists.")
            user=User(email=email,full_name=full_name,password_hash=hash_password(password),role="user")
            session.add(user); session.flush()
            result=self._issue(session,user)
        return result

    def login(self,email,password):
        with SessionLocal.begin() as session:
            user=session.scalar(select(User).where(User.email==email.strip().lower()))
            if user is None or not user.is_active or not verify_password(password,user.password_hash): raise ValueError("Invalid email or password.")
            return self._issue(session,user)

    def refresh(self,refresh_token):
        now=datetime.now(timezone.utc); hashed=token_hash(refresh_token)
        with SessionLocal.begin() as session:
            row=session.scalar(select(AuthSession).where(AuthSession.refresh_token_hash==hashed,AuthSession.revoked_at.is_(None),AuthSession.expires_at>now).with_for_update())
            if row is None: raise ValueError("Invalid or expired refresh token.")
            user=session.get(User,row.user_id)
            if user is None or not user.is_active: raise ValueError("Account is unavailable.")
            row.revoked_at=now
            return self._issue(session,user)

    def logout(self,refresh_token):
        with SessionLocal.begin() as session:
            row=session.scalar(select(AuthSession).where(AuthSession.refresh_token_hash==token_hash(refresh_token),AuthSession.revoked_at.is_(None)))
            if row: row.revoked_at=datetime.now(timezone.utc)

    def request_password_reset(self,email):
        # Always return the same public response to prevent account enumeration.
        with SessionLocal.begin() as session:
            user=session.scalar(select(User).where(User.email==email.strip().lower(),User.is_active.is_(True)))
            if user is None: return
            raw=new_opaque_token(); minutes=int(os.getenv("PASSWORD_RESET_MINUTES","30"))
            session.add(PasswordResetToken(user_id=user.id,token_hash=token_hash(raw),expires_at=datetime.now(timezone.utc)+timedelta(minutes=minutes)))
            session.flush()
            self._send_reset_email(user.email,raw)

    @staticmethod
    def _send_reset_email(email,token):
        host=os.getenv("SMTP_HOST"); sender=os.getenv("SMTP_FROM_EMAIL")
        if not host or not sender:
            # No token is returned to the API. Configure SMTP before enabling recovery in production.
            return
        base=os.getenv("FRONTEND_BASE_URL","http://localhost:5173").rstrip("/")
        msg=EmailMessage(); msg["Subject"]="Reset your Agent PPA password"; msg["From"]=sender; msg["To"]=email
        msg.set_content(f"Use this one-time link to reset your password: {base}/reset-password?token={token}\nThis link expires soon. If you did not request it, ignore this email.")
        port=int(os.getenv("SMTP_PORT","587"))
        try:
            with smtplib.SMTP(host,port,timeout=15) as smtp:
                if os.getenv("SMTP_USE_TLS","true").lower()=="true": smtp.starttls()
                username=os.getenv("SMTP_USERNAME"); password=os.getenv("SMTP_PASSWORD")
                if username: smtp.login(username,password or "")
                smtp.send_message(msg)
        except (smtplib.SMTPException, OSError):
            # Do not turn this into an account-existence side channel.
            return

    def reset_password(self,token,new_password):
        now=datetime.now(timezone.utc)
        with SessionLocal.begin() as session:
            row=session.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash==token_hash(token),PasswordResetToken.used_at.is_(None),PasswordResetToken.expires_at>now).with_for_update())
            if row is None: raise ValueError("Invalid or expired password-reset token.")
            user=session.get(User,row.user_id)
            if user is None: raise ValueError("Invalid or expired password-reset token.")
            user.password_hash=hash_password(new_password); row.used_at=now
            session.execute(update(AuthSession).where(AuthSession.user_id==user.id,AuthSession.revoked_at.is_(None)).values(revoked_at=now))

    def change_password(self,user_id,current_password,new_password):
        now=datetime.now(timezone.utc)
        with SessionLocal.begin() as session:
            user=session.get(User,user_id)
            if user is None or not verify_password(current_password,user.password_hash): raise ValueError("Current password is incorrect.")
            user.password_hash=hash_password(new_password)
            session.execute(update(AuthSession).where(AuthSession.user_id==user.id,AuthSession.revoked_at.is_(None)).values(revoked_at=now))
