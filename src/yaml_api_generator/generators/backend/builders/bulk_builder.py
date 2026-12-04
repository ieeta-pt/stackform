"""Bulk route building for backend code generation."""

from yaml_api_generator.ir import IRDocument

from ..compile_context import BulkRouteDescriptor, RouteDescriptor


class BulkBuilder:
    """Builds the bulk route descriptors of a document, each over the descriptor of its source route."""

    def build_bulk_routes(
        self, document: IRDocument, routes: list[RouteDescriptor]
    ) -> list[BulkRouteDescriptor]:
        sources = {(route.method, route.path): route for route in routes}
        return [
            BulkRouteDescriptor(
                relative_path=source.relative(route.path),
                envelope_name=route.envelope_name,
                fields=route.fields,
                max=route.max,
                source=source,
            )
            for route in document.bulk_routes
            for source in (sources[(route.source.method, route.source.path)],)
        ]
