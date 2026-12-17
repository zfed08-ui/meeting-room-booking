from src.security import password_hash
from src.domain import DomainError

def test_password_hash_is_deterministic():
    assert password_hash("abc") == password_hash("abc")

def test_password_hash_does_not_equal_plaintext():
    assert password_hash("secret") != "secret"

def test_domain_error_keeps_status_and_code():
    err=DomainError(409,"SLOT_TAKEN","occupied")
    assert err.status==409 and err.code=="SLOT_TAKEN"

def test_domain_error_details_default_to_empty():
    assert DomainError(404,"NOT_FOUND","missing").details == []

def test_password_hash_changes_with_input():
    assert password_hash("alice-secret") != password_hash("bob-secret")
