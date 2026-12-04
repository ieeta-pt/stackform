"""Bulk routes over real HTTP, in the dev server and the generated FastAPI app: each item answers as its single route would."""

import pytest

from tests.unit.support.live_apps import SERVERS, serve, write_spec

_SPEC = """
version: "0.3"
api:
  basePath: /api
  operations:
    auth: { register: true }
{datastore}
entities:
  user:
    type: auth
    auth: { identifier: email, via: password }
    fields:
      id: { type: id }
      email: { type: string, required: true, unique: true }
  post:
    fields:
      id: { type: id }
      title: { type: string, required: true, unique: true }
      ownerId: { type: string }
  comment:
    fields:
      id: { type: id }
      postId: { type: string }
      text: { type: string }
repositories:
  users: { entity: user }
  posts: { entity: post }
  comments: { entity: comment }
services:
  users: { repository: users }
  posts: { repository: posts }
  comments: { repository: comments }
controllers:
  users:
    service: users
    base_path: /users
    access: public
  posts:
    base_path: /posts
    routes:
      list: { service: posts, method: GET, path: "", access: public }
      create:
        service: posts
        method: POST
        path: ""
        access:
          - given: { principal: "identity:user" }
      update:
        service: posts
        method: PATCH
        path: /{id}
        access:
          - given: { principal: "identity:user", document: posts }
            when: document.ownerId equals principal.sub
      delete:
        service: posts
        method: DELETE
        path: /{id}
        access:
          - given: { principal: "identity:user", document: posts }
            when: document.ownerId equals principal.sub
    bulk:
      create: { max: 3 }
      update: { fields: [title] }
      delete: {}
  comments:
    base_path: /posts
    routes:
      create: { service: comments, method: POST, path: "/{postId}/comments", access: public }
      delete: { service: comments, method: DELETE, path: "/{postId}/comments/{id}", access: public }
    bulk:
      create: {}
      delete: {}
"""

MISSING = "00000000-0000-0000-0000-000000000000"


@pytest.fixture(scope="module", params=SERVERS, ids=lambda server: server.name)
def client(request, tmp_path_factory):
    with serve(request.param, write_spec(tmp_path_factory.mktemp(request.param.name), _SPEC)) as client:
        yield client


@pytest.fixture(scope="module")
def accounts(client):
    """``{email: (basic auth, user id)}`` for two registered users."""
    def account(email):
        user = client.post("/api/users/register", json={"email": email, "password": "pw"}).json()
        return (email, "pw"), user["id"]

    return {email: account(email) for email in ("ann@x.io", "bob@x.io")}


def _posts(client, auth, owner, *titles):
    return [client.post("/api/posts", json={"title": title, "ownerId": owner}, auth=auth).json()["id"] for title in titles]


def _titles(client):
    return {post["title"] for post in client.get("/api/posts").json()}


def _codes(response):
    return [result["code"] for result in response.json()["results"]]


def test_update_answers_each_item_as_its_single_route(client, accounts):
    ann, ann_id = accounts["ann@x.io"]
    bob, bob_id = accounts["bob@x.io"]
    mine = _posts(client, ann, ann_id, "u-ann")
    theirs = _posts(client, bob, bob_id, "u-bob")

    response = client.post(
        "/api/posts/bulk/update", json={"ids": [*mine, *theirs, MISSING], "patch": {"title": "u-done"}}, auth=ann
    )

    assert response.status_code == 200
    body = response.json()
    assert _codes(response) == [200, 403, 404]
    assert body["summary"] == {
        "total": 3, "ok": 1, "forbidden": 1, "notFound": 1, "invalid": 0, "conflict": 0, "error": 0
    }
    assert body["results"][0]["record"]["title"] == "u-done"
    assert [result["id"] for result in body["results"]] == [*mine, *theirs, MISSING]


def test_item_messages_match_their_single_route(client, accounts):
    ann, ann_id = accounts["ann@x.io"]
    single = client.post("/api/posts", json={"ownerId": ann_id}, auth=ann)
    missing = client.delete(f"/api/posts/{MISSING}", auth=ann)

    bulk = client.post("/api/posts/bulk/create", json={"items": [{"ownerId": ann_id}]}, auth=ann)
    deleted = client.post("/api/posts/bulk/delete", json={"ids": [MISSING]}, auth=ann)

    assert bulk.json()["results"][0]["message"] == single.json()["detail"]
    assert deleted.json()["results"][0]["message"] == missing.json()["detail"]


