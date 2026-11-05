"""Unit tests for parallax.target.auth_template — the {{...}} substitution language for auth."""

import base64

import pytest

from parallax.target.auth_template import TemplateError, references_credential, render


def test_substitutes_bare_variables():
    """Bare {{var}} holes are substituted with their values."""
    out = render('{"email":"{{email}}","pw":"{{password}}"}', {"email": "a@b.c", "password": "pw"})
    assert out == '{"email":"a@b.c","pw":"pw"}'


def test_whitespace_inside_hole_is_ignored():
    """Whitespace inside a {{ ... }} hole is ignored when resolving the variable."""
    assert render("{{  email  }}", {"email": "x"}) == "x"


def test_credential_is_just_a_variable():
    """`credential` is treated as an ordinary substitutable variable."""
    assert render("Bearer {{credential}}", {"credential": "tok123"}) == "Bearer tok123"


def test_base64_function():
    """The base64() function encodes its argument's value."""
    out = render("{{base64(token)}}", {"token": "secret"})
    assert out == base64.b64encode(b"secret").decode()


def test_basic_function_joins_with_colon():
    """The basic() function joins its args with a colon and base64-encodes them."""
    out = render("Basic {{basic(user, password)}}", {"user": "alice", "password": "pw"})
    assert out == "Basic " + base64.b64encode(b"alice:pw").decode()


def test_unknown_variable_raises():
    """Referencing an undefined variable raises TemplateError."""
    with pytest.raises(TemplateError):
        render("{{missing}}", {"email": "x"})


def test_unknown_function_raises():
    """Calling an unknown function raises TemplateError."""
    with pytest.raises(TemplateError):
        render("{{md5(token)}}", {"token": "x"})


def test_wrong_arity_raises():
    """Calling a function with the wrong number of arguments raises TemplateError."""
    with pytest.raises(TemplateError):
        render("{{basic(only_one)}}", {"only_one": "x"})


def test_plain_text_passthrough():
    """Text with no holes passes through unchanged."""
    assert render("no holes here", {}) == "no holes here"


def test_references_credential_detects_bare_use():
    """references_credential is True for a bare {{credential}} use, with or without whitespace."""
    assert references_credential("Bearer {{credential}}") is True
    assert references_credential("Bearer {{ credential }}") is True


def test_references_credential_false_for_other_vars():
    """references_credential is False when the credential variable is not used."""
    assert references_credential("Basic {{basic(email, password)}}") is False
    assert references_credential("no holes") is False
