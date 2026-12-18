from catalog import export_record, import_record


def test_export_key():
    assert export_record({"sku": " AbC ", "name": "Blue"}) == "abc:Blue"


def test_multiple_colons():
    assert import_record("sun:Large: red") == {"sku": "sun", "name": "Large: red"}


def test_basic_record():
    assert import_record("p:Pen") == {"sku": "p", "name": "Pen"}
