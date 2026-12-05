from restmcp import serve

from trustrisk_mcp.product import PRODUCT
from trustrisk_mcp.settings import Settings


def main() -> None:
    serve(PRODUCT, Settings)


if __name__ == "__main__":
    main()
