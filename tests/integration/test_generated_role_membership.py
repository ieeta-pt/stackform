import subprocess
import sys
import textwrap

import pytest

from yaml_api_generator.generators.backend.context_builder import build_context
from yaml_api_generator.generators.backend.fastapi.generator import FastAPIGenerator
from yaml_api_generator.parsers.yaml_parser import ConfigErrors, load_and_generate_ir

_SPEC = """
version: "0.3"
api:
  basePath: /api
mongo:
  uri: mongodb://localhost:27017
  database: testdb
entities:
  user:
    type: auth
    auth: { identifier: email, via: password }
    fields:
      id: { type: id }
      email: { type: string }
      organizationId: { type: string }
  report:
    fields:
      id: { type: id }
      organizationId: { type: string }
      title: { type: string }
repositories:
  users: { entity: user }
  reports: { entity: report }
services:
  reports: { repository: reports }
controllers:
  reports:
    base_path: /reports
    routes:
      list:
        service: reports
        method: GET
        path: ""
        access:
          - given:
              user: identity:user
              target: reports
            when:
              - "'org-admin' in user.roles"
              - target.organizationId equals user.record.organizationId
      get:
        service: reports
        method: GET
        path: /{id}
        access:
          - given:
              user: identity:user
              target: reports
            when:
              - "'org-admin' in user.roles"
              - target.organizationId equals user.record.organizationId
"""


def _generate(tmp_path):
    spec_path = tmp_path / "membership.yaml"
    spec_path.write_text(_SPEC)
    try:
        context = build_context(load_and_generate_ir(spec_path).ir)
    except ConfigErrors as exc:
        pytest.fail("\n".join(f"{error.code}: {error.message}" for error in exc.errors))
    output = tmp_path / "fastapi"
    FastAPIGenerator().generate(context, output)
    return output


def test_generated_fastapi_requires_role_membership_and_record_condition(tmp_path):
    output = _generate(tmp_path)
    script = textwrap.dedent(
        f"""
        import os
        import sys

        os.environ["JWT_SECRET"] = "test-secret-at-least-thirty-two-bytes"
        sys.path.insert(0, {str(output)!r})

        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from dependencies.auth import require_principal
        from dependencies.services import get_reports_service
        from routes.reports import router

        ROWS = [
            {{"id": "r1", "organizationId": "o1", "title": "mine"}},
            {{"id": "r2", "organizationId": "o2", "title": "other"}},
        ]

        class Reports:
            async def list(self, primitives, predicate):
                return [row for row in ROWS if predicate.matches(row)]

            async def get(self, record_id):
                return next((row for row in ROWS if row["id"] == record_id), None)

        principal = {{}}

        async def current_principal():
            return principal

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[require_principal] = current_principal
        app.dependency_overrides[get_reports_service] = Reports
        client = TestClient(app)

        def sign_in(roles, organization="o1"):
            principal.clear()
            principal.update({{
                "sub": "u1",
                "identity_collection": "users",
                "roles": roles,
                "record": {{"organizationId": organization}},
            }})

        sign_in(["offline_access", "org-admin"])
        response = client.get("/reports")
        assert response.status_code == 200, response.text
        assert [row["id"] for row in response.json()] == ["r1"]
        assert client.get("/reports/r1").status_code == 200
        assert client.get("/reports/r2").status_code == 403

        sign_in(["offline_access"])
        assert client.get("/reports").status_code == 403
        assert client.get("/reports/r1").status_code == 403

        sign_in(["org-admin"], organization="o3")
        response = client.get("/reports")
        assert response.status_code == 200, response.text
        assert response.json() == []
        """
    )

    subprocess.run([sys.executable, "-c", script], check=True)
