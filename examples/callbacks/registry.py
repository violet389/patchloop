class Registry:
    def __init__(self):
        self.hooks = []

    def register(self, cb):
        self.hooks.append(cb)
