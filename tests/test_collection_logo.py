from jinja2 import meta

from test_app import make_client


def test_collection_pages_render_the_shared_header_logo(tmp_path):
    client = make_client(tmp_path)
    env = client.application.jinja_env
    expected = [
        ("/", "home.html"),
        ("/kindness/", "app.html"),
        ("/virtues/", "virtues.html"),
        ("/malas/", "goods.html" if "goods.html" in env.list_templates() else "malas.html"),
    ]
    for path, template in expected:
        source, _, _ = env.loader.get_source(env, template)
        assert "collection-logo.html" in meta.find_referenced_templates(env.parse(source))
        response = client.get(path, follow_redirects=True)
        assert response.status_code == 200
        assert response.data.count(b'class="collection-brand" href="/"') == 1
        if path == "/":
            assert b'srcset="/static/bhante-sujatha-logo-header.png 1x, /static/bhante-sujatha-logo-header@2x.png 2x"' in response.data
            assert client.get("/static/bhante-sujatha-logo-header@2x.png").mimetype == "image/png"
        else:
            assert b'src="/static/bhante-sujatha-logo.png" alt="Bhante Sujatha" width="108" height="58"' in response.data
