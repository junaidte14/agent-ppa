
from threading import RLock
from uuid import UUID


# Coordinates turn resumption within this API process.
# This is not a distributed lock across multiple API workers.
_turn_locks: dict[UUID, RLock] = {}
_turn_locks_guard = RLock()


def get_turn_lock(turn_id: UUID) -> RLock:
    with _turn_locks_guard:
        if turn_id not in _turn_locks:
            _turn_locks[turn_id] = RLock()

        return _turn_locks[turn_id]
