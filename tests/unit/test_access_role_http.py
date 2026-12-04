"""A long-form access rule's ``role:`` over real HTTP, in the dev server and the generated FastAPI app."""

import pytest

from tests.unit.support.live_apps import SERVERS, serve, write_spec

SPEC = """
version: "0.3"
api:
  basePath: /api
  operations:
    auth: { register: true }
{datastore}
entities:
  staff:
    type: auth
    auth: { identifier: email, via: password }
    roles: { values: [root, admin, moderator], default: admin, hierarchy: { admin: [moderator] } }
    fields:
      id: { type: id }
      email: { type: string, required: true, unique: true }
  note:
    fields:
      id: { type: id }
      title: { type: string }
repositories:
  staff: { entity: staff }
  notes: { entity: note }
services:
  staff: { repository: staff }
  notes: { repository: notes }
controllers:
  staff:
    service: staff
    base_path: /staff
    access: staff:root
    operations:
      register: { access: public }
  notes:
    service: notes
    base_path: /notes
    access: staff:*
    operations:
      get:
        access:
          - given: { principal: identity:staff, note: notes }
            role: moderator
            when: note.title equals 'open'
      delete:
        access:
          - given: { principal: identity:staff }
            role: root
"""

ADMIN = ("admin@x.io", "pw")


@pytest.fixture(scope="module", params=SERVERS, ids=lambda server: server.name)
def client(request, tmp_path_factory):
    with serve(request.param, write_spec(tmp_path_factory.mktemp(request.param.name), SPEC)) as client:
        client.post("/api/staff/register", json={"email": ADMIN[0], "password": ADMIN[1]}).raise_for_status()
        yield client


def note(client, title: str) -> str:
    return client.post("/api/notes", json={"title": title}, auth=ADMIN).raise_for_status().json()["id"]


def test_an_included_role_and_a_holding_condition_admit(client):
    assert client.get(f"/api/notes/{note(client, 'open')}", auth=ADMIN).status_code == 200


def test_the_condition_still_applies_to_a_holder_of_the_role(client):
    assert client.get(f"/api/notes/{note(client, 'closed')}", auth=ADMIN).status_code == 403


def test_a_role_the_principal_does_not_hold_refuses(client):
    assert client.delete(f"/api/notes/{note(client, 'open')}", auth=ADMIN).status_code == 403
