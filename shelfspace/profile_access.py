"""Application request admission while a profile snapshot or replacement is running."""

from threading import Condition


class ProfileAccess:
    def __init__(self):
        self.condition = Condition()
        self.readers = 0
        self.exclusive = False
        self.recovery_needed = False

    def acquire(self, exclusive):
        with self.condition:
            if self.recovery_needed or self.exclusive:
                return False
            if exclusive:
                self.exclusive = True
                if not self.condition.wait_for(lambda: self.readers == 0, timeout=20):
                    self.exclusive = False
                    return False
            else:
                self.readers += 1
            return True

    def release(self, exclusive):
        with self.condition:
            if exclusive:
                self.exclusive = False
            else:
                self.readers -= 1
                self.condition.notify_all()

