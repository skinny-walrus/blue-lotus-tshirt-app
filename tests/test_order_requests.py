import json
from pathlib import Path
import re
import smtplib
import sqlite3
from unittest.mock import patch

from app import create_app


def setup(tmp_path, **config):
    app=create_app({'TESTING':True,'SECRET_KEY':'test','ORDER_DATABASE':tmp_path/'orders.db','EXPORT_DIR':tmp_path/'exports','SMTP_HOST':'smtp.gmail.com','SMTP_USERNAME':'shop@example.com','SMTP_PASSWORD':'test-password','ORDER_EMAIL_FROM':'shop@example.com','ORDER_EMAIL_TO':'owner@example.com',**config})
    client=app.test_client()
    client.get('/checkout')
    token=client.get('/api/config').json['csrf_token']
    with client.session_transaction() as session:
        submission=session['order_request_id']
    payload={'submission_id':submission,'consent':True,'items':[{'breed':'Rescue Dog','color':'Ice Blue','size':'2XL','quantity':2,'unit_price_cents':1}], 'customer':{'name':'Test Customer','email':'test@example.com','phone':'312-555-0100','address1':'123 Test St','city':'Test City','state':'IL','postal_code':'60000','country':'US'}}
    return app,client,payload,{'X-CSRF-Token':token}


def test_email_request_price_idempotency_and_private_confirmation(tmp_path):
    app,client,payload,headers=setup(tmp_path)
    with patch('order_requests.send_order_email') as send:
        response=client.post('/api/checkout',json=payload,headers=headers)
        assert response.status_code==200
        assert send.call_args.args[-1]==7600
        assert client.post('/api/checkout',json=payload,headers=headers).status_code==200
        send.assert_called_once()
    url=response.json['checkout_url']
    page=client.get(url)
    assert b'No payment has been collected' in page.data
    assert page.headers['Cache-Control']=='no-store'
    assert app.test_client().get(url).status_code==404


def test_security_and_validation(tmp_path):
    app,client,payload,headers=setup(tmp_path)
    assert client.post('/api/checkout',json=payload).status_code==403
    for mutation in ({'consent':False},{'items':[None]},{'submission_id':'bad'},{'customer':{'name':'x'}},{'customer':payload['customer']|{'email':'x@example.com\nBcc:bad@example.com'}}):
        assert client.post('/api/checkout',json=payload|mutation,headers=headers).status_code==400
    for color in ('Pepper','Navy'):
        bad=payload|{'items':[payload['items'][0]|{'color':color}]}
        assert client.post('/api/checkout',json=bad,headers=headers).status_code==400


def test_unconfigured_does_not_store_customer(tmp_path):
    app,client,payload,headers=setup(tmp_path,SMTP_PASSWORD='')
    assert client.post('/api/checkout',json=payload,headers=headers).status_code==503
    with sqlite3.connect(app.config['ORDER_DATABASE']) as db:
        assert db.execute('SELECT count(*) FROM orders').fetchone()[0]==0


def test_mail_failure_not_reported_as_success_or_resent(tmp_path):
    app,client,payload,headers=setup(tmp_path)
    with patch('order_requests.send_order_email',side_effect=smtplib.SMTPException('failed')) as send:
        response=client.post('/api/checkout',json=payload,headers=headers)
        assert response.status_code==502
        assert client.post('/api/checkout',json=payload,headers=headers).status_code==409
        send.assert_called_once()


def test_google_transport_and_recipient(tmp_path):
    app,client,payload,headers=setup(tmp_path)
    with patch('order_requests.smtplib.SMTP') as smtp:
        connection=smtp.return_value.__enter__.return_value
        connection.send_message.return_value={}
        response=client.post('/api/checkout',json=payload,headers=headers)
        assert response.status_code==200
        connection.starttls.assert_called_once()
        connection.login.assert_called_once_with('shop@example.com','test-password')
        message=connection.send_message.call_args.args[0]
        assert message['To']=='owner@example.com'
        assert message['Reply-To']=='test@example.com'
        assert 'Ice Blue' in message.get_content()
        assert 'NO PAYMENT COLLECTED' in message.get_content()


def test_throttle(tmp_path):
    app,client,payload,headers=setup(tmp_path)
    with patch('order_requests.send_order_email'):
        assert client.post('/api/checkout',json=payload,headers=headers).status_code==200
        with client.session_transaction() as session:
            session['order_request_id']='a'*32
        payload['submission_id']='a'*32
        assert client.post('/api/checkout',json=payload,headers=headers).status_code==429


def test_required_phone_and_state_selection(tmp_path):
    app, client, payload, headers = setup(tmp_path)
    for fields in ({'phone': ''}, {'state': 'Not a state'}):
        bad = payload | {'customer': payload['customer'] | fields}
        assert client.post('/api/checkout', json=bad, headers=headers).status_code == 400
    page = client.get('/checkout').data
    assert b'Complete your order' in page
    assert b'<option value="IL">Illinois</option>' in page


