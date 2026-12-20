"""HazardStore over one DynamoDB table (STACK-LOCAL §4.2): the same pk/sk strings and item shapes as `SqliteStore`.

- float <-> Decimal conversion happens in ONE place: `to_dynamo` / `from_dynamo` below. NaN and +-inf are refused
  with `ValueError` (SQLite's `json.dumps(allow_nan=False)` refuses them the same way).
- DynamoDB stores numbers without a type: a float with an integral value (2.0) comes back as the int 2. Python
  equality is unchanged (2 == 2.0); JSON text of such a value differs ("2" vs "2.0"), so a pack built from DynamoDB
  can have a different `version` hash than one built from SQLite with equal numbers. `make parity` compares numbers,
  not JSON text (docs/LEARNINGS.md).
- `put(if_absent)` and `update(expected_version)` are conditional writes, the twins of SQLite's INSERT OR IGNORE and
  version check. `update` merges `set_` into the item (creating it if absent) and bumps `version` (missing = 0).
- Every read is strongly consistent: the pipeline reads its own writes step to step.
- `scan_prefix` is a paginated Scan with `begins_with(pk)`; `query` is paginated. Results are sorted by (pk, sk), as
  SQLite's ORDER BY returns them.
"""
from __future__ import annotations

import math
from decimal import Decimal

from sba.ports import ConflictError


def to_dynamo(v):
    """A JSON-like value -> the value boto3 writes (floats become Decimal). Refuses NaN/inf."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ValueError(f"non-finite number {v!r} cannot be stored")
        return Decimal(repr(v))  # shortest repr: float(Decimal(repr(x))) == x exactly
    if isinstance(v, Decimal):
        if not v.is_finite():
            raise ValueError(f"non-finite number {v!r} cannot be stored")
        return v
    if isinstance(v, dict):
        return {str(k): to_dynamo(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [to_dynamo(x) for x in v]
    if hasattr(v, "item") and not isinstance(v, (bytes, bytearray)):  # numpy scalar
        return to_dynamo(v.item())
    raise TypeError(f"cannot store {type(v).__name__} in the hazard store")


def from_dynamo(v):
    """The value boto3 read -> plain JSON types (Decimal becomes int when integral, else float)."""
    if isinstance(v, Decimal):
        if v == v.to_integral_value():
            return int(v)
        return float(v)
    if isinstance(v, dict):
        return {k: from_dynamo(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [from_dynamo(x) for x in v]
    if isinstance(v, (set, frozenset)):  # never written by this adapter; read defensively
        return sorted(from_dynamo(x) for x in v)
    return v


def _sorted(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda it: (it["pk"], it["sk"]))


class DynamoStore:
    def __init__(self, table_name: str, region: str | None = None, resource=None):
        if not table_name:
            raise ValueError("DynamoStore needs a table name (SBA_TABLE)")
        if resource is None:
            import boto3

            resource = boto3.resource("dynamodb", region_name=region)
        self.table = resource.Table(table_name)

    @staticmethod
    def _is_condition_failed(e) -> bool:
        return e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"

    def get(self, pk: str, sk: str) -> dict | None:
        r = self.table.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=True)
        it = r.get("Item")
        return from_dynamo(it) if it is not None else None

    def _paged(self, op, **kw) -> list[dict]:
        out = []
        while True:
            r = op(**kw)
            out.extend(from_dynamo(it) for it in r.get("Items") or [])
            lek = r.get("LastEvaluatedKey")
            if not lek:
                return out
            kw["ExclusiveStartKey"] = lek

    def query(self, pk: str, sk_prefix: str = "") -> list[dict]:
        if sk_prefix:
            kw = {"KeyConditionExpression": "#pk = :pk AND begins_with(#sk, :p)",
                  "ExpressionAttributeNames": {"#pk": "pk", "#sk": "sk"},
                  "ExpressionAttributeValues": {":pk": pk, ":p": sk_prefix}}
        else:
            kw = {"KeyConditionExpression": "#pk = :pk", "ExpressionAttributeNames": {"#pk": "pk"},
                  "ExpressionAttributeValues": {":pk": pk}}
        return _sorted(self._paged(self.table.query, ConsistentRead=True, **kw))

    def scan_prefix(self, pk_prefix: str) -> list[dict]:
        kw = {"ConsistentRead": True}
        if pk_prefix:
            kw.update(FilterExpression="begins_with(#pk, :p)", ExpressionAttributeNames={"#pk": "pk"},
                      ExpressionAttributeValues={":p": pk_prefix})
        return _sorted(self._paged(self.table.scan, **kw))

    def put(self, item: dict, if_absent: bool = False) -> bool:
        """Write the item. With if_absent, returns False (and writes nothing) when it already exists."""
        from botocore.exceptions import ClientError

        it = to_dynamo(dict(item))
        if not if_absent:
            self.table.put_item(Item=it)
            return True
        try:
            self.table.put_item(Item=it, ConditionExpression="attribute_not_exists(#pk)",
                                ExpressionAttributeNames={"#pk": "pk"})
            return True
        except ClientError as e:
            if self._is_condition_failed(e):
                return False
            raise

    def update(self, pk: str, sk: str, set_: dict, expected_version: int | None = None) -> dict:
        """Merge `set_` into the item (creating it if absent), bump `version`. Raises ConflictError on a version
        mismatch (a missing item, or one without `version`, has version 0)."""
        from botocore.exceptions import ClientError

        names = {"#version": "version"}
        values = {":zero": 0, ":one": 1}
        parts = []
        for i, (k, v) in enumerate((k, v) for k, v in set_.items() if k not in ("pk", "sk", "version")):
            names[f"#a{i}"] = k
            values[f":v{i}"] = to_dynamo(v)
            parts.append(f"#a{i} = :v{i}")
        parts.append("#version = if_not_exists(#version, :zero) + :one")
        kw = {"Key": {"pk": pk, "sk": sk}, "UpdateExpression": "SET " + ", ".join(parts),
              "ExpressionAttributeNames": names, "ExpressionAttributeValues": values, "ReturnValues": "ALL_NEW"}
        if expected_version is not None:
            ev = int(expected_version)
            if ev == 0:
                kw["ConditionExpression"] = "attribute_not_exists(#version) OR #version = :zero"
            else:
                values[":ev"] = ev
                kw["ConditionExpression"] = "#version = :ev"
        try:
            r = self.table.update_item(**kw)
        except ClientError as e:
            if self._is_condition_failed(e):
                cur = self.get(pk, sk) or {}
                raise ConflictError(f"{pk}/{sk}: expected version {expected_version}, "
                                    f"found {int(cur.get('version') or 0)}") from None
            raise
        return from_dynamo(r["Attributes"])

    def delete(self, pk: str, sk: str) -> None:
        self.table.delete_item(Key={"pk": pk, "sk": sk})

    def close(self) -> None:
        pass
