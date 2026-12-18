"""Entry point bot Discord: jalankan logika dari core.app."""

import asyncio

from core.app import main

if __name__ == "__main__":
    asyncio.run(main())
