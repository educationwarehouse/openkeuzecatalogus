import typing as t

type AnyDict = dict[str, t.Any]
type AnyMapping = t.Mapping[str, t.Any]
type AnyMutableMapping = t.MutableMapping[str, t.Any]

type JsonPrimitive = str | int | float | bool | None
type JsonValue = JsonPrimitive | dict[str, "JsonValue"] | list["JsonValue"]
type JsonObject = dict[str, JsonValue]
