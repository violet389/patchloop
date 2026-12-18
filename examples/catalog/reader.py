def decode_row(line):
    sku, name = line.split(":")
    return sku, name
