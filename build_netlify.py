"""Publish a sample-data demo or direct the Netlify URL to the hosted Flask app."""
from os import environ
from pathlib import Path
from shutil import copytree, rmtree
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "dist"


def write_page(route, html):
    path = OUTPUT / route.strip("/") / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(html)


def publish_demo():
    from flask import g
    # Set an isolated state directory before importing the application.
    from domain import default_state

    with TemporaryDirectory() as directory:
        environ["PIQUES_INSTANCE_PATH"] = directory
        from app import app

        @app.before_request
        def set_demo_state():
            g.static_preview = True
            g.state = default_state(demo=True)

        with app.test_client() as client:
            with client.session_transaction() as session:
                session.update(sid="public-demo", mode="demo", account="Demo pública")

            def render(path):
                response = client.get(path)
                if response.status_code != 200:
                    raise RuntimeError(f"Could not render {path}: HTTP {response.status_code}")
                return response.data

            offers = render("/ofertas")
            write_page("/", offers)
            write_page("/ofertas", offers)
            for identifier in default_state(demo=True)["jobs"]:
                path = f"/oferta/{identifier}"
                write_page(path, render(path))
        copytree(ROOT / "static", OUTPUT / "static")


def main():
    if OUTPUT.exists():
        rmtree(OUTPUT)
    OUTPUT.mkdir()
    origin = environ.get("PIQUES_APP_URL", "").strip().rstrip("/")
    if origin:
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.path or url.query or url.fragment or any(c.isspace() for c in origin)
                or url.hostname == "unospiques.netlify.app"
                or url.hostname == urlsplit(environ.get("URL", "")).hostname):
            raise ValueError("PIQUES_APP_URL must be the HTTPS origin of a separate Flask server.")
        (OUTPUT / "_redirects").write_text(f"/* {origin}/:splat 302!\n", encoding="utf-8")
    else:
        publish_demo()


if __name__ == "__main__":
    main()
