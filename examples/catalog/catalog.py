from reader import decode_row
from writer import encode_row


def export_record(record):
    return encode_row(record["sku"], record["name"])


def import_record(line):
    sku, name = decode_row(line)
    return {"sku": sku, "name": name}
