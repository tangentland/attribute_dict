#!/usr/bin/python3
"""Attribute-accessible dictionary classes with dot-notation access, nested key support,
JSON serialization, and optional file/S3 persistence.

Provides two main classes:
    AD  - Attribute Dict with dot-notation access and file persistence.
    CAD - Consul Attribute Dict extending AD with slash-to-dot key normalization,
          callback subscriptions, and S3 persistence.
"""

import collections
import copy
import functools
from datetime import datetime, date, timedelta, timezone
from fnmatch import fnmatch
from functools import reduce, partial
import hashlib
import os
import re
import json
import sys
import time
import uuid
import weakref

class BaseBaseString(type):
    """Metaclass that makes ``isinstance(x, basestring)`` work for both bytes and str."""

    def __instancecheck__(cls, instance):
        return isinstance(instance, (bytes, str))

    def __subclasshook__(cls, thing):
        # TODO: What should go here?
        raise NotImplementedError

def with_metaclass(meta, *bases):
    """Create a base class with a metaclass, compatible with Python 3.

    Args:
        meta: The metaclass to use.
        *bases: Base classes.

    Returns:
        A temporary class that, when subclassed, applies *meta* as the metaclass.
    """
    class metaclass(meta):
        __call__ = type.__call__
        __init__ = type.__init__

        def __new__(cls, name, this_bases, d):
            if this_bases is None:
                return type.__new__(cls, name, (), d)
            return meta(name, bases, d)

    return metaclass('temporary_class', None, {})

class basestring(with_metaclass(BaseBaseString)):
    """Python 2-style ``basestring`` for unified bytes/str type checking."""
    pass

def _recursive_repr(item):
    """Hack around python `repr` to deterministically represent dictionaries.
    This is able to represent more things than json.dumps, since it does not require things to be JSON serializable
    (e.g. datetimes).
    """

    if isinstance(item, basestring):
        result = str(item)

    elif isinstance(item, list):
        result = '[{}]'.format(', '.join([_recursive_repr(x) for x in item]))

    elif isinstance(item, (dict, AD, CAD)):
        kv_pairs = [
            '{}: {}'.format(_recursive_repr(k), _recursive_repr(item[k]))
            for k in sorted(item)
        ]
        result = '{' + ', '.join(kv_pairs) + '}'
    else:
        result = repr(item)
    return result


def get_hash(item):
    """Return an MD5 hex digest of *item*'s deterministic repr.

    Args:
        item: Any object supported by ``_recursive_repr``.

    Returns:
        A 32-character hex string.
    """
    repr_ = _recursive_repr(item).encode('utf-8')
    return hashlib.md5(repr_).hexdigest()

def get_hash_int(item):
    """Return the integer form of ``get_hash(item)``.

    Args:
        item: Any object supported by ``_recursive_repr``.

    Returns:
        An integer derived from the MD5 hex digest.
    """
    return int(get_hash(item), base=16)

def escape_chars(text, chars):
    """Helper function to escape uncomfortable characters."""
    text = str(text)
    chars = list(set(chars))

    if '\\' in chars:
        chars.remove('\\')
        chars.insert(0, '\\')

    for ch in chars:
        text = text.replace(ch, '\\' + ch)

    return text


class JSONEncoder(json.JSONEncoder):
    """JSONEncoder to handle ``datetime`` and other problematic object values"""

    class EncodeError(Exception):
        """Raised when an error occurs during encoding"""

    def default(self, obj):
        try:
            if isinstance(obj, (datetime)):
                return obj.timestamp()
            elif isinstance(obj, bytes):
                return self.default(obj.decode("utf-8"))
            elif isinstance(obj, list):
                return [json.JSONEncoder.default(self, x) for x in obj]
            elif isinstance(obj, tuple):
                return tuple([json.JSONEncoder.default(self, x) for x in obj])
            elif hasattr(obj, "toJSON"):
                return obj.toJSON()
            elif hasattr(obj, "jstr"):
                return obj.jstr()
            else:
                try:
                    encoded_obj = json.JSONEncoder.default(self, obj)
                except Exception:
                    encoded_obj = _recursive_repr(obj)
                return encoded_obj
        except Exception:
            return _recursive_repr(obj)


### json object serializer
def json_safe(obj):
    """JSON dumper for objects not serializable by default json code"""
    return json.dumps(obj, cls=JSONEncoder, default=str, indent=4, separators=(",", ": "), sort_keys=True)



########################################################################################################
# AD - Persistent Attribute Accessible Dict Class
########################################################################################################

class Attribute_Dict_Exception(Exception):
    """Base exception for attribute dict operations.

    Attributes:
        message: Human-readable error description.
        payload: Optional dict-like payload with additional context.
    """

    def __init__(self, message, payload=None):
        Exception.__init__(self)
        self.message = message
        self.payload = payload

    def to_dict(self):
        """Return the exception as a dictionary including *message* and *payload* keys."""
        rv = dict(self.payload or ())
        rv["message"] = self.message
        return rv

