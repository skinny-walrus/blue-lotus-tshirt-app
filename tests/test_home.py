from html.parser import HTMLParser

from test_app import make_client


class HomeMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.card_id = None
        self.cards = {}
        self.links = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "article":
            self.card_id = attrs.get("data-collection")
            if self.card_id:
                self.cards[self.card_id] = {}
        if tag == "a" and "href" in attrs:
            self.links[attrs["href"]] = attrs
            if self.card_id:
                self.cards[self.card_id]["href"] = attrs["href"]
        if tag == "img" and self.card_id:
            self.cards[self.card_id]["image"] = attrs

    def handle_endtag(self, tag):
        if tag == "article":
            self.card_id = None


def test_home_collection_cards_point_to_the_four_shops(tmp_path):
    client = make_client(tmp_path)
    page = client.get("/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert '<h1 id="home-title">Choose Loving Kindness</h1>' in html
    assert "with profits supporting Bhante Sujatha's charitable missions around the world." in html
    assert "A message from Bhante Sujatha" in html
    assert "href=\"#bhante-message\">Read Bhante's message</a>" in html
    assert 'id="bhante-message"' in html
    assert '<em>— Bhante Sujatha</em>' in html
    assert 'href="#story">Love In Action</a>' in html
    assert 'id="story"' in html
    for label in (
        "School supplies for children", "Nutritious food for expecting mothers",
        "Care for premature babies", "Clean water in Sri Lanka",
    ):
        assert f"<span>{label}</span>" in html
    assert "chanting three discourses for protection and healing" in html
    assert "Pothanegama School" in html
    assert "Bhante Sujatha smiling with his palms together" in html
    assert client.get("/static/bhante-sujatha-portrait.jpg").mimetype == "image/jpeg"
    assert "The more we get together, the happier we'll be" in html

    markup = HomeMarkup()
    markup.feed(html)
    classic_url = "https://www.wellhappypeaceful.me/collections/choose-loving-kindness-t-shirts-hoodies"
    assert {name: card["href"] for name, card in markup.cards.items()} == {
        "kindness": "/kindness/", "virtues": "/virtues/", "goods": "/goods", "classic": classic_url,
    }
    assert "Loving Kindness Classic" in html
    assert "Opens the original store in a new tab" in html
    assert markup.links[classic_url]["target"] == "_blank"
    assert markup.links[classic_url]["rel"] == "noopener"
    assert markup.cards["classic"]["image"]["src"] == "/static/loving-kindness-classic-enhanced.jpg"
    assert client.get("/static/loving-kindness-classic.png").mimetype == "image/png"
    assert markup.cards["virtues"]["image"]["src"].endswith("metta-loving-kindness-gray-back.jpg")
    for card in markup.cards.values():
        if card["href"].startswith("/"):
            assert client.get(card["href"]).status_code == 200
        image = card["image"]
        assert image["alt"] and image["loading"] == "lazy"
        assert client.get(image["src"]).status_code == 200


def test_home_links_match_the_current_store(tmp_path):
    markup = HomeMarkup()
    markup.feed(make_client(tmp_path).get("/").get_data(as_text=True))
    for href in (
        "http://www.bhantesujatha.org/",
        "http://www.bluelotustemple.org/",
        "http://www.sanathasuwaya.org/",
        "https://www.wellhappypeaceful.me/pages/contact-us",
        "https://www.facebook.com/bhante.sujatha",
        "https://www.instagram.com/bhantesujatha70/",
        "https://twitter.com/bhanteujatha",
    ):
        attrs = markup.links[href]
        assert attrs["target"] == "_blank"
        assert "noopener" in attrs["rel"].split()