def test_update_reports_a_unique_conflict_per_item(client, accounts):
    ann, ann_id = accounts["ann@x.io"]
    ids = _posts(client, ann, ann_id, "c-1", "c-2")

    response = client.post("/api/posts/bulk/update", json={"ids": ids, "patch": {"title": "c-same"}}, auth=ann)

    assert _codes(response) == [200, 409]


def test_update_patch_rejects_fields_outside_its_list(client, accounts):
    ann, ann_id = accounts["ann@x.io"]
    ids = _posts(client, ann, ann_id, "f-1")

    response = client.post("/api/posts/bulk/update", json={"ids": ids, "patch": {"ownerId": "x"}}, auth=ann)

    assert response.status_code == 422


def test_delete_results_carry_no_record(client, accounts):
    ann, ann_id = accounts["ann@x.io"]
    ids = _posts(client, ann, ann_id, "d-1")

    response = client.post("/api/posts/bulk/delete", json={"ids": [*ids, MISSING]}, auth=ann)

    assert _codes(response) == [200, 404]
    assert all("record" not in result for result in response.json()["results"])
    assert "d-1" not in _titles(client)


def test_create_results_carry_the_record_and_no_id(client, accounts):
    ann, ann_id = accounts["ann@x.io"]

    response = client.post(
        "/api/posts/bulk/create", json={"items": [{"title": "n-1", "ownerId": ann_id}, {"ownerId": ann_id}]}, auth=ann
    )

    results = response.json()["results"]
    assert _codes(response) == [200, 422]
    assert results[0]["record"]["title"] == "n-1"
    assert all("id" not in result for result in results)


def test_dry_run_reports_outcomes_and_writes_nothing(client, accounts):
    ann, ann_id = accounts["ann@x.io"]
    ids = _posts(client, ann, ann_id, "r-1")
    before = _titles(client)

    update = client.post(
        "/api/posts/bulk/update", json={"ids": [*ids, MISSING], "patch": {"title": "r-2"}, "dryRun": True}, auth=ann
    )
    delete = client.post("/api/posts/bulk/delete", json={"ids": ids, "dryRun": True}, auth=ann)
    create = client.post("/api/posts/bulk/create", json={"items": [{"title": "r-3"}], "dryRun": True}, auth=ann)

    assert (update.json()["dryRun"], _codes(update), _codes(delete), _codes(create)) == (True, [200, 404], [200], [200])
    assert update.json()["results"][0]["record"]["title"] == "r-2"
    assert _titles(client) == before


def test_nested_routes_keep_their_parent_in_the_path(client):
    created = client.post("/api/posts/p1/comments/bulk/create", json={"items": [{"text": "hi"}]})
    comment = created.json()["results"][0]["record"]

    wrong = client.post("/api/posts/p2/comments/bulk/delete", json={"ids": [comment["id"]]})
    right = client.post("/api/posts/p1/comments/bulk/delete", json={"ids": [comment["id"]]})

    assert (comment["postId"], _codes(wrong), _codes(right)) == ("p1", [404], [200])


@pytest.mark.parametrize(
    "path, envelope",
    [
        ("/api/posts/bulk/create", {"items": [{"title": "m"}] * 4}),
        ("/api/posts/bulk/delete", {"ids": []}),
        ("/api/posts/bulk/delete", {"ids": ["a", "a"]}),
        ("/api/posts/bulk/update", {"ids": ["a"]}),
        ("/api/posts/bulk/delete", {"ids": ["a"], "extra": 1}),
    ],
)
def test_malformed_envelope_is_rejected_whole(client, accounts, path, envelope):
    assert client.post(path, json=envelope, auth=accounts["ann@x.io"][0]).status_code == 422


def test_missing_credentials_answer_the_whole_request(client):
    assert client.post("/api/posts/bulk/delete", json={"ids": [MISSING]}).status_code == 401
