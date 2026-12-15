from app.schemas.categories import TAG_KEY_RE, TAG_VALUE_RE

NAME = "Тату-салони"
PHRASE = "Тату"


def all_categories(client) -> list[dict]:
    response = client.get("/api/categories", params={"include_inactive": "true"})
    assert response.status_code == 200, response.text
    return response.json()


def by_slug(client, slug: str) -> dict:
    return next(item for item in all_categories(client) if item["slug"] == slug)


def create(client, **payload):
    return client.post("/api/categories", json=payload)


def error_code(response) -> str:
    return response.json()["error"]["code"]


def test_default_categories_are_seeded(client):
    categories = all_categories(client)
    assert len(categories) == 16
    assert all(item["is_custom"] is False for item in categories)
    assert categories[-1]["slug"] == "other-services"

    cafe = by_slug(client, "cafe")
    assert {"source": "osm", "key": "amenity", "value": "cafe"} in cafe["tags"]
    assert by_slug(client, "other-services")["tags"] == []


def test_default_tags_follow_the_validation_rules(client):
    for item in all_categories(client):
        for tag in item["tags"]:
            assert TAG_KEY_RE.match(tag["key"]), (item["slug"], tag)
            assert TAG_VALUE_RE.match(tag["value"]), (item["slug"], tag)
        if item["slug"] != "other-services":
            assert item["tags"], item["slug"]
            assert item["phrases"], item["slug"]


def test_inactive_categories_are_hidden_by_default(client):
    cafe = by_slug(client, "cafe")
    response = client.patch(f"/api/categories/{cafe['id']}", json={"is_active": False})
    assert response.status_code == 200
    assert response.json()["is_active"] is False

    assert len(client.get("/api/categories").json()) == 15
    assert len(all_categories(client)) == 16

    client.patch(f"/api/categories/{cafe['id']}", json={"is_active": True})
    assert len(client.get("/api/categories").json()) == 16


def test_create_custom_category(client):
    response = create(
        client,
        name_uk=NAME,
        tags=[{"key": "shop", "value": "tattoo"}],
        phrases=[PHRASE, PHRASE.lower(), "tattoo"],
    )
    assert response.status_code == 201
    body = response.json()
    assert body["slug"] == "tatu-saloni"
    assert body["is_custom"] is True
    assert body["is_active"] is True
    assert 150 < body["sort_order"] < 900
    assert body["tags"] == [{"source": "osm", "key": "shop", "value": "tattoo"}]
    assert body["phrases"] == [PHRASE, "tattoo"]  # the duplicate was dropped

    again = client.get(f"/api/categories/{body['id']}")
    assert again.status_code == 200
    assert again.json()["name_uk"] == NAME


def test_tag_value_defaults_to_any(client):
    response = create(client, name_uk=NAME, tags=[{"key": "shop"}])
    assert response.status_code == 201
    assert response.json()["tags"][0]["value"] == "*"


def test_duplicate_name_is_refused_case_insensitively(client):
    assert create(client, name_uk=NAME).status_code == 201
    response = create(client, name_uk=NAME.upper())
    assert response.status_code == 409
    assert error_code(response) == "conflict"


def test_duplicate_explicit_slug_is_refused(client):
    response = create(client, name_uk=NAME, slug="cafe")
    assert response.status_code == 409


def test_same_slug_for_different_names_gets_a_suffix(client):
    first = create(client, name_uk="Тату-салони")
    second = create(client, name_uk="Тату салони")
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["slug"] == "tatu-saloni"
    assert second.json()["slug"] == "tatu-saloni-2"


def test_invalid_input_is_rejected(client):
    bad_payloads = [
        {"name_uk": NAME, "tags": [{"key": '"];out;', "value": "x"}]},
        {"name_uk": NAME, "tags": [{"key": "Shop", "value": "x"}]},
        {"name_uk": NAME, "tags": [{"key": "shop", "value": "a b"}]},
        {"name_uk": NAME, "tags": [{"source": "google", "key": "shop"}]},
        {"name_uk": "x"},
        {"name_uk": NAME, "phrases": ["a"]},
        {"name_uk": NAME, "slug": "Bad Slug"},
    ]
    for payload in bad_payloads:
        response = create(client, **payload)
        assert response.status_code == 422, payload
        assert error_code(response) == "validation_error"
    assert len(all_categories(client)) == 16


def test_patch_replaces_tags_and_phrases(client):
    item = create(
        client,
        name_uk=NAME,
        tags=[{"key": "shop", "value": "tattoo"}],
        phrases=[PHRASE],
    ).json()
    url = f"/api/categories/{item['id']}"

    patch = {
        "tags": [
            {"key": "shop", "value": "tattoo"},
            {"key": "shop", "value": "piercing"},
        ],
        "phrases": [PHRASE, "piercing"],
    }
    first = client.patch(url, json=patch)
    assert first.status_code == 200
    assert [tag["value"] for tag in first.json()["tags"]] == ["tattoo", "piercing"]
    assert first.json()["phrases"] == [PHRASE, "piercing"]

    # The same patch again must not collide with the unique indexes.
    assert client.patch(url, json=patch).status_code == 200

    only_flag = client.patch(url, json={"is_active": False})
    assert only_flag.status_code == 200
    assert len(only_flag.json()["tags"]) == 2  # omitted fields stay untouched

    cleared = client.patch(url, json={"tags": [], "phrases": []})
    assert cleared.json()["tags"] == []
    assert cleared.json()["phrases"] == []


def test_rename_conflict(client):
    first = create(client, name_uk="Перша категорія").json()
    second = create(client, name_uk="Друга категорія").json()
    response = client.patch(
        f"/api/categories/{second['id']}", json={"name_uk": first["name_uk"].upper()}
    )
    assert response.status_code == 409

    renamed = client.patch(
        f"/api/categories/{second['id']}", json={"name_uk": "Третя категорія"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name_uk"] == "Третя категорія"
    assert renamed.json()["slug"] == second["slug"]


def test_default_category_tags_are_editable(client):
    cafe = by_slug(client, "cafe")
    response = client.patch(
        f"/api/categories/{cafe['id']}",
        json={"tags": [{"key": "amenity", "value": "cafe"}]},
    )
    assert response.status_code == 200
    assert len(response.json()["tags"]) == 1


def test_delete_custom_category(client):
    item = create(client, name_uk=NAME, tags=[{"key": "shop", "value": "tattoo"}]).json()
    url = f"/api/categories/{item['id']}"

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert len(all_categories(client)) == 16


def test_default_category_cannot_be_deleted(client):
    cafe = by_slug(client, "cafe")
    response = client.delete(f"/api/categories/{cafe['id']}")
    assert response.status_code == 409
    assert error_code(response) == "default_category"
    assert len(all_categories(client)) == 16


def test_unknown_category(client):
    assert client.get("/api/categories/99999").status_code == 404
    assert client.patch("/api/categories/99999", json={"is_active": False}).status_code == 404
    assert client.delete("/api/categories/99999").status_code == 404

