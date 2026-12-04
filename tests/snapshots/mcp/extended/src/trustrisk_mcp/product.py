from restmcp import BulkOp, Paging, Product, Resource

from trustrisk_mcp import trustrisk_ext

PRODUCT = Product(
    name='trustrisk',
    instructions="Risk register of the caller's organizations.\nStart from list_organizations, then read the risks and assets of one organization.\n",
    resources=(
        Resource(name='organizations', description='Organizations visible to the caller.', path='/orgs', item_path='/orgs/{id}', fallback_paths=(), paging=Paging(strategy='offset', default=25, max=100), omit=frozenset(), writes=()),
        Resource(name='risks', description='Risks of one organization the caller can see.', path='/orgs/{orgId}/risks', item_path='/orgs/{orgId}/risks/{id}', fallback_paths=('/orgs/{orgId}/my-risks',), paging=Paging(strategy='keyset', default=50, max=200), omit=frozenset({'internalNotes'}), writes=(BulkOp(op='update', path='/orgs/{orgId}/risks/bulk/update', fields=('status', 'ownerId'), max=100), BulkOp(op='delete', path='/orgs/{orgId}/risks/bulk/delete', fields=(), max=200))),
        Resource(name='assets', description='Assets visible to the caller.', path='/orgs/{orgId}/assets', item_path='/orgs/{orgId}/assets/{id}', fallback_paths=(), paging=None, omit=frozenset(), writes=(BulkOp(op='create', path='/orgs/{orgId}/assets/bulk/create', fields=(), max=50),)),
        Resource(name='security_controls', description='Security controls visible to the caller.', path='/orgs/{orgId}/controls', item_path=None, fallback_paths=(), paging=None, omit=frozenset(), writes=()),
        *trustrisk_ext.RESOURCES,
    ),
    tools=getattr(trustrisk_ext, "TOOLS", ()),
)