class Attribute_Dict_Error(Attribute_Dict_Exception):
    """General error raised by attribute dict operations."""

    def __init__(self, message, payload=None):
        Attribute_Dict_Exception.__init__(self, message, payload)


########################################################################################################
# AD - nesting utility functions
########################################################################################################

def __deep_keys(d):
    """Return a sorted list of all dot-separated key paths in nested dict *d*."""

    def _dkeys(dk):
        """Interior recursion function"""
        dkvs = []
        if not hasattr(dk, 'items'):
            return dkvs
        for _k, _v in dict.items(dk):
            if _k == '__dict__':
                dkvs.append(_k)
            if isinstance(_k, bytes):
                _k = _k.decode()
            else:
                _k = str(_k)
            if hasattr(_v, 'items'):
                dkvs.append(_k)
                dkvs.extend([f'{_k}.{str(__K)}' for __K in _dkeys(_v)])
            else:
                dkvs.append(_k)
        return sorted(dkvs)

    if not hasattr(d, 'items'):
        raise TypeError(f"Object of type {type(d)} does not support the dictionary protocol")

    kvs = []
    for k, v in dict.items(d):
        if k == '__dict__':
            kvs.append(k)
        if isinstance(k, bytes):
            k = k.decode()
        else:
            k = str(k)
        if hasattr(v, 'items'):
            kvs.append(k)
            kvs.extend([f'{k}.{str(_K)}' for _K in _dkeys(v)])
        else:
            kvs.append(k)
    return sorted(kvs)


def __deep_items(d):
    """Return a sorted list of ``(dotted_key, value)`` tuples for all leaves in nested dict *d*."""

    def _ditems(di):
        """Interior recursion function"""
        dkvts = []
        if not hasattr(di, 'items'):
            return dkvts
        for _k, _v in dict.items(di):
            if _k == "__dict__":
                dkvts.append((_k, _v))
            if isinstance(_k, bytes):
                _k = _k.decode()
            else:
                _k = str(_k)
            if hasattr(_v, 'items'):
                dkvts.append((_k, _v.__class__()))
                dkvts.extend([(f'{_k}.{str(__K)}', __V) for __K, __V in _ditems(_v)])
            else:
                dkvts.append((_k, _v))
        return sorted(dkvts, key=lambda x: x[0])

    if not hasattr(d, 'items'):
        raise TypeError(f"Object of type {type(d)} does not support the dictionary protocol")

    kvts = []
    for k, v in dict.items(d):
        if k == "__dict__":
            kvts.append((k, v))
        if isinstance(k, bytes):
            k = k.decode()
        else:
            k = str(k)
        if hasattr(v, 'items'):
            kvts.append((k, v.__class__()))
            kvts.extend([(f'{k}.{str(_K)}', _V) for _K, _V in _ditems(v)])
        else:
            kvts.append((k, v))
    return sorted(kvts, key=lambda x: x[0])


def _to_x(d, tgt=None):
    """Recursively convert *d* (and any nested dicts/lists) to type *tgt*.

    Args:
        d: The object to convert (dict, list, or scalar).
        tgt: Target dict subclass (``AD``, ``CAD``, or ``dict``).

    Returns:
        A new object tree with all dict-like nodes converted to *tgt*.
    """
    # AD and CAD subclass dict, so for tgt=dict only an exact dict is already converted.
    if type(d) is tgt or (tgt is not dict and isinstance(d, tgt)):
        return d
    elif hasattr(d, 'items'):
        td = tgt()
        for k, v in d.items():
            if k == "__dict__":
                td[k] = v
            if isinstance(k, bytes):
                k = k.decode()
            else:
                k = str(k)
            td[k] = _to_x(v, tgt=tgt)
        return td
    elif isinstance(d, list) and d.__class__ is list:
        return [_to_x(v, tgt=tgt) for v in d]
    elif isinstance(d, bytes):
        return d.decode()
    else:
        return d


