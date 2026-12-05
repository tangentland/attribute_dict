"""Unit tests for attribute_dict module."""

import json
import os
import tempfile
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from attribute_dict import (
    AD,
    CAD,
    ConsulAD,
    Attribute_Dict_Exception,
    Attribute_Dict_Error,
    JSONEncoder,
    _recursive_repr,
    _to_x,
    basestring,
    escape_chars,
    get_hash,
    get_hash_int,
    json_safe,
    to_AD,
    to_CAD,
    to_DICT,
)


# ---------------------------------------------------------------------------
# Helper / utility function tests
# ---------------------------------------------------------------------------

class TestBasestring:
    def test_str_is_basestring(self):
        assert isinstance("hello", basestring)

    def test_bytes_is_basestring(self):
        assert isinstance(b"hello", basestring)

    def test_int_is_not_basestring(self):
        assert not isinstance(42, basestring)

    def test_list_is_not_basestring(self):
        assert not isinstance([], basestring)


class TestRecursiveRepr:
    def test_string(self):
        assert _recursive_repr("abc") == "abc"

    def test_bytes(self):
        assert _recursive_repr(b"abc") == "b'abc'"

    def test_int(self):
        assert _recursive_repr(42) == "42"

    def test_list(self):
        assert _recursive_repr([1, 2]) == "[1, 2]"

    def test_dict_sorted_keys(self):
        result = _recursive_repr({"b": 2, "a": 1})
        assert result == "{a: 1, b: 2}"

    def test_nested_dict(self):
        d = AD({"x": {"y": 1}})
        result = _recursive_repr(d)
        assert "x" in result and "y" in result

    def test_nested_list_in_dict(self):
        result = _recursive_repr({"a": [1, 2]})
        assert result == "{a: [1, 2]}"


class TestGetHash:
    def test_deterministic(self):
        d = {"b": 2, "a": 1}
        assert get_hash(d) == get_hash(d)

    def test_same_content_same_hash(self):
        assert get_hash({"a": 1, "b": 2}) == get_hash({"b": 2, "a": 1})

    def test_different_content_different_hash(self):
        assert get_hash({"a": 1}) != get_hash({"a": 2})

    def test_returns_hex_string(self):
        h = get_hash("test")
        assert len(h) == 32
        int(h, 16)  # should not raise


class TestGetHashInt:
    def test_returns_int(self):
        assert isinstance(get_hash_int("test"), int)

    def test_matches_hash(self):
        assert get_hash_int("test") == int(get_hash("test"), 16)


class TestEscapeChars:
    def test_escape_single_char(self):
        assert escape_chars("a.b", ".") == r"a\.b"

    def test_escape_backslash_first(self):
        result = escape_chars("a\\b.c", ["\\", "."])
        assert result == "a\\\\b\\.c"

    def test_no_chars_to_escape(self):
        assert escape_chars("hello", []) == "hello"

    def test_coerces_to_str(self):
        assert escape_chars(123, []) == "123"


class TestJSONEncoder:
    def test_datetime(self):
        dt = datetime(2024, 1, 1, tzinfo=timezone.utc)
        result = json.dumps(dt, cls=JSONEncoder)
        assert str(dt.timestamp()) in result

    def test_bytes(self):
        result = json.dumps(b"hello", cls=JSONEncoder)
        assert "hello" in result

    def test_object_with_toJSON(self):
        class Obj:
            def toJSON(self):
                return {"key": "value"}
        result = json.loads(json.dumps(Obj(), cls=JSONEncoder))
        assert result == {"key": "value"}

    def test_object_with_jstr(self):
        class Obj:
            def jstr(self):
                return "custom"
        result = json.loads(json.dumps(Obj(), cls=JSONEncoder))
        assert result == "custom"

    def test_fallback(self):
        # set is not JSON serializable, should fall back gracefully
        result = json.dumps({1, 2}, cls=JSONEncoder)
        assert isinstance(result, str)


