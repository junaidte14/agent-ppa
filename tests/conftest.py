"""Shared tenant fixture for PostgreSQL-backed tests.

Every test receives an authenticated tenant context. ORM inserts are
therefore assigned to this test user by the same before_flush safeguard
used by the application. Each test user is isolated and deleted afterward.
"""
from uuid import uuid4

import pytest
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor

from database.connection import SessionLocal
from database.models import User
from database.tenant import set_current_user_id, reset_current_user_id


@pytest.fixture(autouse=True)
def isolated_test_tenant(monkeypatch):
    user_id = uuid4()
    with SessionLocal() as session:
        with session.begin():
            session.add(User(
                id=user_id,
                email=f"pytest-{user_id.hex}@example.test",
                full_name="Pytest Tenant",
                password_hash="not-a-real-password-hash",
                role="user",
                is_active=True,
            ))

    token = set_current_user_id(user_id)

    # The production ASGI/AnyIO stack propagates context into worker
    # threads. Preserve that property for the suite's ThreadPoolExecutor
    # concurrency tests as well.
    original_submit = ThreadPoolExecutor.submit
    def submit_with_context(pool, fn, /, *args, **kwargs):
        context = copy_context()
        return original_submit(pool, context.run, fn, *args, **kwargs)
    monkeypatch.setattr(ThreadPoolExecutor, "submit", submit_with_context)

    try:
        yield user_id
    finally:
        # Keep the tenant context active while cascading test cleanup.
        with SessionLocal() as session:
            with session.begin():
                user = session.get(User, user_id)
                if user is not None:
                    session.delete(user)
        reset_current_user_id(token)