class AD(dict):
    """Attribute-accessible dictionary with dot-notation key access and file persistence.

    Supports nested key access via dot-separated strings (e.g. ``d["a.b.c"]`` or
    ``d.a.b.c``), deep key/item iteration, JSON serialization, glob/regex key
    retrieval, and optional file-based persistence.

    Examples:
        >>> d = AD({"a": {"b": 1}})
        >>> d.a.b
        1
        >>> d["a.b"]
        1
    """

    meta = {}
    consul_value_sig = sorted(["CreateIndex", "ModifyIndex", "LockIndex", "Flags", "Key", "Value", "Session"])

    def __init__(self, *args, **kwargs):
        """Initialize an AD, optionally from mappings, iterables, or kwargs.

        Keyword Args:
            persistTGT (str): File path for JSON persistence.
            flush (bool): If True, zero the persistence file before loading.
        """
        dict.__init__(self)

        if 'persistTGT' in kwargs:
            self.set_file_persistence(kwargs['persistTGT'], flush=kwargs.get('flush'))
            del kwargs['persistTGT']
            if 'flush' in kwargs:
                del kwargs['flush']

        self.update(*args, **kwargs)

    def __add__(self, tgt):
        """Return a new AD merging *self* and *tgt*."""
        tmp = AD(**self)
        tmp.update(tgt)
        return tmp

    def __iadd__(self, tgt):
        """Merge *tgt* into *self* in place."""
        self.update(tgt)
        return self

    def __cmp__(self, other):
        """Identity-based comparison (legacy Python 2 protocol)."""
        return id(self) == id(other)

    def __contains__(self, key):
        """Check membership, supporting dot-separated nested keys."""
        try:
            if isinstance(key, bytes):
                key = key.decode()
            else:
                key = str(key)
            if "." in key:
                path, key = key.split(".", 1)
                if path in dict.keys(self):
                    return key in dict.__getitem__(self, path)
                else:
                    return False
            else:
                return key in dict.keys(self)
        except Exception:
            return False

    has_key = __contains__

    def __delattr__(self, key):
        """Delete attribute *key*, delegating to ``__delitem__``."""
        try:
            self.__delitem__(key)
        except:
            raise AttributeError(key)

    def __delitem__(self, key):
        """Delete *key*, supporting dot-separated nested paths."""
        try:
            if isinstance(key, bytes):
                key = key.decode()
            else:
                key = str(key)
            if "." in key:
                path, key = key.split(".", 1)
                del dict.__getitem__(self, path)[key]
            else:
                dict.__delitem__(self, key)
        except KeyError:
            pass

    def __deepcopy__(self):
        """Return a deep copy of this AD."""
        return AD(AD._deep_items(self))
    copy = __deepcopy__

    def __getattr__(self, key):
        """Attribute access delegating to ``__getitem__``."""
        try:
            return self.__getitem__(key)
        except:
            raise AttributeError(key)

    def __getitem__(self, key):
        """Get *key*, supporting dot-separated nested paths (e.g. ``"a.b.c"``)."""
        try:
            if isinstance(key, bytes):
                key = key.decode()
            else:
                key = str(key)
            if '.' in key:
                path, key = key.split('.', 1)
                return dict.__getitem__(self, path)[key]
            else:
                return dict.__getitem__(self, key)
        except:
            raise KeyError(key)

    def __hash__(self):
        """Return identity-based hash so AD instances can be used in sets."""
        return id(self)

    def __iter__(self):
        """Iterate over top-level keys."""
        for k in self.keys():
            yield k

    def __setattr__(self, key, value):
        """Attribute assignment delegating to ``__setitem__``."""
        self.__setitem__(key, value)

    def __setitem__(self, key, value):
        """Set *key* to *value*, supporting dot-separated nested paths.

        Intermediate AD nodes are created automatically when setting nested keys.
        Plain dicts encountered along the path are converted to AD instances.
        """
        if isinstance(key, bytes):
            key = key.decode()
        else:
            key = str(key)
        if "." in key:
            path, key = key.split(".", 1)
            if isinstance(dict.setdefault(self, path, AD()), (AD, dict)):
                if isinstance(dict.__getitem__(self, path), dict):
                    dict.__setitem__(self, path,  _to_x(dict.__getitem__(self, path), tgt=AD))
            else:
                dict.__setitem__(self, path, AD())
            dict.__getitem__(self, path).__setitem__(key, value)
        else:
            value = _to_x(value, tgt=AD)
            dict.__setitem__(self, key, value)

    def __setstate__(self, state):
        """Unpickle support: restore state from *state* dict."""
        self.update(state)

    def __myself__(self, me, params=None):
        """Return (or create) the class-level metadata entry for instance *me*.

        The entry is dropped when *me* is garbage-collected, so a later object that
        reuses the same ``id`` starts with fresh metadata.
        """
        my_id = id(me)
        if my_id not in AD.meta:
            AD.meta[my_id] = {}
            weakref.finalize(me, AD.meta.pop, my_id, None)
            if params and isinstance(params, (dict, AD)):
                AD.meta[my_id].update(params)
        return AD.meta[my_id]

    @staticmethod
    def _deep_items(d):
        """Return sorted ``(dotted_key, value)`` pairs for all leaves in *d*."""

        def _ditems(di):
            """Interior recursion function"""
            dkvts = []
            if not hasattr(di, 'items'):
                return dkvts
            for _k, _v in dict.items(di):
                if _k == "__dict__":
                    dkvts.append((_k, _v))
                if isinstance(_k, bytes):
                    _k = _k.decode()
                else:
                    _k = str(_k)
                if hasattr(_v, 'items'):
                    dkvts.append((_k, AD()))
                    dkvts.extend([(f'{_k}.{str(__K)}', __V) for __K, __V in _ditems(_v)])
                else:
                    dkvts.append((_k, _v))
            return sorted(dkvts, key=lambda x: x[0])

        if not hasattr(d, 'items'):
            raise TypeError(f"Object of type {type(d)} does not support the dictionary protocol")

        kvts = []
        for k, v in dict.items(d):
            if k == "__dict__":
                kvts.append((k, v))
            if isinstance(k, bytes):
                k = k.decode()
            else:
                k = str(k)
            if hasattr(v, 'items'):
                kvts.append((k, AD()))
                kvts.extend([(f'{k}.{str(_K)}', _V) for _K, _V in _ditems(v)])
            else:
                kvts.append((k, v))
        return sorted(kvts, key=lambda x: x[0])

    @staticmethod
    def _deep_keys(d):
        """Return a sorted list of all dot-separated key paths in *d*."""

        def _dkeys(dk):
            """Interior recursion function"""
            dkvs = []
            if not hasattr(dk, 'items'):
                return dkvs
            for _k, _v in dict.items(dk):
                if _k == '__dict__':
                    dkvs.append(_k)
                if isinstance(_k, bytes):
                    _k = _k.decode()
                else:
                    _k = str(_k)
                if hasattr(_v, 'items'):
                    dkvs.append(_k)
                    dkvs.extend([f'{_k}.{str(__K)}' for __K in _dkeys(_v)])
                else:
                    dkvs.append(_k)
            return sorted(dkvs)

        if not hasattr(d, 'items'):
            raise TypeError(f"Object of type {type(d)} does not support the dictionary protocol")

        kvs = []
        for k, v in dict.items(d):
            if k == '__dict__':
                kvs.append(k)
            if isinstance(k, bytes):
                k = k.decode()
            else:
                k = str(k)
            if hasattr(v, 'items'):
                kvs.append(k)
                kvs.extend([f'{k}.{str(_K)}' for _K in _dkeys(v)])
            else:
                kvs.append(k)
        return sorted(kvs)

    def _json_safe(self):
        """JSON dumper for objects not serializable by default json code"""
        return json.dumps(self, cls=JSONEncoder, default=str, indent=4, separators=(",", ": "), sort_keys=True)

    @staticmethod
    def _jvalue(value):
        """Attempt to JSON-decode *value*; return it unchanged on failure."""
        try:
            if isinstance(value, bytes):
                return json.loads(value.decode())
            elif isinstance(value, str):
                return json.loads(value)
            else:
                return value
        except KeyError:
            print('Missing required key "Value"')
            return value
        except json.JSONDecodeError as err:
            return value

    def as_dict(self):
        """Return a plain ``dict`` copy (recursively converts nested ADs)."""
        return _to_x(self, tgt=dict)

    def clear(self):
        """Remove all keys from this AD."""
        [dict.__delitem__(self, key) for key in self.keys()]

    def delete(self, key):
        """Delete *key* (alias for ``del self[key]``)."""
        self.__delitem__(key)

    def deep_items(self):
        """Return sorted ``(dotted_key, value)`` pairs for all leaves."""
        return AD._deep_items(self)
    deepItems = deep_items

    def deep_keys(self):
        """Return a sorted list of all dot-separated key paths."""
        return AD._deep_keys(self)
    deepKeys = deep_keys

    def delete_keys(self, keys):
        """Delete each key in *keys* from this AD."""
        for k in keys:
            self.delete(k)

    def dump(self, path):
        """Write JSON representation to *path*, creating directories as needed."""
        os.system(f"mkdir -p {os.path.dirname(path)}")
        with open(path, 'w') as df:
            df.write(self.dumps())

    def dumps(self):
        """Return a JSON string representation (alias for ``jstr()``)."""
        return self.jstr()

    def get(self, key, default=None):
        """Return the value for *key*, or *default* if not present."""
        try:
            if default:
                return self.setdefault(key, default=default)
            elif AD.__contains__(self, key):
                return self.__getitem__(key)
            else:
                return None
        except Exception:
            return None

    def items(self):
        """Return top-level ``(key, value)`` pairs, excluding ``__dict__``."""
        return [(k, v) for k, v in dict.items(self) if k != "__dict__"]

    def iteritems(self):
        """Yield ``(key, value)`` pairs (Python 2 compatibility)."""
        for k, v in self.items():
            yield (k, v)

    def iterkeys(self):
        """Yield keys (Python 2 compatibility)."""
        return self.__iter__()

    def itervalues(self):
        """Yield values (Python 2 compatibility)."""
        for _, v in self.items():
            yield v

    def jstr(self):
        """Return a pretty-printed JSON string of this AD."""
        return self._json_safe()
    _for_json = jstr
    to_json = jstr

    def keys(self):
        """Return a list of top-level keys."""
        return list(dict.keys(self))

    @staticmethod
    def load(path):
        """Reads json in from a file"""
        if os.path.exists(path):
            with open(path, "r") as fh:
                return AD.loads(fh.read())
        else:
            raise IOError(f"Path does not exists {path}")

    @staticmethod
    def loads(jstr):
        """Reads parses str_in as json, and updates from results """
        if isinstance(jstr, bytes):
            jstr = jstr.decode("utf-8")
        t = AD._jvalue(jstr)
        if isinstance(t, dict):
            return AD(t)
        elif isinstance(t, list):
            return [AD(d) for d in t]
        else:
            return t

    def pop(self, key):
        """Remove *key* and return ``(key, value)``."""
        value = self.__getitem__(key)
        self.__delitem__(key)
        return (key, value)

    def retrieve(self, mkey, method='glob'):
        """Return an AD of deep keys matching *mkey* via glob or regex.

        Args:
            mkey: Pattern to match against dot-separated deep keys.
            method: ``'glob'`` (default) for fnmatch, ``'re'`` for regex.
        """
        res = AD()
        if method == 're':
            rec = re.compile(mkey)
            for key in self.deep_keys():
                if rec.match(key):
                    res[key] = self.__getitem__(key)
        else:
            for key in self.deep_keys():
                if fnmatch(key, mkey):
                    res[key] = self.__getitem__(key)
        return res

    def setdefault(self, key, default):
        """Return ``self[key]`` if present, otherwise set it to *default* and return *default*."""
        try:
            return self.__getitem__(key)
        except KeyError:
            self.__setitem__(key, default)
            return default

    def set_file_persistence(self, path, flush=False):
        """Sets path for persistent json store"""
        myself = self.__myself__(self)
        if path in ['.', '..', './', '/']:
            raise IOError(f"attribute_dict.set_file_persistence exception invalid path: {path}")
        myself['persistence'] = {}
        myself['persistence']['mode'] = 'file'
        if path[0] not in ['.', '/']:
            path = f'{os.path.dirname(__file__)}/{path}'
        myself['persistence']['path'] = path
        myself['persistence']['fname'] = os.path.basename(path)
        myself['persistence']['dir'] = os.path.dirname(path)
        if not os.path.exists(myself['persistence']['dir']):
            os.system(f"mkdir -p {myself['persistence']['dir']}")
        if flush:
            with open(myself['persistence']['path'], 'w') as fh:
                fh.writelines(["{}"])
        if os.path.exists(myself['persistence']['path']):
            self.update(self.load(myself['persistence']['path']))

    setpersist = set_file_persistence

    def sync(self, **kwargs):
        """Writes text rendering of self to a file"""
        myself = self.__myself__(self)
        if (myself and
            'persistence' in myself and
            'mode' in myself['persistence'] and
             myself['persistence']['mode'] == 'file'):
            os.system(f"mkdir -p {myself['persistence']['dir']}")
            with open(myself['persistence']['path'], "w") as pf:
                pf.write(self.jstr())

    def to_dict(self):
        """Return a plain ``dict`` copy (alias for ``as_dict()``)."""
        return _to_x(self, tgt=dict)

    def update(self, *args, **kwargs):
        """Merge data from mappings, JSON strings/bytes, file paths, iterables, or kwargs."""
        items = []
        if args and len(args):
            for item in args:
                if item is None:
                    continue
                if isinstance(item, bytes):
                    try:
                        if item[0] == b"[":
                            items.extend(list(json.loads(item.decode("utf-8")).items()))
                        elif item[0] == b'"' and len(item) > 4:
                            items.extend(list(json.loads(item[1:-1].decode()).items()))
                        elif len(item) > 1:
                            items.extend(list(json.loads(item.decode()).items()))
                    except json.JSONDecodeError:
                        pass
                elif isinstance(item, str):
                    try:
                        if item.startswith('''b'"'''):
                            items.extend(list(json.loads(item[3:-3]).items()))
                        elif os.path.exists(item):
                            with open(item) as fh:
                                items.extend(list(json.load(fh).items()))
                    except json.JSONDecodeError:
                        pass
                elif hasattr(item, 'deep_items'):
                    items.extend(list(item.deep_items()))
                elif hasattr(item, 'items'):
                    items.extend(list(item.items()))
                elif isinstance(item, list) and all([isinstance(i, tuple) and len (i) == 2 for i in item]):
                    items.extend([e for e in item if len(e) == 2])
                elif isinstance(item, tuple) and len(item) == 2:
                    items.append(item)

        if len(kwargs):
            items += list(kwargs.items())

        for key, value in [i for i in items if not isinstance(i, bool) and len(i) == 2 and i[0] is not None]:
            if hasattr(value, 'items') and len(value):
                for k, v in value.items():
                    self.__setitem__(f'{key}.{k}', v)
            elif isinstance(value, list) and value.__class__ is list:
                self.__setitem__(key, [_to_x(v, tgt=AD) for v in value])
            else:
                self.__setitem__(key, value)

    def values(self):
        """Return a list of top-level values."""
        return list(self.itervalues())