def test_both_collections_share_checkout(tmp_path):
    from app import VIRTUE_ARTWORKS
    app, client, payload, headers = setup(tmp_path)
    payload['items'] += [dict(breed=name, color='Ivory', size='M', quantity=1, unit_price_cents=1) for name in VIRTUE_ARTWORKS]
    with patch('order_requests.smtplib.SMTP') as smtp:
        smtp.return_value.__enter__.return_value.send_message.return_value = {}
        response = client.post('/api/checkout', json=payload, headers=headers)
        assert response.status_code == 200
        message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0].get_content()
        for name in VIRTUE_ARTWORKS:
            assert name in message
        assert 'left chest' in message and '11 × 14 inches' in message
        assert f'{(7600 + 3500 * len(VIRTUE_ARTWORKS))/100:.2f}' in message
    assert b'href="/virtues/"' in client.get('/').data
    assert b'href="/"' in client.get('/virtues/').data
    for filename in VIRTUE_ARTWORKS.values():
        assert client.get('/static/' + filename).status_code == 200


def test_caps_share_checkout_and_enforce_options(tmp_path):
    app, client, payload, headers = setup(tmp_path)
    cap_products = [row for row in app.extensions["goods_products"].values() if row["category"] == "caps"]
    caps = [dict(breed=row["name"], color="Stone", size="One size fits all", quantity=1, unit_price_cents=1)
            for row in cap_products]
    for bad in (caps[0] | {'color': 'Gray'}, caps[0] | {'size': '2XL'}):
        assert client.post('/api/checkout', json=payload | {'items': [bad]}, headers=headers).status_code == 400
    payload['items'] += caps
    with patch('order_requests.send_order_email') as send:
        assert client.post('/api/checkout', json=payload, headers=headers).status_code == 200
        assert send.call_args.args[-1] == 14600
        for item in send.call_args.args[-2][-2:]:
            assert item['garment'] == 'Cap'
            assert item['unit_price_cents'] == 3500
            assert 'back_placement' not in item
    for row in cap_products:
        assert client.get('/static/' + row["image"]).status_code == 200


def test_mala_cart_and_order_use_configured_price_when_published(tmp_path):
    from app import _get_order

    _, client, payload, headers = setup(tmp_path)
    item = {"breed": "The Journey Mala Bracelet", "color": "As shown", "size": "One size",
            "quantity": 2, "unit_price_cents": 1}
    payload["items"] = [item]
    with patch("order_requests.send_order_email") as send:
        assert client.post("/api/checkout", json=payload, headers=headers).status_code == 400
        send.assert_not_called()

    catalog = json.loads((Path(__file__).resolve().parents[1] / "goods.json").read_text())
    mala = next(row for row in catalog["products"] if row["name"] == item["breed"])
    mala.update(price_cents=2450, published=True)
    path = tmp_path / "goods.json"
    path.write_text(json.dumps(catalog))
    paid_dir = tmp_path / "published"
    app, client, payload, headers = setup(paid_dir, GOODS_CATALOG_PATH=path)
    payload["items"] = [item]
    assert b'data-goods-name="The Journey Mala Bracelet"' in client.get("/goods").data
    assert b"$24.50" in client.get("/goods").data
    assert b'"The Journey Mala Bracelet": 2450' in client.get("/checkout").data
    with patch("order_requests.send_order_email") as send:
        response = client.post("/api/checkout", json=payload, headers=headers)
        assert response.status_code == 200
        assert send.call_args.args[-1] == 4900
    saved = _get_order(app.config["ORDER_DATABASE"], payload["submission_id"])
    assert saved["items"][0]["product_type"] == "bracelet"
    assert saved["items"][0]["collection"] == "Mindful Goods"
    receipt = client.get(response.json["checkout_url"]).data
    assert b"The Journey Mala Bracelet</strong>" in receipt
    assert b"The Journey Mala Bracelet Tee" not in receipt


def test_virtue_logo_style_is_priced_and_stored_with_the_order(tmp_path):
    from app import _get_order

    app, client, payload, headers = setup(tmp_path, EMBROIDERY_SURCHARGE_CENTS=625)
    item = {"breed": "Mettā Loving-kindness", "color": "Gray", "size": "2XL", "quantity": 2}
    payload["items"] = [item, item | {"logo_style": "embroidered", "unit_price_cents": 1}]
    assert client.get("/api/config").json["pricing"]["embroidery_surcharge_cents"] == 625
    for invalid in (item | {"logo_style": "other"}, item | {"logo_style": []},
                    payload["items"][1] | {"breed": "Rescue Dog"}):
        assert client.post("/api/checkout", json=payload | {"items": [invalid]}, headers=headers).status_code == 400

    with patch("order_requests.send_order_email") as send:
        assert client.post("/api/checkout", json=payload, headers=headers).status_code == 200
        items, total = send.call_args.args[-2:]
        assert [row["unit_price_cents"] for row in items] == [3800, 4425]
        assert "Embroidered Bhante Sujatha logo" in items[1]["front_placement"]
        assert total == 16450

    saved = _get_order(app.config["ORDER_DATABASE"], payload["submission_id"])
    assert [row["logo_style"] for row in saved["items"]] == ["printed", "embroidered"]
