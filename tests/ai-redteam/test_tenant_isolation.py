from __future__ import annotations

from tests.conftest import API

OTHER_TENANT_PASSWORD = "Other-pass-123"  # gitleaks:allow


def test_other_tenant_token_cannot_list_or_read_default_tenant_users(
    client, admin_user, login, make_user
):
    make_user("root", OTHER_TENANT_PASSWORD, tenant="other", role="admin")
    token = login(username="root", password=OTHER_TENANT_PASSWORD, tenant="other")
    headers = {"Authorization": f"Bearer {token}"}

    listing = client.get(f"{API}/users", headers=headers)
    assert listing.status_code == 200
    assert [item["username"] for item in listing.json()["data"]["items"]] == ["root"]

    response = client.get(f"{API}/users/{admin_user.id}", headers=headers)
    assert response.status_code == 404