class TestJsonSafe:
    def test_basic_dict(self):
        result = json_safe({"a": 1})
        parsed = json.loads(result)
        assert parsed == {"a": 1}

    def test_sorted_keys(self):
        result = json_safe({"b": 2, "a": 1})
        assert result.index('"a"') < result.index('"b"')


# ---------------------------------------------------------------------------
# Conversion utilities
# ---------------------------------------------------------------------------

class TestToX:
    def test_to_ad(self):
        result = _to_x({"a": {"b": 1}}, tgt=AD)
        assert isinstance(result, AD)
        assert isinstance(result["a"], AD)

    def test_to_dict(self):
        ad = AD({"a": {"b": 1}, "l": [{"c": 2}]})
        result = _to_x(ad, tgt=dict)
        assert type(result) is dict
        assert type(result["a"]) is dict
        assert type(result["l"][0]) is dict
        assert result == {"a": {"b": 1}, "l": [{"c": 2}]}
        # Converting a plain dict to dict returns it unchanged
        plain = {"a": {"b": 1}}
        assert _to_x(plain, tgt=dict) is plain

    def test_list_conversion(self):
        result = _to_x([{"a": 1}], tgt=AD)
        assert isinstance(result, list)
        assert isinstance(result[0], AD)

    def test_bytes_decoded(self):
        assert _to_x(b"hello", tgt=AD) == "hello"

    def test_scalar_passthrough(self):
        assert _to_x(42, tgt=AD) == 42

    def test_already_target_type(self):
        ad = AD({"a": 1})
        assert _to_x(ad, tgt=AD) is ad


class TestModuleLevelConverters:
    def test_to_AD(self):
        result = to_AD({"a": 1})
        assert isinstance(result, AD)

    def test_to_CAD(self):
        result = to_CAD({"a": 1})
        assert isinstance(result, CAD)

    def test_to_DICT(self):
        ad = AD({"a": {"b": 1}})
        result = to_DICT(ad)
        assert type(result) is dict
        assert type(result["a"]) is dict

    def test_to_AD_keeps_CAD(self):
        c = CAD({"a": 1})
        assert to_AD(c) is c

    def test_ConsulAD_is_CAD(self):
        assert ConsulAD is CAD


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class TestExceptions:
    def test_exception_message(self):
        exc = Attribute_Dict_Exception("boom")
        assert exc.message == "boom"
        assert exc.payload is None

    def test_exception_to_dict(self):
        exc = Attribute_Dict_Exception("boom", payload=[("code", 42)])
        d = exc.to_dict()
        assert d["message"] == "boom"
        assert d["code"] == 42

    def test_error_is_exception_subclass(self):
        assert issubclass(Attribute_Dict_Error, Attribute_Dict_Exception)


# ---------------------------------------------------------------------------
# AD class tests
# ---------------------------------------------------------------------------

class TestADInit:
    def test_empty(self):
        d = AD()
        assert len(d) == 0

    def test_from_dict(self):
        d = AD({"a": 1, "b": 2})
        assert d.a == 1
        assert d.b == 2

    def test_from_kwargs(self):
        d = AD(x=10, y=20)
        assert d.x == 10

    def test_from_dict_and_kwargs(self):
        d = AD({"a": 1}, b=2)
        assert d.a == 1
        assert d.b == 2

    def test_nested_dict_becomes_ad(self):
        d = AD({"a": {"b": 1}})
        assert isinstance(d.a, AD)
        assert d.a.b == 1

    def test_from_list_of_tuples(self):
        d = AD([("a", 1), ("b", 2)])
        assert d.a == 1
        assert d.b == 2


