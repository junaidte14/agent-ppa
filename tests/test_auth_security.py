import pytest
from core_security import hash_password, verify_password, token_hash, new_opaque_token

def test_password_hash_is_not_plaintext_and_verifies():
    encoded=hash_password("a-strong-password-123")
    assert encoded != "a-strong-password-123"
    assert verify_password("a-strong-password-123",encoded)
    assert not verify_password("wrong-password",encoded)

def test_password_minimum_length():
    with pytest.raises(ValueError): hash_password("short")

def test_opaque_tokens_are_random_and_hashed():
    a,b=new_opaque_token(),new_opaque_token()
    assert a != b
    assert token_hash(a) != a
    assert len(token_hash(a)) == 64
