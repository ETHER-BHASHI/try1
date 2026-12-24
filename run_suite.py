"""Start everything:  python run_suite.py   ->  http://127.0.0.1:5000  (start window + dashboard, /es, /pr)."""
import sys
import threading
import webbrowser

from hub.wire import make_wsgi


def main(host="127.0.0.1", port=5000):
    from werkzeug.serving import run_simple
    wsgi, *_ = make_wsgi()
    print("=" * 66)
    print(f"  NKRC workbench  ->  http://{host}:{port}")
    print("  Expenditure Sanction: /es     Payment Release: /pr")
    print("  Press Ctrl+C here to stop.")
    print("=" * 66)
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    run_simple(host, port, wsgi, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