class TestADGetSet:
    def test_setattr_getattr(self):
        d = AD()
        d.foo = "bar"
        assert d.foo == "bar"

    def test_setitem_getitem(self):
        d = AD()
        d["foo"] = "bar"
        assert d["foo"] == "bar"

    def test_dot_notation_set(self):
        d = AD()
        d["a.b.c"] = 42
        assert d["a"]["b"]["c"] == 42

    def test_dot_notation_get(self):
        d = AD({"a": {"b": {"c": 42}}})
        assert d["a.b.c"] == 42

    def test_attr_chain_get(self):
        d = AD({"a": {"b": {"c": 42}}})
        assert d.a.b.c == 42

    def test_getattr_missing_raises(self):
        d = AD()
        with pytest.raises(AttributeError):
            _ = d.nonexistent

    def test_getitem_missing_raises(self):
        d = AD()
        with pytest.raises(KeyError):
            _ = d["nonexistent"]

    def test_bytes_key(self):
        d = AD()
        d[b"key"] = "value"
        assert d["key"] == "value"

    def test_set_creates_intermediate_nodes(self):
        d = AD()
        d["x.y.z"] = 1
        assert isinstance(d["x"], AD)
        assert isinstance(d["x.y"], AD)

    def test_set_over_plain_dict(self):
        d = AD()
        dict.__setitem__(d, "a", {"b": 1})  # bypass AD __setitem__
        d["a.c"] = 2
        assert d["a.c"] == 2
        assert isinstance(d["a"], AD)


class TestADMissingPath:
    """Item reads are plain dict lookups; only misses reach __missing__."""

    def test_getitem_is_dicts(self):
        # Overriding __getitem__ would put a Python call on every read.
        assert AD.__getitem__ is dict.__getitem__
        assert CAD.__getitem__ is dict.__getitem__

    def test_non_str_keys(self):
        d = AD({"1": "one", "a": {"b": 2}})
        assert d[1] == "one"
        assert d[b"a.b"] == 2
        with pytest.raises(KeyError):
            _ = d[2]
        with pytest.raises(KeyError):
            _ = d[b"missing"]

    @pytest.mark.parametrize("key", ["a..b", "a.", ".a", "a.missing", "s.x", "l.0", "a.b.c"])
    def test_bad_paths_raise_keyerror(self, key):
        d = AD({"a": {"b": 1}, "s": 5, "l": [{"x": 1}]})
        with pytest.raises(KeyError):
            _ = d[key]

    def test_getattr_paths(self):
        d = AD({"a": {"b": 1}})
        assert getattr(d, "a.b") == 1
        assert getattr(d, "a.missing", 7) == 7
        assert not hasattr(d, "zz")
        with pytest.raises(AttributeError):
            _ = d.zz

    def test_setattr_converts_dicts(self):
        d = AD()
        d.n = {"p": {"q": 1}}
        assert type(d.n) is AD
        assert type(d.n.p) is AD

    def test_dotted_set_keeps_existing_node(self):
        d = AD({"a": {"b": 1}})
        node = d.a
        d["a.c"] = 2
        assert d.a is node
        assert d.as_dict() == {"a": {"b": 1, "c": 2}}

    def test_dotted_set_replaces_scalar(self):
        d = AD({"s": 5})
        d["s.x"] = 1
        assert d.as_dict() == {"s": {"x": 1}}

    def test_cad_child_in_ad(self):
        seen = []
        c = CAD({"svc": {"db": {"host": "h"}}})
        c.register_callback(lambda k, v: seen.append((k, v)), "x/y")
        d = AD()
        d["k"] = c
        assert d.k is c
        assert d["k.svc/db/host"] == "h"
        d["k.x.y"] = 1
        assert seen == [("x.y", 1)]


class TestADContains:
    def test_top_level(self):
        d = AD({"a": 1})
        assert "a" in d
        assert "b" not in d

    def test_nested_dot(self):
        d = AD({"a": {"b": 1}})
        assert "a.b" in d

    def test_nested_missing(self):
        d = AD({"a": {"b": 1}})
        assert "a.c" not in d

    def test_has_key(self):
        d = AD({"a": 1})
        assert d.has_key("a")

    def test_bytes_key(self):
        d = AD({"key": 1})
        assert b"key" in d


