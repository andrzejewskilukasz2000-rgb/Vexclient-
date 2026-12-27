import sys
import traceback
from pathlib import Path


def self_test() -> int:
    """Tworzy okno, przechodzi po zakładkach i kończy pracę (używane w GitHub Actions)."""
    try:
        from vexclient.app import VexApp

        app = VexApp(online=False)
        for name in app.pages:
            app.show_page(name)
            app.update()
        app.destroy()
        return 0
    except Exception:
        Path("self-test-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        return 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    from vexclient.app import VexApp

    VexApp().mainloop()