# Mapping.register(AD)

class CAD(AD):
    """
    Dictionary subclass enabling attribute lookup/assignment of keys/values.

    kwargs is leveraged to configure  persistence behavior.
        AWS S3 based persistence
            To use aws s3 persistence, you must call the classmethod AD.set_s3_mgr to set the client up in the classes scope.
            This removes the burden of passing the s3 client object all over the code base.  This is typically set as close to
            module import time as possible.
            - kwargs:
                bucket: str = None -> "tqv-<env>-<cgr>-<bucket-type>"
                can_s3_persist: bool = False -> autopopulated
                key_path: str = None -> "/<namespace>/some/additional/structure"
                open: bool = True -> used when initially creating a versioned resource (means pre-persisted state)
                s3_uri: str = None -> "s3://tqv-<env>-<cgr>-<bucket-type>/<namespace>/some/additional/structure"
                s3_metadata: dict = {} -> hash of metadata to be stored as customer attributes with object
                                          limited to 2KB in size.  A helper function will compress/decompress values if the
                                          hash size exceeds the limit.
                tnumber: int = <integer timestamp or tnumber object -> tnumbers are the major version identifier value used in placing
                                                                       objects on a timeline.  <int major version>_<float minor version>
                tstamp: float = timestamp -> used with tnumber as minor version identifier

        Filesystem based persistence kwargs:
            older local filesystem persistence functionality writing json data to disk.
            - kwargs:
                dir: str = None -> "/filesystem/path" - auto populated from persistTGT
                flush: bool = False -> set to True to zero an existing persisted json object
                fname: str = None ->  "filename.ext" - auto populated from persistTGT
                persistTGT:  str = None -> "/local/filesystem/path"  if the file exists, load it, otherwise initialize it
    """
    consul_value_sig = sorted(["CreateIndex", "ModifyIndex", "LockIndex", "Flags", "Key", "Value", "Session"])
    meta = AD({'default': {
                    'persistence': {
                        'file': {
                            'dir': None,
                            'flush': None,
                            'fname': None,
                            'path': None
                        },
                        'locked': False,
                        'mode': False,
                        's3': {
                            'bucket': None,
                            'key_path': None,
                            'metadata': {
                                'tnumber': None,
                                'tstamp': None
                            },
                            'version': None,
                            'uri': None
                        },
                    },
                    'subscriptions': {}
                    }
            })
    s3_mgr = None

    def __init__(self, *args, **kwargs):
        """Initialize a CAD from mappings, Consul KV records, JSON, or kwargs.

        Callbacks are registered after the initial data is loaded, so they do not fire
        for it.
        """
        AD.__init__(self)
        self.__myself__(self)

        if 'persistTGT' in kwargs:
            self.set_file_persistence(kwargs.pop('persistTGT'), flush=kwargs.pop('flush', None))
        if 's3_params' in kwargs:
            self.set_s3_persistence(**kwargs.pop('s3_params'))
        callbacks = list(kwargs.pop('callbacks', []))
        if 'callback' in kwargs:
            callback = kwargs.pop('callback')
            callbacks.append(callback if isinstance(callback, tuple) else (callback, any))

        self.update(*args, **kwargs)

        for cb, key_path in callbacks:
            self.register_callback(cb, key_path)

    @staticmethod
    def _norm_key(key):
        """Return *key* as a dotted str: ``/`` becomes ``.`` and empty segments are dropped.

        ``b"/a//b/"`` -> ``"a.b"``.
        """
        if isinstance(key, bytes):
            key = key.decode()
        else:
            key = str(key)
        return ".".join(seg for seg in key.replace("/", ".").split(".") if seg)

    def __contains__(self, key):
        """Check membership, accepting ``/`` or ``.`` as the path separator."""
        try:
            return AD.__contains__(self, CAD._norm_key(key))
        except Exception:
            return False

    has_key = __contains__

    def __delitem__(self, key):
        """Delete *key*, normalizing slashes to dots."""
        try:
            key = CAD._norm_key(key)
            if "." in key:
                path, key = key.split(".", 1)
                del dict.__getitem__(self, path)[key]
            else:
                dict.__delitem__(self, key)
        except KeyError:
            pass

    def __getattr__(self, key):
        """Attribute access delegating to ``__getitem__``."""
        try:
            return self.__getitem__(key)
        except:
            raise AttributeError(key)

    def __getitem__(self, key):
        """Get *key*, normalizing slashes to dots for path-style access."""
        try:
            key = CAD._norm_key(key)
            if '.' in key:
                path, key = key.split('.', 1)
                return dict.__getitem__(self, path)[key]
            else:
                return dict.__getitem__(self, key)
        except:
            raise KeyError(key)

    def __setattr__(self, key, value):
        """Attribute assignment delegating to ``__setitem__``."""
        self.__setitem__(key, value)

    def __setitem__(self, key, value):
        """Set *key* to *value*, normalizing slashes to dots and notifying subscribers.

        Subscribers registered for the full dotted path of *key* (and ``any``
        subscribers) are called with ``(dotted_key, value)``.
        """
        full_key = CAD._norm_key(key)
        value = _to_x(value, tgt=CAD)
        if "." in full_key:
            path, rest = full_key.split(".", 1)
            if isinstance(dict.get(self, path), dict):
                if not isinstance(dict.__getitem__(self, path), CAD):
                    dict.__setitem__(self, path, _to_x(dict.__getitem__(self, path), tgt=CAD))
            else:
                dict.__setitem__(self, path, CAD())
            dict.__getitem__(self, path).__setitem__(rest, value)
        else:
            dict.__setitem__(self, full_key, value)

        self.__notify__(full_key, value)

    def __myself__(self, me, params=None):
        """Return (or create) the CAD class-level metadata entry for instance *me*.

        The entry is dropped when *me* is garbage-collected, so a later object that
        reuses the same ``id`` does not inherit its callbacks or persistence.
        """
        my_id = id(me)
        if my_id not in CAD.meta:
            CAD.meta[my_id] = AD(CAD.meta.default)
            weakref.finalize(me, dict.pop, CAD.meta, str(my_id), None)
            if params and isinstance(params, (dict, AD, CAD)):
                CAD.meta[my_id].update(params)
        return CAD.meta[my_id]

    def __notify__(self, key, value):
        """Invoke registered callbacks for *key* and the ``any`` wildcard."""
        subscriptions = self.__myself__(self)['subscriptions']
        for k in [any, key]:
            for cb in list(dict.get(subscriptions, k, [])):
                if callable(cb):
                    cb(key, value)

    @staticmethod
    def _ckvSig(rec):
        """Return True if *rec* looks like a Consul KV response record."""
        if hasattr(rec, "keys"):
            if len([k for k in rec.keys() if k in CAD.consul_value_sig]) >= 5 and "Key" in rec and "Value" in rec:
                return True
        return False

    def delete(self, key):
        """Delete *key*, normalizing slashes to dots."""
        self.__delitem__(key)

    def get(self, key, default=None):
        """Return the value for *key* (slash-normalized), or *default*."""
        return super().get(CAD._norm_key(key), default=default)

    def put(self, key, value):
        """Set *key* to *value*, normalizing slashes to dots."""
        self.__setitem__(key, value)

    @staticmethod
    def _subscription_key(key_path):
        """Return the subscriptions key for *key_path*: ``any`` as-is, paths dot-normalized."""
        return key_path if key_path is any else CAD._norm_key(key_path)

    def register_callback(self, cb, key_path):
        """Register callable *cb* to be invoked as ``cb(key, value)`` when *key_path* is set.

        *key_path* may use ``/`` or ``.`` separators. Pass ``any`` to be called for every key.
        """
        subscriptions = self.__myself__(self)['subscriptions']
        callbacks = dict.setdefault(subscriptions, CAD._subscription_key(key_path), [])
        if cb not in callbacks:
            callbacks.append(cb)

    def remove_callback(self, key_path, cb):
        """Remove *cb* from the subscriber list for *key_path*."""
        subscriptions = self.__myself__(self)['subscriptions']
        callbacks = dict.get(subscriptions, CAD._subscription_key(key_path), [])
        if cb in callbacks:
            callbacks.remove(cb)

    def replace(self, replacement):
        """Clear all data and replace with *replacement*."""
        self.clear()
        self.update(replacement)

    def set_file_persistence(self, path, flush=False):
        """Sets path for persistent json store"""
        myself = self.__myself__(self)
        myself['persistence.mode'] = 'file'
        myself['persistence.file.path'] = path
        myself['persistence.file.fname'] = os.path.basename(path)
        myself['persistence.file.dir'] = os.path.dirname(path)
        if not os.path.exists(myself.persistence.file.dir):
            os.system(f"mkdir -p {myself.persistence.file.dir}")
        if flush:
            with open(myself.persistence.file.path, 'w') as fh:
                fh.writelines(["{}"])
        if os.path.exists(myself.persistence.file.path):
            self.update(self.load(myself.persistence.file.path))

    setpersist = set_file_persistence

    def set_s3_mgr(self, s3_mgr):
        """Set the shared S3 manager instance (only if not already set)."""
        if CAD.s3_mgr is None:
            CAD.s3_mgr = s3_mgr

    def set_s3_persistence(self, bucket=None, key=None, metadata={}, uri=None):
        """Configure S3-based persistence and load existing data if present.

        Args:
            bucket: S3 bucket name.
            key: S3 object key.
            metadata: Dict of custom S3 metadata.
            uri: Full ``s3://bucket/key`` URI (alternative to bucket+key).
        """
        myself = self.__myself__(self)
        myself['persistence.mode'] = 's3'
        if bucket and key:
            myself['persistence.s3.bucket'] = bucket
            myself['persistence.s3.key'] = key
            myself['persistence.s3.uri'] = f"s3://{bucket}/{key}"
        else:
            myself['persistence.s3.uri'] = uri
            bucket, key = uri.split("://")[-1].split("/", 1)
            myself['persistence.s3.bucket'] = bucket
            myself['persistence.s3.key'] = f"/{key}"
        myself['persistence.s3.metadata'].update(metadata)
        if not myself['persistence.s3.metadata'].tnumber:
            myself['persistence.s3.metadata'].tnumber = int(time.time())
        if not myself['persistence.s3.metadata'].tstamp:
             myself['persistence.s3.metadata.tstamp'] = time.time()
        self.s3_load()

    def s3_load(self):
        """Load data from S3 using the configured persistence settings."""
        myself = self.__myself__(self)
        if CAD.s3_mgr:
            try:
                myself['persistence.s3.version'] = CAD.s3_mgr.exists(myself['bucket'], myself['key_path'])
                if myself.persistence.s3.version:
                    myself['s3_metadata'] = CAD.s3_mgr.get_metadata(
                        myself.persistence.s3.bucket,
                        myself.persistence.s3.key
                    )
                    self.update(
                        CAD.s3_mgr.get(
                                    myself.persistence.s3.bucket,
                                    myself.persistence.s3.key
                                )
                            )
            except Exception as err:
                return Attribute_Dict_Exception(f"CAD.s3_load exception {myself.persistence.s3.uri}: {err}")
        else:
            return Attribute_Dict_Exception(f"CAD.s3_load error: s3_mgr has not been set")

    def sync(self):
        """Writes text rendering of self to a file"""
        myself = self.__myself__(self)
        if myself:
            if myself.persistence.mode == 'file':
                self.sync_file()
            elif myself.persistence.mode == 's3':
                self.sync_s3()

    def sync_file(self):
        """Write JSON data to the configured file persistence path."""
        myself = self.__myself__(self)
        if myself.persistence.mode == 'file':
            os.system(f"mkdir -p {myself.persistence.file.dir}")
            with open(myself.persistence.file.path, "w") as pme:
                pme.write(self.jstr())

    def sync_s3(self, force=False):
        """Write JSON data to S3. Only writes if no version exists yet, or *force* is True."""
        myself = self.__myself__(self)
        try:
            if myself.persistence.mode == 's3' and not myself.persistence.s3.version or force:
                myself['persistence.s3.version'] = CAD.s3_mgr.put(
                    myself.persistence.s3.bucket,
                    myself.persistence.s3.key,
                    self.jstr(),
                    metadata=myself.persistence.s3.metadata
                    )
        except Exception as err:
            raise Attribute_Dict_Exception(f"AD.persist exception {myself['s3_uri']}: {err}")

    def update(self, *args, **kwargs):
        """Merge data from Consul KV records, mappings, JSON strings/bytes, or kwargs."""
        items = []
        if args and len(args):
            for item in args:
                if CAD._ckvSig(item):
                    items.extend([(item["Key"].replace("/", "."), CAD._jvalue(item["Value"]))])
                elif isinstance(item, bytes):
                    try:
                        if item[0] == b"[":
                            items.extend(list(json.loads(item.decode("utf-8")).items()))
                        elif item[0] == b'"' and len(item) > 4:
                            items.extend(list(json.loads(item[1:-1].decode()).items()))
                        elif len(item) > 1:
                            items.extend(list(json.loads(item.decode()).items()))
                    except json.JSONDecodeError:
                        pass
                elif isinstance(item, str):
                    try:
                        if item.startswith('''b'"'''):
                            items.extend(list(json.loads(item[3:-3]).items()))
                        elif os.path.exists(item):
                            with open(item) as fh:
                                items.extend(list(json.load(fh).items()))
                    except json.JSONDecodeError:
                        pass
                elif hasattr(item, 'items'):
                    items.extend(list(item.items()))
                elif hasattr(item, 'keys'):
                    items.extend([(sk, item[sk]) for sk in item.keys()])
                else:
                    items.extend([e for e in item if len(e) == 2])

        if len(kwargs):
            items += list(kwargs.items())

        for key, value in [i for i in filter(None, items) if len(i) == 2]:
            if hasattr(value, 'items') and len(value):
                for sk, sv in value.items():
                    self.__setitem__(f'{key}.{sk}', sv)
            elif hasattr(value, 'keys') and len(value):
                for sk in value.keys():
                    self.__setitem__(f'{key}.{sk}', value[sk])
            else:
                self.__setitem__(key, value)


ConsulAD = CAD
"""Alias for :class:`CAD`."""

to_AD = functools.partial(_to_x, tgt=AD)
"""Convert a nested structure to :class:`AD`."""

to_CAD = functools.partial(_to_x, tgt=CAD)
"""Convert a nested structure to :class:`CAD`."""

to_DICT = functools.partial(_to_x, tgt=dict)
"""Convert a nested structure to plain ``dict``."""