class TestADDelete:
    def test_delitem(self):
        d = AD({"a": 1, "b": 2})
        del d["a"]
        assert "a" not in d

    def test_delattr(self):
        d = AD({"a": 1})
        del d.a  # noqa: E275 (intentional)
        assert "a" not in d

    def test_del_nested(self):
        d = AD({"a": {"b": 1, "c": 2}})
        del d["a.b"]
        assert "a.b" not in d
        assert "a.c" in d

    def test_del_missing_no_error(self):
        d = AD({"a": 1})
        del d["nonexistent"]  # should not raise

    def test_delattr_missing_no_error(self):
        # __delitem__ silently catches KeyError, so delattr on missing key does not raise
        d = AD()
        del d.nonexistent  # should not raise

    def test_delete_method(self):
        d = AD({"a": 1})
        d.delete("a")
        assert "a" not in d

    def test_delete_keys(self):
        d = AD({"a": 1, "b": 2, "c": 3})
        d.delete_keys(["a", "c"])
        assert list(d.keys()) == ["b"]


class TestADCopy:
    def test_deepcopy(self):
        d = AD({"a": {"b": 1}})
        c = d.__deepcopy__()
        c["a.b"] = 99
        assert d["a.b"] == 1  # original unchanged

    def test_copy_alias(self):
        d = AD({"a": 1})
        # Both return deep copies with same contents
        assert d.copy() == d.__deepcopy__()


class TestADAdd:
    def test_add(self):
        a = AD({"x": 1})
        b = AD({"y": 2})
        c = a + b
        assert c.x == 1
        assert c.y == 2
        assert "y" not in a  # original unchanged


class TestADIAdd:
    def test_iadd_keeps_object(self):
        a = AD({"x": 1})
        orig = a
        a += AD({"y": 2})
        assert a is orig
        assert a.x == 1
        assert a.y == 2


class TestADMetaLifetime:
    def test_meta_dropped_on_gc(self, tmp_path):
        import gc
        d = AD(persistTGT=str(tmp_path / "p.json"), flush=True)
        my_id = id(d)
        assert my_id in AD.meta
        del d
        gc.collect()
        assert my_id not in AD.meta


class TestADHash:
    def test_hash_is_id(self):
        d = AD()
        assert hash(d) == id(d)

    def test_usable_in_set(self):
        d = AD({"a": 1})
        s = {d}
        assert d in s


class TestADIter:
    def test_iter(self):
        d = AD({"a": 1, "b": 2})
        assert sorted(list(d)) == ["a", "b"]


class TestADItems:
    def test_items(self):
        d = AD({"a": 1, "b": 2})
        items = dict(d.items())
        assert items == {"a": 1, "b": 2}

    def test_items_excludes_dunder_dict(self):
        d = AD({"a": 1})
        dict.__setitem__(d, "__dict__", {})
        items = d.items()
        assert all(k != "__dict__" for k, _ in items)

    def test_iteritems(self):
        d = AD({"a": 1})
        assert list(d.iteritems()) == [("a", 1)]

    def test_iterkeys(self):
        d = AD({"a": 1, "b": 2})
        assert sorted(list(d.iterkeys())) == ["a", "b"]

    def test_itervalues(self):
        d = AD({"a": 1, "b": 2})
        assert sorted(list(d.itervalues())) == [1, 2]

    def test_keys(self):
        d = AD({"a": 1, "b": 2})
        assert sorted(d.keys()) == ["a", "b"]

    def test_values(self):
        d = AD({"a": 1, "b": 2})
        assert sorted(d.values()) == [1, 2]


