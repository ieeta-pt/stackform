from restmcp import Paging, Product, Resource

PRODUCT = Product(
    name='trustrisk',
    instructions="Risk register of the caller's organizations.\nStart from list_organizations, then read the risks and assets of one organization.\n",
    resources=(
        Resource(name='organizations', description='Organizations visible to the caller.', path='/orgs', item_path='/orgs/{id}', paging=Paging(strategy='offset', default=25, max=100)),
        Resource(name='risks', description='Risks of one organization the caller can see.', path='/orgs/{orgId}/risks', item_path='/orgs/{orgId}/risks/{id}', fallback_paths=('/orgs/{orgId}/my-risks',), paging=Paging(strategy='keyset', default=50, max=200), omit=frozenset({'internalNotes'})),
        Resource(name='assets', description='Assets visible to the caller.', path='/orgs/{orgId}/assets', item_path='/orgs/{orgId}/assets/{id}'),
        Resource(name='security_controls', description='Security controls visible to the caller.', path='/orgs/{orgId}/controls'),
    ),
)
