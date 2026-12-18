import pytest
from catalog import export_record, import_record


@pytest.mark.parametrize(
    "sku, name", [("  Straße ", " A:B:C "), ("aBc", ""), ("Z9", ":")]
)
def test_wire_format(sku, name):
    key = sku.strip().casefold()
    wire = export_record({"sku": sku, "name": name})
    assert wire == key + ":" + name
    assert import_record(wire) == {"sku": key, "name": name}
    assert import_record(sku + ":" + name) == {"sku": key, "name": name}


def test_reject_invalid_row():
    with pytest.raises(ValueError):
        import_record("missing delimiter")