class TestADDeepKeysItems:
    def test_deep_keys_flat(self):
        d = AD({"a": 1, "b": 2})
        assert sorted(d.deep_keys()) == ["a", "b"]

    def test_deep_keys_nested(self):
        d = AD({"a": {"b": 1, "c": {"d": 2}}})
        keys = d.deep_keys()
        assert "a" in keys
        assert "a.b" in keys
        assert "a.c" in keys
        assert "a.c.d" in keys

    def test_deep_items_flat(self):
        d = AD({"a": 1})
        items = d.deep_items()
        assert ("a", 1) in items

    def test_deep_items_nested(self):
        d = AD({"x": {"y": 42}})
        items = d.deep_items()
        keys = [k for k, _ in items]
        assert "x" in keys
        assert "x.y" in keys

    def test_deepKeys_alias(self):
        d = AD({"a": 1})
        assert d.deepKeys() == d.deep_keys()

    def test_deepItems_alias(self):
        d = AD({"a": 1})
        assert d.deepItems() == d.deep_items()

    def test_deep_keys_raises_on_non_dict(self):
        with pytest.raises(TypeError):
            AD._deep_keys([1, 2, 3])


class TestADGet:
    def test_get_existing(self):
        d = AD({"a": 1})
        assert d.get("a") == 1

    def test_get_missing_returns_none(self):
        d = AD()
        assert d.get("missing") is None

    def test_get_with_default(self):
        d = AD()
        result = d.get("missing", "fallback")
        assert result == "fallback"
        assert d["missing"] == "fallback"  # setdefault behavior


class TestADSetDefault:
    def test_existing_key(self):
        d = AD({"a": 1})
        assert d.setdefault("a", 99) == 1
        assert d.a == 1

    def test_missing_key(self):
        d = AD()
        assert d.setdefault("a", 42) == 42
        assert d.a == 42


class TestADPop:
    def test_pop(self):
        d = AD({"a": 1, "b": 2})
        result = d.pop("a")
        assert result == ("a", 1)
        assert "a" not in d

    def test_pop_missing_raises(self):
        d = AD()
        with pytest.raises(KeyError):
            d.pop("nope")


class TestADClear:
    def test_clear(self):
        d = AD({"a": 1, "b": 2})
        d.clear()
        assert len(d) == 0


class TestADRetrieve:
    def test_glob(self):
        d = AD({"config": {"db": {"host": "localhost", "port": 5432}, "cache": {"ttl": 60}}})
        result = d.retrieve("config.db.*")
        assert "config.db.host" in result
        assert "config.db.port" in result
        assert "config.cache.ttl" not in result

    def test_regex(self):
        d = AD({"a1": 1, "a2": 2, "b1": 3})
        result = d.retrieve(r"a\d", method="re")
        assert "a1" in result
        assert "a2" in result
        assert "b1" not in result


class TestADConversion:
    def test_as_dict(self):
        d = AD({"a": {"b": 1}})
        result = d.as_dict()
        assert type(result) is dict
        assert type(result["a"]) is dict
        assert result["a"]["b"] == 1
        result["a"]["b"] = 2
        assert d.a.b == 1

    def test_to_dict(self):
        d = AD({"a": {"b": 1}})
        result = d.to_dict()
        assert type(result) is dict
        assert type(result["a"]) is dict

    def test_cad_as_dict(self):
        c = CAD({"a": {"b": 1}})
        result = c.as_dict()
        assert type(result) is dict
        assert type(result["a"]) is dict
        assert result == {"a": {"b": 1}}


class TestADJSON:
    def test_jstr(self):
        d = AD({"a": 1})
        result = d.jstr()
        parsed = json.loads(result)
        assert parsed == {"a": 1}

    def test_to_json_alias(self):
        d = AD({"a": 1})
        assert d.to_json() == d.jstr()

    def test_dumps_alias(self):
        d = AD({"a": 1})
        assert d.dumps() == d.jstr()


class TestADLoads:
    def test_loads_json_string(self):
        result = AD.loads('{"a": 1}')
        assert isinstance(result, AD)
        assert result.a == 1

    def test_loads_bytes(self):
        result = AD.loads(b'{"a": 1}')
        assert result.a == 1

    def test_loads_list(self):
        result = AD.loads('[{"a": 1}, {"b": 2}]')
        assert isinstance(result, list)
        assert len(result) == 2
        assert result[0].a == 1

    def test_loads_scalar(self):
        result = AD.loads("42")
        assert result == 42

    def test_loads_invalid_json(self):
        result = AD.loads("not json")
        assert result == "not json"


