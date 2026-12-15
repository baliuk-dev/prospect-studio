def test_default_ui_settings(client):
    response = client.get("/api/settings/ui")
    assert response.status_code == 200
    assert response.json() == {"animations": True}


def test_ui_settings_are_persisted(client):
    response = client.put("/api/settings/ui", json={"animations": False})
    assert response.status_code == 200
    assert response.json() == {"animations": False}

    assert client.get("/api/settings/ui").json() == {"animations": False}

    client.put("/api/settings/ui", json={"animations": True})
    assert client.get("/api/settings/ui").json() == {"animations": True}


def test_invalid_ui_settings_are_rejected(client):
    response = client.put("/api/settings/ui", json={"animations": "maybe"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"

