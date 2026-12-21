import time
class Counter:
    def __init__(self): self.value = 0
    def increment(self):
        v = self.value
        time.sleep(0)
        self.value = v + 1