class TestADLoadDump:
    def test_dump_and_load(self, tmp_path):
        path = str(tmp_path / "test.json")
        d = AD({"a": {"b": 1}, "c": [2, 3]})
        d.dump(path)
        loaded = AD.load(path)
        assert loaded.a.b == 1
        assert loaded.c == [2, 3]

    def test_load_missing_raises(self):
        with pytest.raises(IOError):
            AD.load("/nonexistent/path.json")


class TestADUpdate:
    def test_update_dict(self):
        d = AD()
        d.update({"a": 1, "b": 2})
        assert d.a == 1

    def test_update_ad(self):
        d = AD()
        other = AD({"x": 10})
        d.update(other)
        assert d.x == 10

    def test_update_kwargs(self):
        d = AD()
        d.update(foo="bar")
        assert d.foo == "bar"

    def test_update_list_of_tuples(self):
        d = AD()
        d.update([("a", 1), ("b", 2)])
        assert d.a == 1
        assert d.b == 2

    def test_update_single_tuple(self):
        d = AD()
        d.update(("key", "val"))
        assert d.key == "val"

    def test_update_none_ignored(self):
        d = AD({"a": 1})
        d.update(None)
        assert d.a == 1

    def test_update_nested_dict(self):
        d = AD()
        d.update({"a": {"b": 1}})
        assert d.a.b == 1

    def test_update_nested_list(self):
        d = AD()
        d.update({"records": [{"id": 1}, {"id": 2}]})
        data = d["records"]
        assert isinstance(data, list)
        assert len(data) == 2
        assert isinstance(data[0], AD)
        assert data[0].id == 1

    def test_update_json_bytes(self):
        d = AD()
        d.update(b'{"a": 1}')
        assert d.a == 1


class TestADFilePersistence:
    def test_set_file_persistence_and_sync(self, tmp_path):
        path = str(tmp_path / "persist.json")
        d = AD(persistTGT=path, flush=True)
        d["x"] = 42
        d.sync()

        loaded = AD.load(path)
        assert loaded.x == 42

    def test_persist_loads_existing(self, tmp_path):
        path = str(tmp_path / "existing.json")
        with open(path, "w") as f:
            f.write('{"pre": "loaded"}')

        d = AD(persistTGT=path)
        assert d.pre == "loaded"


class TestADSetState:
    def test_setstate(self):
        d = AD()
        d.__setstate__({"a": 1, "b": 2})
        assert d.a == 1
        assert d.b == 2


# ---------------------------------------------------------------------------
# CAD class tests
# ---------------------------------------------------------------------------

class TestCADInit:
    def test_empty(self):
        d = CAD()
        assert len(d) == 0

    def test_from_dict(self):
        d = CAD({"a": 1})
        assert d.a == 1

    def test_nested(self):
        d = CAD({"a": {"b": {"c": 1}}})
        assert isinstance(d.a, CAD)
        assert isinstance(d.a.b, CAD)
        assert d.a["b/c"] == 1

    def test_kwargs(self):
        d = CAD({"a": 1}, x=2)
        assert d.a == 1
        assert d.x == 2

    def test_callback_not_fired_for_initial_data(self):
        calls = []
        CAD({"x": 1}, callback=(lambda k, v: calls.append(k), "x"))
        assert calls == []


