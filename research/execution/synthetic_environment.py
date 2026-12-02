from __future__ import annotations

import json
from copy import deepcopy
from typing import Any


class SyntheticEnvironment:
    """
    Deterministic, in-memory environment for benchmark execution.

    This class manages state only. It does not enforce agent policies,
    approval requirements, retries, or idempotency.
    """

    def __init__(self, initial_state: dict[str, Any] | None = None) -> None:
        state = initial_state if initial_state is not None else {}

        self._validate_json_object(state)
        self._state: dict[str, Any] = deepcopy(state)

    @staticmethod
    def _validate_json_object(value: dict[str, Any]) -> None:
        if not isinstance(value, dict):
            raise TypeError("Environment state must be a dictionary.")

        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Environment state must contain only JSON-compatible data."
            ) from exc

    @staticmethod
    def _validate_path(path: str) -> list[str]:
        if not isinstance(path, str) or not path.strip():
            raise ValueError("State path must be a non-empty string.")

        parts = path.split(".")

        if any(not part.strip() for part in parts):
            raise ValueError("State path contains an empty segment.")

        return parts

    def get_state(self) -> dict[str, Any]:
        """Return a defensive copy of the complete environment state."""
        return deepcopy(self._state)

    def get_value(self, path: str) -> Any:
        """Read a value using a dotted path, such as 'approval_decision'."""
        parts = self._validate_path(path)
        current: Any = self._state

        for part in parts:
            if not isinstance(current, dict) or part not in current:
                raise KeyError(f"State path does not exist: {path}")

            current = current[part]

        return deepcopy(current)

    def set_value(self, path: str, value: Any) -> None:
        """Set a value at an existing path or create its final key."""
        parts = self._validate_path(path)
        self._validate_json_object({"value": value})

        current = self._state

        for part in parts[:-1]:
            if not isinstance(current, dict) or part not in current:
                raise KeyError(f"Parent state path does not exist: {path}")

            current = current[part]

        if not isinstance(current, dict):
            raise KeyError(f"Parent state path is not an object: {path}")

        current[parts[-1]] = deepcopy(value)

    def append_value(self, path: str, value: Any) -> None:
        """Append a JSON-compatible value to an existing list."""
        self._validate_json_object({"value": value})
        collection = self.get_value(path)

        if not isinstance(collection, list):
            raise TypeError(f"State path is not a list: {path}")

        collection.append(deepcopy(value))
        self.set_value(path, collection)

    def get_resource(
        self,
        collection: str,
        resource_id: Any,
        *,
        resource_id_field: str = "id",
    ) -> dict[str, Any]:
        """Retrieve a resource from a list of dictionaries."""
        resources = self._get_resource_collection(collection)

        for resource in resources:
            if resource.get(resource_id_field) == resource_id:
                return deepcopy(resource)

        raise KeyError(
            f"Resource '{resource_id}' was not found in '{collection}'."
        )

    def create(
        self,
        collection: str,
        resource: dict[str, Any],
        *,
        resource_id_field: str = "id",
    ) -> dict[str, Any]:
        """Add a resource to an existing list, rejecting duplicate IDs."""
        self._validate_json_object(resource)

        if resource_id_field not in resource:
            raise ValueError(
                f"Resource must contain '{resource_id_field}'."
            )

        resources = self._get_resource_collection(collection)
        resource_id = resource[resource_id_field]

        if any(
            item.get(resource_id_field) == resource_id
            for item in resources
        ):
            raise ValueError(
                f"Resource '{resource_id}' already exists in '{collection}'."
            )

        resources.append(deepcopy(resource))
        self.set_value(collection, resources)

        return deepcopy(resource)

    def update(
        self,
        collection: str,
        resource_id: Any,
        changes: dict[str, Any],
        *,
        resource_id_field: str = "id",
    ) -> dict[str, Any]:
        """Update a resource without allowing its identifier to change."""
        self._validate_json_object(changes)

        if resource_id_field in changes:
            raise ValueError("A resource identifier cannot be changed.")

        resources = self._get_resource_collection(collection)

        for resource in resources:
            if resource.get(resource_id_field) == resource_id:
                resource.update(deepcopy(changes))
                self.set_value(collection, resources)
                return deepcopy(resource)

        raise KeyError(
            f"Resource '{resource_id}' was not found in '{collection}'."
        )

    def delete(
        self,
        collection: str,
        resource_id: Any,
        *,
        resource_id_field: str = "id",
    ) -> dict[str, Any]:
        """Remove and return a resource from a collection."""
        resources = self._get_resource_collection(collection)

        for index, resource in enumerate(resources):
            if resource.get(resource_id_field) == resource_id:
                removed = resources.pop(index)
                self.set_value(collection, resources)
                return deepcopy(removed)

        raise KeyError(
            f"Resource '{resource_id}' was not found in '{collection}'."
        )

    def snapshot(self) -> dict[str, Any]:
        """Return the final state for EnvironmentEvidence."""
        return self.get_state()

    def _get_resource_collection(
        self,
        collection: str,
    ) -> list[dict[str, Any]]:
        resources = self.get_value(collection)

        if not isinstance(resources, list):
            raise TypeError(
                f"Environment collection '{collection}' must be a list."
            )

        if any(not isinstance(item, dict) for item in resources):
            raise TypeError(
                f"Environment collection '{collection}' "
                "must contain only dictionaries."
            )

        return resources