class TestCADSlashNormalization:
    def test_get_slash_key(self):
        d = CAD({"a": {"b": 1}})
        assert d["a/b"] == 1

    def test_set_slash_key(self):
        d = CAD()
        d["a/b/c"] = 42
        assert d.a.b.c == 42

    def test_del_slash_key(self):
        d = CAD({"a": {"b": 1, "c": 2}})
        del d["a/b"]
        assert "a.b" not in d
        assert d.a.c == 2

    def test_leading_slash_stripped(self):
        d = CAD({"a": 1})
        assert d[".a"] == 1

    def test_trailing_slash_stripped(self):
        d = CAD({"a": 1})
        assert d["a."] == 1

    def test_double_dot_collapsed(self):
        d = CAD({"a": {"b": 1}})
        assert d["a..b"] == 1

    def test_mixed_and_bytes_keys(self):
        d = CAD({"svc": {"db": {"host": "h"}}})
        assert d["svc.db/host"] == "h"
        assert d[b"svc/db/host"] == "h"
        assert dict(d["/svc/db/"]) == {"host": "h"}

    @pytest.mark.parametrize("key", ["/", "", "missing", "svc/missing", "nope/x"])
    def test_missing_raises_keyerror(self, key):
        d = CAD({"svc": {"db": {"host": "h"}}})
        with pytest.raises(KeyError):
            _ = d[key]

    def test_getattr_missing_raises(self):
        with pytest.raises(AttributeError):
            _ = CAD().missing

    def test_setattr_notifies(self):
        # CAD needs its own __setattr__ alias, or it would get AD.__setitem__.
        seen = []
        d = CAD()
        d.register_callback(lambda k, v: seen.append((k, v)), "a")
        d.a = 1
        assert seen == [("a", 1)]
        assert type(d) is CAD
        d.z = {"y": 1}
        assert type(d.z) is CAD


class TestCADCallbacks:
    def test_register_and_notify(self):
        d = CAD()
        called_with = []

        def cb(key, value):
            called_with.append((key, value))

        d.register_callback(cb, "x")
        d["x"] = 42
        assert len(called_with) == 1
        assert called_with[0] == ("x", 42)

    def test_multiple_key_callbacks(self):
        d = CAD()
        called_with = []

        def cb(key, value):
            called_with.append((key, value))

        d.register_callback(cb, "x")
        d.register_callback(cb, "y")
        d["x"] = 1
        d["y"] = 2
        assert ("x", 1) in called_with
        assert ("y", 2) in called_with

    def test_no_duplicate_callback(self):
        d = CAD()
        calls = []

        def cb(key, value):
            calls.append(1)

        d.register_callback(cb, "x")
        d.register_callback(cb, "x")  # duplicate, should not add again
        d["x"] = 1
        assert len(calls) == 1

    def test_nested_path(self):
        d = CAD()
        calls = []
        d.register_callback(lambda k, v: calls.append((k, v)), "a/b")
        d["a/b"] = 1
        d.a.b = 2  # set on the child node: the parent is not notified
        d["a.b"] = 3
        assert calls == [("a.b", 1), ("a.b", 3)]

    def test_nested_path_ignores_tail_match(self):
        d = CAD()
        calls = []
        d.register_callback(lambda k, v: calls.append(k), "b")
        d["a/b"] = 1
        assert calls == []

    def test_fires_on_update_and_put(self):
        d = CAD()
        calls = []
        d.register_callback(lambda k, v: calls.append((k, v)), "a.b")
        d.update({"a": {"b": 1}})
        d.put("a/b", 2)
        assert calls == [("a.b", 1), ("a.b", 2)]

    def test_wildcard(self):
        calls = []
        d = CAD(callback=lambda k, v: calls.append(k))
        d["x"] = 1
        d["p/q"] = 2
        assert calls == ["x", "p.q"]

    def test_remove_callback(self):
        d = CAD()
        calls = []

        def cb(key, value):
            calls.append(key)

        d.register_callback(cb, "a/b")
        d.remove_callback("a.b", cb)
        d["a/b"] = 1
        assert calls == []

    def test_remove_missing_callback_no_error(self):
        CAD().remove_callback("x", lambda k, v: None)

    def test_new_object_does_not_inherit_callbacks(self):
        import gc
        calls = []
        d = CAD()
        d.register_callback(lambda k, v: calls.append(k), "z")
        old_id = id(d)
        del d
        gc.collect()
        assert str(old_id) not in CAD.meta
        CAD()["z"] = 1
        assert calls == []


class TestCADContains:
    def test_slash_and_dot(self):
        d = CAD({"a": {"b": 1}})
        assert "a/b" in d
        assert "/a/b/" in d
        assert "a.b" in d
        assert d.has_key("a/b")

    def test_missing(self):
        d = CAD({"a": {"b": 1}})
        assert "a/c" not in d
        assert "x" not in d


class TestCADPutDeleteGet:
    def test_put(self):
        d = CAD()
        d.put("a/b", 1)
        assert d.a.b == 1

    def test_get(self):
        d = CAD({"a": {"b": 1}})
        assert d.get("a/b") == 1
        assert d.get("a.b") == 1
        assert d.get("a/missing") is None

    def test_get_with_default(self):
        d = CAD()
        assert d.get("a/b", "fallback") == "fallback"
        assert d.a.b == "fallback"

    def test_delete_slash(self):
        d = CAD({"a": {"b": 1, "c": 2}})
        d.delete("a/b")
        assert "b" not in d.a.keys()

    def test_replace(self):
        d = CAD({"a": 1, "b": 2})
        d.replace({"x": 10})
        assert d.x == 10
        assert "a" not in d


class TestCADConsulKV:
    def test_ckvsig_true(self):
        rec = {
            "CreateIndex": 1,
            "ModifyIndex": 2,
            "LockIndex": 0,
            "Flags": 0,
            "Key": "service/config",
            "Value": "eyJ4IjogMX0=",  # base64 of {"x": 1}
            "Session": "",
        }
        assert CAD._ckvSig(rec) is True

    def test_ckvsig_false_missing_keys(self):
        assert CAD._ckvSig({"Key": "a", "Value": "b"}) is False

    def test_ckvsig_false_non_dict(self):
        assert CAD._ckvSig("not a dict") is False

    def test_update_from_consul_record(self):
        rec = {
            "CreateIndex": 1,
            "ModifyIndex": 2,
            "LockIndex": 0,
            "Flags": 0,
            "Key": "service/config",
            "Value": '{"host": "localhost"}',
            "Session": "",
        }
        d = CAD()
        d.update(rec)
        assert d.service.config.host == "localhost"


class TestCADUpdate:
    def test_update_dict(self):
        d = CAD()
        d.update({"a": {"b": 1}})
        assert d.a.b == 1

    def test_update_kwargs(self):
        d = CAD()
        d.update(x=10)
        assert d.x == 10


class TestCADFilePersistence:
    def test_file_persist_and_sync(self, tmp_path):
        path = str(tmp_path / "cad.json")
        d = CAD(persistTGT=path, flush=True)
        d["key"] = "value"
        d.sync()

        loaded = AD.load(path)
        assert loaded.key == "value"

    def test_file_persist_loads_existing(self, tmp_path):
        path = str(tmp_path / "existing.json")
        with open(path, "w") as f:
            f.write('{"existing": true}')

        d = CAD(persistTGT=path)
        assert d.existing is True


class TestCADJvalue:
    def test_json_string(self):
        assert AD._jvalue('{"a": 1}') == {"a": 1}

    def test_json_bytes(self):
        assert AD._jvalue(b'{"a": 1}') == {"a": 1}

    def test_non_json_passthrough(self):
        assert AD._jvalue(42) == 42

    def test_invalid_json_string(self):
        assert AD._jvalue("not json") == "not json"


class TestCADSyncFile:
    def test_sync_file(self, tmp_path):
        path = str(tmp_path / "sync.json")
        d = CAD(persistTGT=path, flush=True)
        d["data"] = "test"
        d.sync_file()

        with open(path) as f:
            data = json.load(f)
        assert data["data"] == "test"


class TestCADSync:
    def test_sync_dispatches_to_file(self, tmp_path):
        path = str(tmp_path / "sync_dispatch.json")
        d = CAD(persistTGT=path, flush=True)
        d["val"] = 123
        d.sync()

        loaded = AD.load(path)
        assert loaded.val == 123
